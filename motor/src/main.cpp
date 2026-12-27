// Motor controller for the cart's two hoverboard wheels: an ESP32-S3 DevKitC-1 (the
// same board as the radio bridge; a NodeMCU/ESP8266 also builds) driving two ZS-X11H
// BLDC boards. For now it's driven from the serial monitor with the wheels
// off the ground; later the Pi sends the same commands over USB.
//
// It fails safe on its own, whatever the other end does:
// - a drive command lasts RUN_MS at most, then the wheels slow down, stop and brake: a lost link,
//   a crash on the Pi or a forgotten test can't leave them turning
// - speed ramps (no jerks), direction only changes once a wheel has stopped,
//   and speed is capped at MAX_PCT while testing
//
// Serial commands (115200, one per line):
//   F 20     both wheels forward at 20%      B 20    both backward
//   L 20     left wheel only (-20 = back)    R 20    right wheel only
//   S        stop and brake now              STATUS  what each wheel is doing
//   Z        zero the pulse counts
#include <Arduino.h>

static const int MAX_PCT = 30;           // raise once the cart is trusted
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
// Each board's S output pulses as its wheel turns (0-5 V, so through a divider: 10k in
// line, 20k to GND). Only measured for now; speed control comes next.
static const uint8_t PULSE_PIN[2] = {7, 41};  // left, right
static const uint32_t RATE_MS = 250;
volatile uint32_t pulses[2];
uint32_t zeroAt[2];  // Z: counts shown from here
float rate[2];  // pulses per second over the last RATE_MS
void IRAM_ATTR onLeft() { pulses[0] = pulses[0] + 1; }
void IRAM_ATTR onRight() { pulses[1] = pulses[1] + 1; }

void updateRate() {
  static uint32_t last = 0, seen[2];
  uint32_t ms = millis() - last;
  if (ms < RATE_MS) return;
  last += ms;
  for (int i = 0; i < 2; i++) {
    uint32_t n = pulses[i];
    rate[i] = (n - seen[i]) * 1000.0f / ms;  // unsigned: right across a wrap
    seen[i] = n;
  }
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

void apply(Motor &m) {
  bool fwd = m.now >= 0;
  digitalWrite(m.dir, (fwd != m.rev) != DIR_VIA_TRANSISTOR ? HIGH : LOW);
  brakeOut(m, m.now == 0 && m.target == 0);
  speedOut(m, abs(m.now));
}

void stopNow(const char *why) {
  for (Motor &m : motors) {
    m.target = m.now = 0;
    m.stillSince = millis();
    apply(m);
  }
  if (running) Serial.printf("stopped: %s\n", why);
  running = false;
}

// Time's up: ramp down, then brake. Braking hard from speed throws current back at the
// battery, which can trip its protection; S still stops at once.
void easeOff() {
  for (Motor &m : motors) {
    m.target = 0;
    apply(m);
  }
  Serial.println("time up, slowing to a stop (repeat the command to keep going)");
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
  left = constrain(left, -MAX_PCT, MAX_PCT);
  right = constrain(right, -MAX_PCT, MAX_PCT);
  motors[0].target = left;
  motors[1].target = right;
  for (Motor &m : motors) apply(m);  // releases the brake on a wheel that's going to move
  runUntil = millis() + RUN_MS;
  running = left || right;
  Serial.printf("OK left %d%% right %d%% for %lu s (max %d%%)\n", left, right,
                (unsigned long)(RUN_MS / 1000), MAX_PCT);
}

void status() {
  for (Motor &m : motors)
    Serial.printf("%s: target %d%% now %d%% %s\n", m.name, m.target, m.now,
                  m.now == 0 && m.target == 0 ? "braked" : "");
#if defined(ESP32)
  Serial.printf("pulses: left %lu (%.0f/s) right %lu (%.0f/s)\n", (unsigned long)(pulses[0] - zeroAt[0]), rate[0],
                (unsigned long)(pulses[1] - zeroAt[1]), rate[1]);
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
  }
#endif
  else if (c == 'F') drive(pct, pct);
  else if (c == 'B') drive(-pct, -pct);
  else if (c == 'L') drive(pct, motors[1].target);
  else if (c == 'R') drive(motors[0].target, pct);
  else Serial.println("ERR commands: F <pct>, B <pct>, L <pct>, R <pct>, S, STATUS, Z");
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
  pinMode(PULSE_PIN[0], INPUT);
  pinMode(PULSE_PIN[1], INPUT);
  attachInterrupt(PULSE_PIN[0], onLeft, RISING);
  attachInterrupt(PULSE_PIN[1], onRight, RISING);
#else
  for (Motor &m : motors) pinMode(m.pwm, OUTPUT);
  analogWriteRange(1000);
  analogWriteFreq(PWM_HZ);
#endif
  stopNow("start");
  Serial.begin(115200);
  delay(200);
  Serial.printf("\nmotor controller: F/B/L/R <pct>, S, STATUS. Max %d%%, each command lasts %lu s\n",
                MAX_PCT, (unsigned long)(RUN_MS / 1000));
}

void loop() {
  static String buf;
  static uint32_t lastStep = 0;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n' || ch == '\r') {
      command(buf);
      buf = "";
    } else if (buf.length() < 40) {
      buf += ch;
    }
  }
  if (running && (int32_t)(millis() - runUntil) >= 0) easeOff();
#if defined(ESP32)
  updateRate();
#endif
  if (millis() - lastStep >= STEP_MS) {
    lastStep = millis();
    for (Motor &m : motors) ramp(m);
  }
}
