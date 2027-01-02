// Motor controller for the cart's two hoverboard wheels: an ESP32-S3 DevKitC-1 (the
// same board as the radio bridge; a NodeMCU/ESP8266 also builds) driving two ZS-X11H
// BLDC boards. The Pi drives it over a UART on GPIO17/18 (pilink.h); the serial
// monitor on USB drives it too, for the bench.
//
// It fails safe on its own, whatever the other end does:
// - a drive command lasts RUN_MS at most (PI_RUN_MS from the Pi), then the wheels slow down, stop and brake: a lost link,
//   a crash on the Pi or a forgotten test can't leave them turning
// - speed ramps (no jerks), direction only changes once a wheel has stopped,
//   and speed is capped at MAX_MPH, plain power (F, B, L, R) at BENCH_PCT
//
// Serial commands (115200, one per line):
//   F 20     both wheels forward at 20%      B 20    both backward
//   L 20     left wheel only (-20 = back)    R 20    right wheel only
//   V 1.5    both wheels at 1.5 mph (- = back)  V 1 0  left 1 mph, right stopped
//            (holds the speed from the hall pulses; the others set plain power)
//   S        stop and brake now              STATUS  what each wheel is doing
//   Z        zero the pulse counts
#include <Arduino.h>

#include "pilink.h"

static const int BENCH_PCT = 30;         // F, B, L, R: power typed in the monitor
static const int MAX_PCT = 90;           // holding a speed: room for MAX_MPH on a slope
#ifndef RUN_SECS
#define RUN_SECS 3   // for a bench test, build with -DRUN_SECS=30; never on the cart
#endif
static const uint32_t RUN_MS = RUN_SECS * 1000UL;  // a drive command lasts this long unless repeated
static const uint32_t STEP_MS = 20;      // ramp: 1% every 20 ms, 0 to 30% in 0.6 s
static const uint32_t DIR_SETTLE_MS = 300;  // at a standstill this long before reversing

// The ZS-X11H wants PWM at 1-20 kHz on its speed input (jumper on its speed knob
// removed), brake on a high level. Which DR level is "forward" depends on how a wheel
// is mounted and wired: if one turns the wrong way, flip its `rev`.
struct Motor {
  const char *name;
  uint8_t pwm, dir, brake;
  bool rev;
  // no "= 0" here: the S3's compiler (C++11) won't brace-initialize a struct with
  // defaults; left out of the initializers below, these start at 0 anyway
  int target, now;          // percent, + forward
  uint32_t stillSince;      // when `now` reached 0
  float want;               // V: pulses per second to hold, + forward; 0 = plain power
  float trim;               // V: percent added to the first guess to get there
  uint32_t wantSince;       // V: when it was asked to move this way
  uint32_t rampedAt;        // V: when the power last got within 1% of `target`
  uint32_t startPulses;     // V: the pulse count when it was asked to move
  bool started;             // V: it has turned since (a couple of pulses)
};

#if defined(ESP32)
// ESP32-S3 DevKitC-1: the left motor on the left header (4, 5, 6), the right motor on
// the right one (1, 2, 42), as the boards sit on either side of it. None is a
// boot-strapping, flash or PSRAM pin. They float while the chip resets, so a
// 10k pull-down on each speed line and on each brake transistor's S3 pin keep
// the wheels still and braked until the firmware takes over.
Motor motors[2] = {
  // rev true on both: with the DIR transistors, forward is DIR pulled to 0 V on each
  // board (measured Dec 26), i.e. the S3 pin high
  {"left", 4, 5, 6, true},      // speed GPIO4, direction GPIO5, brake GPIO6
  {"right", 1, 2, 42, true},    // speed GPIO1, direction GPIO2, brake GPIO42
};
#else
// NodeMCU labels: D1 = GPIO5, D2 = GPIO4, D5 = GPIO14, D6 = GPIO12, D7 = GPIO13,
// D0 = GPIO16. D1 and D2 stay low through boot and reset, so the speed lines can't
// twitch a wheel; still fit a 10k pull-down on each speed line to be sure.
Motor motors[2] = {
  {"left", 5, 14, 13, true},    // speed D1, direction D5, brake D7 (rev: ran backward)
  {"right", 4, 12, 16, false},  // speed D2, direction D6, brake D0
};
#endif

static const uint32_t PWM_HZ = 10000;  // inside the board's 1-20 kHz

#if defined(ESP32)
// The second pair of ZS-X11H boards pulls DIR up to 5 V and reads the S3's 3.3 V as
// low, so DIR goes through an NPN transistor (S8050: base via 4.7k from the S3 pin,
// collector to DIR, emitter to GND): S3 high pulls DIR low, S3 low lets the board's
// own pull-up take it to 5 V. That inverts the pin.
static const bool DIR_VIA_TRANSISTOR = true;
// BRAKE only grips at 5 V, so it gets the same transistor, plus a pull-up to the board's
// 5V (it has none of its own). S3 low, or dead, = braked. Never flash this without the
// transistors fitted, or the reverse: the brakes would release at rest and grip on the move.
static const bool BRAKE_VIA_TRANSISTOR = true;
#else
static const bool DIR_VIA_TRANSISTOR = false;
static const bool BRAKE_VIA_TRANSISTOR = false;
#endif

void brakeOut(const Motor &m, bool on) {
  digitalWrite(m.brake, on != BRAKE_VIA_TRANSISTOR ? HIGH : LOW);
}

#if defined(ESP32)
// One hall wire per motor pulses as its wheel turns (0-5 V, so through a divider, see
// README.md). holdSpeed() works from these.
static const uint8_t PULSE_PIN[2] = {7, 41};  // left, right
// Fitting other wheels: change WHEEL_IN only (10 in ones: about 31.4).
static const float WHEEL_IN = 20.25;       // distance around, inches (measured)
static const float PULSES_PER_TURN = 15;   // measured Dec 28
static const float PPS_PER_MPH = 17.6f * PULSES_PER_TURN / WHEEL_IN;  // 1 mph = 17.6 in/s
static const uint32_t RATE_US = 100000;    // measure over at least this long
static const uint32_t STILL_US = 1000000;  // no pulse for this long = stopped
volatile uint32_t pulses[2], pulseUs[2];   // count, and when the last one came
uint32_t zeroAt[2];  // Z: counts shown from here
float rate[2];       // pulses per second; no sign, one hall wire can't tell direction

// How far each wheel went, + forward. One hall wire has no direction, but a wheel only
// reverses after standing still (DIR_SETTLE_MS), so each pulse takes the direction it was
// last driven. Pushed by hand the other way while unpowered, it counts wrong (rare).
int32_t odo[2];       // pulses, signed
uint32_t odoSeen[2];
int8_t odoDir[2] = {1, 1};
static const float MM_PER_PULSE = WHEEL_IN * 25.4f / PULSES_PER_TURN;

void updateOdo() {
  for (int i = 0; i < 2; i++) {
    uint32_t n = pulses[i];
    if (motors[i].now) odoDir[i] = motors[i].now > 0 ? 1 : -1;
    odo[i] += (int32_t)(n - odoSeen[i]) * odoDir[i];
    odoSeen[i] = n;
  }
}

// Sampled, not edge interrupts: the motor PWM's noise on a slow edge would count several
// times. A new level counts once it has held for HOLD samples (0.56 ms; a real pulse
// lasts far longer). SAMPLE_US isn't a multiple of the PWM's 100 us, or the samples
// would keep landing on the same point of the noise.
static const uint32_t SAMPLE_US = 70;
static const uint8_t HOLD = 8;
volatile bool level[2];
void IRAM_ATTR samplePulses() {
  static uint8_t held[2];
  for (int i = 0; i < 2; i++) {
    bool v = digitalRead(PULSE_PIN[i]);
    if (v == level[i]) held[i] = 0;
    else if (++held[i] >= HOLD) {
      held[i] = 0;
      level[i] = v;
      if (v) {
        pulses[i] = pulses[i] + 1;
        pulseUs[i] = micros();
      }
    }
  }
}

// Timed from pulse to pulse: counting over a fixed time is too coarse at walking speed.
void updateRate() {
  static uint32_t seen[2], seenUs[2];
  for (int i = 0; i < 2; i++) {
    noInterrupts();
    uint32_t n = pulses[i], us = pulseUs[i];
    interrupts();
    uint32_t quiet = micros() - us, span = us - seenUs[i];
    if (quiet > STILL_US) rate[i] = 0;
    if (quiet > STILL_US || span > STILL_US) {  // stopped, or the first pulse after a stop
      seen[i] = n;
      seenUs[i] = us;
      continue;
    }
    if (n != seen[i] && span >= RATE_US) {
      rate[i] = (n - seen[i]) * 1e6f / span;
      seen[i] = n;
      seenUs[i] = us;
    }
    if (quiet) rate[i] = min(rate[i], 1e6f / quiet);  // slowing: the next pulse is overdue
  }
}
#endif

#if defined(ESP32)
// The cart battery (42 V full), through four 100k in a row to GPIO8, with 22k and 100 nF
// from there to GND: 2.2 V when full. README.md, "The battery reading".
static const uint8_t BATT_PIN = 8;
// (4 * 100 + 22) / 22 = 19.18 from the resistors, times 41.6 / 41.05: calibrated Jan 1
// against a meter on a full pack (the S3 said 41.05 V, the meter 41.6 V)
static const float BATT_SCALE = 19.44f;
static const float BATT_MIN_V = 20;        // less than this is no battery, not a flat one
static const uint32_t BATT_MS = 1000;
float battery = 0;                         // volts, 0 = not known

void readBattery() {
  uint32_t mv = 0;
  for (int i = 0; i < 16; i++) mv += analogReadMilliVolts(BATT_PIN);
  mv /= 16;
  // An unconnected pin can float to any voltage, but it drops at once when pulled down;
  // the capacitor holds a real one up.
  pinMode(BATT_PIN, INPUT_PULLDOWN);
  delayMicroseconds(50);
  bool wired = analogReadMilliVolts(BATT_PIN) > mv / 2;
  pinMode(BATT_PIN, INPUT);
  float v = mv / 1000.0f * BATT_SCALE;
  battery = wired && v >= BATT_MIN_V ? v : 0;
}
#endif

void speedOut(Motor &m, int pct) {
#if defined(ESP32)
  ledcWrite(&m - motors, pct * 1023 / 100);  // LEDC channel 0 = left, 1 = right; 10 bits
#else
  analogWrite(m.pwm, pct * 10);  // range 0-1000
#endif
}

uint32_t runUntil = 0;
bool running = false;
int fault = 0;  // told to the Pi: 1 = a powered wheel gave no pulses

void apply(Motor &m) {
  bool fwd = m.now >= 0;
  digitalWrite(m.dir, (fwd != m.rev) != DIR_VIA_TRANSISTOR ? HIGH : LOW);
  brakeOut(m, m.now == 0 && m.target == 0);
  speedOut(m, abs(m.now));
}

void stopNow(const char *why) {
  for (Motor &m : motors) {
    m.target = m.now = 0;
    m.want = 0;
    m.stillSince = millis();
    apply(m);
  }
  if (running) Serial.printf("stopped: %s\n", why);
  running = false;
}

// Time's up: ramp down, then brake. Braking hard from speed throws current back at the
// battery, which can trip its protection; S still stops at once.
void easeOff(const char *why) {
  for (Motor &m : motors) {
    m.target = 0;
    m.want = 0;
    apply(m);
  }
  Serial.printf("slowing to a stop: %s\n", why);
  running = false;
}

void ramp(Motor &m) {
  if (m.now == m.target) return;
  // reversing: come down to 0, wait, then go up the other way
  bool crossing = m.now != 0 && (m.now > 0) != (m.target > 0) && m.target != 0;
  int goal = crossing ? 0 : m.target;
  if (m.now == 0 && goal != 0 && millis() - m.stillSince < DIR_SETTLE_MS) return;
  m.now += goal > m.now ? 1 : (goal < m.now ? -1 : 0);
  if (m.now == 0) m.stillSince = millis();
  apply(m);
}

void drive(int left, int right) {
  left = constrain(left, -BENCH_PCT, BENCH_PCT);
  right = constrain(right, -BENCH_PCT, BENCH_PCT);
  motors[0].target = left;
  motors[1].target = right;
  for (Motor &m : motors) m.want = 0;
  for (Motor &m : motors) apply(m);  // releases the brake on a wheel that's going to move
  runUntil = millis() + RUN_MS;
  running = left || right;
  Serial.printf("OK left %d%% right %d%% for %lu s (max %d%%)\n", left, right,
                (unsigned long)(RUN_MS / 1000), BENCH_PCT);
}

#if defined(ESP32)
// V: hold a speed. The first guess comes from the measured pulses per percent, then the
// trim closes what's left. It only sets `target`: the ramp, the reversing pause, the brake
// and MAX_PCT all still apply.
static const float MAX_MPH = pilink::MAX_CMPH / 100.0f;
static const float MIN_MPH = 0.3;          // slower than this is a stop: too few pulses
static const float PPS_PER_PCT = 0.8;      // left wheel, unloaded, Dec 28
static const float TRIM_GAIN = 1.0;        // percent per second, per pulse/s of error
static const float TRIM_STEP = 3;          // percent per second at most: with a hall wire off, it creeps up, no surge
static const float TRIM_MAX = 25;
static const uint32_t RAMPED_MS = 500;     // after a ramp, let the wheel catch up before trimming
static const uint32_t HOLD_MS = 100;
static const uint32_t NO_PULSE_MS = 3000;  // powered but no pulses: blocked, or a loose wire
// Starting from standstill takes far more power than the bench's PPS_PER_PCT: on grass,
// and most of all turning on the spot (the tyres scrub sideways). Jan 2 on the course:
// 0.6 mph a wheel only buzzed until "no pulses". So until a wheel has turned, the trim
// rises quickly; once it turns, half of that comes off (moving takes less than starting).
// Capped: a wheel with its hall wire off really is turning, and gets no faster than this.
static const float START_STEP = 12;        // percent per second, until the first pulses
static const int START_MAX_PCT = 35;
static const float TRIM_FAST = 10;         // percent per second down, when well over the speed

void holdSpeed() {
  for (int i = 0; i < 2; i++) {
    Motor &m = motors[i];
    if (m.want == 0) continue;
    if (min((uint32_t)(micros() - pulseUs[i]) / 1000, (uint32_t)(millis() - m.wantSince)) > NO_PULSE_MS) {
      Serial.printf("ERR no pulses from the %s wheel\n", m.name);
      fault = 1;
      easeOff("speed unknown");
      return;
    }
    int dir = m.want > 0 ? 1 : -1;
    float err = fabsf(m.want) - rate[i], base = fabsf(m.want) / PPS_PER_PCT;
    if (!m.started && pulses[i] - m.startPulses >= 2) {
      m.started = true;
      m.trim = constrain(m.trim / 2, -TRIM_MAX, TRIM_MAX);
    }
    if (!m.started) {
      // the reversing pause and the ramp first, then more until it moves
      if (m.now * dir > 0 && abs(m.now - m.target) <= 1 && base + m.trim < START_MAX_PCT)
        m.trim += START_STEP * HOLD_MS / 1000;
      m.target = dir * constrain((int)lroundf(base + m.trim), 1, max((int)lroundf(base), START_MAX_PCT));
      continue;
    }
    bool full = base + m.trim >= MAX_PCT && err > 0, least = base + m.trim <= 1 && err < 0;
    if (m.now * dir <= 0 || abs(m.now - m.target) > 1) m.rampedAt = millis();
    if (millis() - m.rampedAt >= RAMPED_MS && !full && !least) {
      float down = err < -0.5f * fabsf(m.want) ? TRIM_FAST : TRIM_STEP;   // well over: come down sooner
      float step = constrain(TRIM_GAIN * err, -down, TRIM_STEP) * HOLD_MS / 1000;
      m.trim = constrain(m.trim + step, -TRIM_MAX, TRIM_MAX);
    }
    m.target = dir * constrain((int)lroundf(base + m.trim), 1, MAX_PCT);
  }
}

void driveMph(float left, float right, uint32_t ms = RUN_MS) {
  float mph[2] = {left, right};
  running = false;
  for (int i = 0; i < 2; i++) {
    Motor &m = motors[i];
    mph[i] = fabsf(mph[i]) < MIN_MPH ? 0 : constrain(mph[i], -MAX_MPH, MAX_MPH);
    float want = mph[i] * PPS_PER_MPH;
    if (want == 0) m.target = 0;
    else if (m.want * want <= 0) {  // starting or reversing; a repeat keeps its trim
      m.trim = 0;
      m.wantSince = millis();
      m.startPulses = pulses[i];
      m.started = false;
    }
    m.want = want;
    running = running || want != 0;
  }
  runUntil = millis() + ms;
  holdSpeed();
  for (Motor &m : motors) apply(m);
  if (ms != RUN_MS) return;  // from the Pi, ten a second: don't fill the monitor
  Serial.printf("OK left %.2f mph right %.2f mph for %lu s (max %.1f)\n", mph[0], mph[1],
                (unsigned long)(RUN_MS / 1000), MAX_MPH);
}
#endif

#if defined(ESP32)
// ---- the Pi, on a UART ------------------------------------------------------------
// GPIO17/18 like the radio bridge; not the pins marked TX/RX, which are the USB chip's.
static const uint8_t PI_RX = 18, PI_TX = 17;
static const uint32_t PI_RUN_MS = 600;     // it repeats every 100 ms: silent this long = stop
static const uint32_t PI_REPORT_MS = 200;
// The Pi sends each wheel's speed; the top speed is set on its screen (Settings), up to
// MAX_MPH. Holding it needs BOTH wheels' hall wires: with one missing, every drive ends in
// "no pulses" after 2 s.

// Speeds under MIN_MPH can't be held. Dropping them all would leave half the stick dead when
// turning on the spot, so from half of it up a wheel goes at MIN_MPH.
float piMph(int cmph) {
  float mph = cmph / 100.0f;
  if (fabsf(mph) >= MIN_MPH) return mph;
  return fabsf(mph) < MIN_MPH / 2 ? 0 : mph > 0 ? MIN_MPH : -MIN_MPH;
}

void piCommand(const pilink::Command &c) {
  if (c.kind == pilink::STOP) {
    stopNow("the Pi");
    fault = 0;
  } else if (c.kind == pilink::DRIVE && !c.left && !c.right) {
    if (running) easeOff("the Pi let go");
    fault = 0;
  } else if (c.kind == pilink::DRIVE && !fault) {  // after a fault it must let go first
    driveMph(piMph(c.left), piMph(c.right), PI_RUN_MS);
  }
}

// M <moving> <left %> <right %> <left mph> <right mph> <ms since start> <fault>
void piReport() {
  bool moving = running || motors[0].now || motors[1].now;
  char t[72], f[84];
  snprintf(t, sizeof t, "M %d %d %d %.2f %.2f %lu %d", moving, motors[0].now, motors[1].now,
           rate[0] / PPS_PER_MPH, rate[1] / PPS_PER_MPH, (unsigned long)millis(), fault);
  Serial1.write((const uint8_t *)f, pilink::frame(f, sizeof f, t));
}

// P <left mm> <right mm>: how far each wheel went since the S3 started, + forward. A
// line of its own, like B, so a Pi or an S3 without it still understands the rest.
void piOdo() {
  char t[40], f[52];
  snprintf(t, sizeof t, "P %ld %ld", lroundf(odo[0] * MM_PER_PULSE), lroundf(odo[1] * MM_PER_PULSE));
  Serial1.write((const uint8_t *)f, pilink::frame(f, sizeof f, t));
}

// B <1/100 V>: the battery, only while there's a reading. A line of its own, so that a
// Pi or an S3 without it still understands the rest.
void piBattery() {
  if (!battery) return;
  char t[16], f[28];
  snprintf(t, sizeof t, "B %d", (int)lroundf(battery * 100));
  Serial1.write((const uint8_t *)f, pilink::frame(f, sizeof f, t));
}

uint32_t piHeard = 0;  // the last intact command, 0 = none

void piLoop() {
  static pilink::Reader reader;
  static uint32_t lastReport = 0;
  while (Serial1.available()) {
    pilink::Command c = reader.feed(Serial1.read());
    if (c.kind == pilink::NOTHING) continue;
    piHeard = millis();
    piCommand(c);
  }
  if (millis() - lastReport < PI_REPORT_MS) return;
  lastReport = millis();
  piReport();
  piOdo();
}
#endif

void status() {
  for (Motor &m : motors)
    Serial.printf("%s: target %d%% now %d%% %s\n", m.name, m.target, m.now,
                  m.now == 0 && m.target == 0 ? "braked" : "");
#if defined(ESP32)
  for (int i = 0; i < 2; i++)
    Serial.printf("%s: %lu pulses, %.1f/s = %.2f mph (asked %.2f)\n", motors[i].name,
                  (unsigned long)(pulses[i] - zeroAt[i]), rate[i], rate[i] / PPS_PER_MPH,
                  motors[i].want / PPS_PER_MPH);
  Serial.printf("distance: left %.2f m, right %.2f m (+ forward)\n", odo[0] * MM_PER_PULSE / 1000,
                odo[1] * MM_PER_PULSE / 1000);
  if (battery) Serial.printf("battery: %.2f V (%.3f V at GPIO%d)\n", battery, battery / BATT_SCALE, BATT_PIN);
  else Serial.println("battery: no reading");
  if (piHeard) Serial.printf("Pi: last command %lu ms ago%s\n", (unsigned long)(millis() - piHeard),
                             fault ? ", ignored until it lets go (no pulses)" : "");
  else Serial.println("Pi: no command yet");
#endif
  if (running) Serial.printf("stops in %ld ms unless repeated\n", (long)(runUntil - millis()));
}

void command(String line) {
  line.trim();
  line.toUpperCase();
  if (!line.length()) return;
  char c = line[0];
  int pct = line.substring(1).toInt();
  if (c == 'S' && line != "STATUS") stopNow("asked");
  else if (line == "STATUS") status();
#if defined(ESP32)
  else if (line == "Z") {
    for (int i = 0; i < 2; i++) zeroAt[i] = pulses[i];
    Serial.println("pulse counts zeroed");
  } else if (c == 'V') {
    float l, r;
    char junk;
    const char *arg = line.c_str() + 1;
    bool ok = sscanf(arg, "%f %f %c", &l, &r, &junk) == 2;
    if (!ok && sscanf(arg, "%f %c", &l, &junk) == 1) {  // one speed: both wheels
      r = l;
      ok = true;
    }
    if (!ok || !isfinite(l) || !isfinite(r)) Serial.println("ERR V <mph> or V <left> <right>");
    else driveMph(l, r);
  }
#endif
  else if (c == 'F') drive(pct, pct);
  else if (c == 'B') drive(-pct, -pct);
  else if (c == 'L') drive(pct, motors[1].target);
  else if (c == 'R') drive(motors[0].target, pct);
  else Serial.println("ERR commands: F <pct>, B <pct>, L <pct>, R <pct>, V <mph> [right mph], S, STATUS, Z");
}

void setup() {
  for (Motor &m : motors) {
    pinMode(m.brake, OUTPUT);
    brakeOut(m, true);  // braked from the first moment
    pinMode(m.dir, OUTPUT);
  }
#if defined(ESP32)
  for (int i = 0; i < 2; i++) {
    ledcSetup(i, PWM_HZ, 10);
    ledcAttachPin(motors[i].pwm, i);
    ledcWrite(i, 0);
  }
  for (int i = 0; i < 2; i++) {
    pinMode(PULSE_PIN[i], INPUT);
    level[i] = digitalRead(PULSE_PIN[i]);
  }
  hw_timer_t *t = timerBegin(0, 80, true);  // 80 MHz / 80 = 1 us ticks
  timerAttachInterrupt(t, samplePulses, true);
  timerAlarmWrite(t, SAMPLE_US, true);
  timerAlarmEnable(t);
  Serial1.begin(115200, SERIAL_8N1, PI_RX, PI_TX);
#else
  for (Motor &m : motors) pinMode(m.pwm, OUTPUT);
  analogWriteRange(1000);
  analogWriteFreq(PWM_HZ);
#endif
  stopNow("start");
  Serial.begin(115200);
  delay(200);
  Serial.printf("\nmotor controller: F/B/L/R <pct>, V <mph>, S, STATUS. Max %d%% (V: %d mph), each command lasts %lu s\n",
                BENCH_PCT, pilink::MAX_CMPH / 100, (unsigned long)(RUN_MS / 1000));
}

void loop() {
  static String buf;
  static uint32_t lastStep = 0;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') {
      command(buf);
      buf = "";
    } else if (ch == '\b' || ch == 0x7f) {  // typed corrections: run what the screen shows
      if (buf.length()) buf.remove(buf.length() - 1);
    } else if (buf.length() < 40) {
      buf += ch;
    }
  }
  if (running && (int32_t)(millis() - runUntil) >= 0) easeOff("time up (repeat the command to keep going)");
#if defined(ESP32)
  updateOdo();
  piLoop();
  updateRate();
  static uint32_t lastBatt = 0;
  if (millis() - lastBatt >= BATT_MS) {
    lastBatt = millis();
    readBattery();
    piBattery();
  }
  static uint32_t lastHold = 0;
  if (millis() - lastHold >= HOLD_MS) {
    lastHold = millis();
    holdSpeed();
  }
#endif
  if (millis() - lastStep >= STEP_MS) {
    lastStep = millis();
    for (Motor &m : motors) ramp(m);
  }
}
