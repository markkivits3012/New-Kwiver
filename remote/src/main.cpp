// Handheld remote for the golf cart: reads the BK-880 GPS, sends a signed heartbeat
// with its position every second to the cart's radio bridge over ESP-NOW, and
// carries STOP, the joystick, "next tee" and scores to the Pi. Wire format and session
// rules: ../PROTOCOL.md (keep in step with server/remote.py). Screens: ui.cpp,
// drawn by LVGL; this file hands LVGL the display and the touch panel.
//
// USB serial commands (115200): PAIR <32-hex key>, UNPAIR, STATUS; for radio
// trouble, TXP <quarter dBm> (until restart); LOG (link events kept across
// restarts, with the battery voltage) and LOG CLEAR; JOY [seconds] (the
// joystick's readings, and what they ask of the cart).
#include <Arduino.h>
#include <Arduino_GFX_Library.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <TinyGPSPlus.h>
#include <WiFi.h>
#include <Wire.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <lvgl.h>
#include <mbedtls/md.h>

#include "board.h"
#include "espnow_link.h"
#include "logo.h"
#include "remote.h"

// No Wi-Fi network: ESP-NOW to the radio bridge on the Pi's USB (../../bridge). The
// Pi's own Wi-Fi chip couldn't hold a link with this board either way round.
// At full power (19.5-20 dBm) this board's radio goes deaf to the other end within
// seconds (seen as its Wi-Fi network vanishing): 8.5 to 17 dBm were all fine.
static const wifi_power_t TX_POWER = WIFI_POWER_15dBm;
static const uint32_t SEND_MS = 1000;      // hello / heartbeat
static const uint32_t LINK_MS = 3000;      // no ack this long: link lost
static const uint32_t REHELLO_MS = 10000;  // no ack this long: start a new session
static const uint32_t FIX_STALE_MS = 3000;
static const uint32_t GPS_BAUDS[] = {38400, 9600, 115200};  // BK-880: M10 units ship at 38400, older at 9600
static const float ACC_PER_HDOP_M = 2.5;   // no GST in the default NMEA: estimate error from HDOP
static const int STOP_COPIES = 5;
static const uint32_t STOP_GAP_MS = 100;
static const uint32_t POWER_HOLD_MS = 2000;
static const uint32_t UI_MS = 250;         // refresh the numbers on screen
static const uint32_t STICK_MS = 20;       // read the joystick
static const int LV_ROWS = 40;             // LVGL draws this many rows at a time

Arduino_DataBus *bus = new Arduino_ESP32SPI(LCD_DC, LCD_CS, LCD_SCK, LCD_MOSI, GFX_NOT_DEFINED);
Arduino_GFX *gfx = new Arduino_ST7789(bus, LCD_RST, 0, true, LCD_W, LCD_H, 0, LCD_ROW_OFFSET, 0, LCD_ROW_OFFSET);
HardwareSerial GPS(1);
TinyGPSPlus gps;
TinyGPSCustom ggaQ(gps, "GPGGA", 6), gnggaQ(gps, "GNGGA", 6);  // fix quality
Preferences prefs;
PiInfo pi;
Stick stick;

uint8_t key[16];
bool isPaired = false;
uint8_t bridge[6];               // the cart's radio, learnt from its first good reply
bool haveBridge = false;
volatile uint32_t delivered = 0;  // millis() the bridge last acknowledged a frame
QueueHandle_t rx;
espl::Assembler rxAsm;

char sid[17] = "";       // session from the Pi's welcome; empty = say hello
char nonce[9] = "";
uint32_t seq = 0, lastSend = 0, lastAck = 0;
int stopLeft = 0;
uint32_t nextStop = 0, stopPressed = 0;
bool gotoDue = false, gotoGreen = false;
int answerId = 0;  // the cart's "send it to the marker?" to answer; 0 = none
bool answerGo = false;
int scoreHole = 0, scoreStrokes = 0;  // a score to send; 0 = none
uint32_t baudIdx = 0, baudSince = 0, lastPassed = 0;
uint32_t pwrDown = 0;

uint32_t nowMs() { return millis(); }

// ---- signing --------------------------------------------------------------------
void mac(const char *body, size_t n, char out[33]) {
  uint8_t h[32];
  mbedtls_md_context_t c;
  mbedtls_md_init(&c);
  mbedtls_md_setup(&c, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1);
  mbedtls_md_hmac_starts(&c, key, sizeof key);
  mbedtls_md_hmac_update(&c, (const uint8_t *)body, n);
  mbedtls_md_hmac_finish(&c, h);
  mbedtls_md_free(&c);
  for (int i = 0; i < 16; i++) sprintf(out + 2 * i, "%02x", h[i]);
}

// hello goes to everyone (the bridge may be new); the rest straight to the bridge,
// which acknowledges each frame, so delivery shows on the "cart" status word
void sendSigned(const char *body, bool toAll = false) {
  char m[espl::MAX_MSG + 1];
  int n = strlen(body);
  if (33 + n > espl::MAX_MSG) return;
  mac(body, n, m);
  m[32] = ' ';
  memcpy(m + 33, body, n);
  espl::send(toAll || !haveBridge ? espl::BCAST : bridge, m, 33 + n);
}

// ---- GPS and battery ------------------------------------------------------------------
bool fixFresh() { return gps.location.isValid() && gps.location.age() < FIX_STALE_MS; }
int fixSats() { return gps.satellites.value(); }
float fixAccM() { return gps.hdop.isValid() ? gps.hdop.hdop() * ACC_PER_HDOP_M : 0; }
bool gpsData() { return gps.passedChecksum() > 0; }

int fixQuality() {
  const char *q = gnggaQ.isValid() ? gnggaQ.value() : ggaQ.isValid() ? ggaQ.value() : "0";
  return atoi(q);
}

// Find the module's baud rate: move on if no good NMEA arrives for 3 s.
void readGps() {
  while (GPS.available()) gps.encode(GPS.read());
  if (gps.passedChecksum() != lastPassed) {
    lastPassed = gps.passedChecksum();
    baudSince = millis();
  } else if (millis() - baudSince > 3000) {
    baudIdx = (baudIdx + 1) % (sizeof GPS_BAUDS / sizeof GPS_BAUDS[0]);
    GPS.updateBaudRate(GPS_BAUDS[baudIdx]);
    baudSince = millis();
  }
}

// One ADC reading jumps a few percent (noise, and the load changing with Wi-Fi
// and the backlight), so average 16 readings every 0.5 s, smooth that over about
// half a minute, and move the number shown only when it's 2% off.
float batV = 0, batNow = 0, batMin = 0;  // smoothed; the last 0.5 s average; lowest since start
int batShown = -1;

void readBattery() {
  static uint32_t last = 0;
  if (batV && millis() - last < 500) return;
  last = millis();
  uint32_t mv = 0;
  for (int i = 0; i < 16; i++) mv += analogReadMilliVolts(BAT_ADC);
  float v = mv / 16 * 3 / 1000.0;
  batNow = v;
  if (!batMin || v < batMin) batMin = v;
  batV = batV ? batV + (v - batV) * 0.02 : v;  // first reading: take it as it is
  int p = constrain((int)((batV - 3.3) / (4.15 - 3.3) * 100 + 0.5), 0, 100);
  if (batShown < 0 || abs(p - batShown) >= 2 || p == 0 || p == 100) batShown = p;
}

int batteryPct() { return batShown < 0 ? 0 : batShown; }

// ---- link -----------------------------------------------------------------------
bool paired() { return isPaired; }
bool radioUp() { return haveBridge && delivered && millis() - delivered < LINK_MS; }  // the bridge hears us
bool linked() { return sid[0] && lastAck && millis() - lastAck < LINK_MS; }

void stopNow() {
  stopLeft = STOP_COPIES;
  nextStop = 0;
  stopPressed = millis();
  stick.hold();  // still pushed: let go before it drives again
}

void sendGoto(bool green) { gotoDue = true, gotoGreen = green; }

void sendAnswer(int id, bool go) { answerId = id, answerGo = go; }

bool sendScore(int hole, int strokes) {
  if (!linked() || scoreHole) return false;  // the UI tries again on its next tick
  scoreHole = hole, scoreStrokes = strokes;
  return true;
}

void sendHello() {
  snprintf(nonce, sizeof nonce, "%08lx", (unsigned long)esp_random());
  char b[64];
  snprintf(b, sizeof b, "{\"k\":\"hello\",\"n\":\"%s\"}", nonce);
  sendSigned(b, true);
}

void sendHeartbeat() {
  char f[128] = "null", b[256];
  if (fixFresh()) {
    int q = fixQuality();
    char qs[5] = "null";
    if (q > 0) snprintf(qs, sizeof qs, "%d", q);
    snprintf(f, sizeof f, "{\"lat\":%.7f,\"lon\":%.7f,\"acc\":%.1f,\"q\":%s,\"sats\":%d}",
             gps.location.lat(), gps.location.lng(), fixAccM(), qs, fixSats());
  }
  snprintf(b, sizeof b, "{\"k\":\"hb\",\"sid\":\"%s\",\"seq\":%lu,\"fix\":%s,\"bat\":%d}",
           sid, (unsigned long)++seq, f, batteryPct());
  sendSigned(b);
}

void sendStop() {
  char b[64];
  snprintf(b, sizeof b, "{\"k\":\"stop\",\"sid\":\"%s\",\"seq\":%lu}", sid, (unsigned long)++seq);
  sendSigned(b);
}

void sendDrive(float v, float w) {
  char b[96];
  snprintf(b, sizeof b, "{\"k\":\"drive\",\"sid\":\"%s\",\"seq\":%lu,\"v\":%.2f,\"w\":%.2f}",
           sid, (unsigned long)++seq, v, w);
  sendSigned(b);
}

void sendScoreNow() {
  char b[112];
  snprintf(b, sizeof b, "{\"k\":\"cmd\",\"sid\":\"%s\",\"seq\":%lu,\"cmd\":\"score\",\"hole\":%d,\"strokes\":%d}",
           sid, (unsigned long)++seq, scoreHole, scoreStrokes);
  sendSigned(b);
}

void sendCmd() {
  char b[112];
  snprintf(b, sizeof b, "{\"k\":\"cmd\",\"sid\":\"%s\",\"seq\":%lu,\"cmd\":\"goto\",\"target\":\"%s\"}",
           sid, (unsigned long)++seq, gotoGreen ? "green_side" : "next_tee");
  sendSigned(b);
}

void sendAnswerNow() {
  char b[112];
  snprintf(b, sizeof b, "{\"k\":\"cmd\",\"sid\":\"%s\",\"seq\":%lu,\"cmd\":\"answer\",\"id\":%d,\"go\":%s}",
           sid, (unsigned long)++seq, answerId, answerGo ? "true" : "false");
  sendSigned(b);
}

int intOr(JsonVariantConst v) { return v.is<int>() ? v.as<int>() : -1; }

void onRecv(const uint8_t *from, const uint8_t *d, int n) {  // Wi-Fi task: just queue it
  espl::Frame f;
  if (n <= 0 || n > (int)sizeof f.d) return;
  memcpy(f.mac, from, 6);
  f.len = n;
  memcpy(f.d, d, n);
  xQueueSend(rx, &f, 0);
}

void onSent(const uint8_t *to, esp_now_send_status_t s) {
  if (s == ESP_NOW_SEND_SUCCESS && haveBridge && !memcmp(to, bridge, 6)) delivered = millis();
}

void readReplies() {
  espl::Frame f;
  while (xQueueReceive(rx, &f, 0) == pdTRUE) {
    int n = rxAsm.feed(f);
    char *buf = rxAsm.buf;
    if (n < 34 || buf[32] != ' ') continue;
    char m[33];
    mac(buf + 33, n - 33, m);
    if (memcmp(m, buf, 32) != 0) continue;  // not from our Pi
    if (!haveBridge || memcmp(bridge, f.mac, 6)) {  // a signed reply: that's the cart's radio
      memcpy(bridge, f.mac, 6);
      haveBridge = true;
      delivered = millis();
    }
    JsonDocument d;
    if (deserializeJson(d, buf + 33)) continue;
    const char *k = d["k"] | "";
    if (!strcmp(k, "welcome") && !sid[0] && !strcmp(d["n"] | "", nonce)) {
      strlcpy(sid, d["sid"] | "", sizeof sid);
      seq = 0;
      lastAck = millis();
    } else if (!strcmp(k, "ack")) {
      lastAck = millis();
      strlcpy(pi.trolley, d["trolley"] | "", sizeof pi.trolley);
      pi.hole = intOr(d["hole"]);
      pi.next = intOr(d["next"]);
      pi.cart = intOr(d["cart"]);
      pi.cg = intOr(d["cg"]);
      if (!d["ask"].isUnbound()) pi.askId = intOr(d["ask"]["id"]), pi.askYd = intOr(d["ask"]["yd"]);
      for (int i = 0; i < 3; i++) pi.yd[i] = intOr(d["yd"][i]);
      JsonArrayConst par = d["card"]["par"], sc = d["card"]["sc"];
      pi.holes = min((int)par.size(), MAX_HOLES);
      if ((int)sc.size() < pi.holes) pi.holes = 0;
      for (int i = 0; i < pi.holes; i++) pi.par[i] = par[i] | 0, pi.sc[i] = sc[i] | 0;
    } else if (!strcmp(k, "res")) {
      lastAck = millis();
      strlcpy(pi.res, d["msg"] | "", sizeof pi.res);
      pi.resOk = d["ok"] | false;
      pi.resAt = millis();
    } else if (!strcmp(k, "rehello")) {
      sid[0] = 0;
    }
  }
}

void network() {
  readReplies();
  if (!isPaired) return;
  if (stopLeft && millis() >= nextStop) {
    sendStop();
    stopLeft--;
    nextStop = millis() + STOP_GAP_MS;
  }
  Stick::Msg m = stick.due(linked(), pi.trolley, millis() - lastAck, millis());
  if (m != Stick::NONE && sid[0]) sendDrive(m == Stick::DRIVE ? stick.v : 0, m == Stick::DRIVE ? stick.w : 0);
  if (!sid[0]) gotoDue = false, scoreHole = 0, answerId = 0;  // nothing goes without a session
  if (scoreHole) {
    sendScoreNow();
    scoreHole = 0;
  }
  if (answerId) {
    sendAnswerNow();
    answerId = 0;
  }
  if (gotoDue) {
    sendCmd();
    gotoDue = false;
  }
  if (millis() - lastSend < SEND_MS) return;
  lastSend = millis();
  if (sid[0] && millis() - lastAck > REHELLO_MS) sid[0] = 0;  // Pi gone a while: start over
  if (sid[0]) sendHeartbeat();
  else sendHello();
}

// ---- pairing over USB serial -------------------------------------------------------
bool parseKey(const String &hex, uint8_t out[16]) {
  if (hex.length() != 32) return false;
  for (int i = 0; i < 16; i++) {
    char *end;
    char two[3] = {hex[2 * i], hex[2 * i + 1], 0};
    out[i] = strtoul(two, &end, 16);
    if (*end) return false;
  }
  return true;
}

void loadPairing() {
  prefs.begin("remote", true);
  isPaired = parseKey(prefs.getString("key", ""), key);
  prefs.end();
  sid[0] = 0;
  haveBridge = false;
}

void radioBegin() {
  rx = xQueueCreate(16, sizeof(espl::Frame));
  WiFi.persistent(false);  // no network to join: the radio only carries ESP-NOW
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  esp_wifi_set_channel(espl::CHANNEL, WIFI_SECOND_CHAN_NONE);
  WiFi.setTxPower(TX_POWER);
  if (esp_now_init() != ESP_OK) Serial.println("ERR ESP-NOW didn't start");
  esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_1M_L);  // slowest rate reaches farthest
  esp_now_register_recv_cb(onRecv);
  esp_now_register_send_cb(onSent);
}

// ---- event log ------------------------------------------------------------------
// Link trouble that only shows on battery can't be watched over USB, so the remote
// notes each change (cart's radio heard or lost, link up or down, start-up with its
// reason) with the battery voltage, in flash so it survives a power loss. Read it
// with LOG once back on USB. Changes are rare, so the writes are too.
// (Codes 1, 2 and 5 meant "pi joined", "pi left" and "network restarted" when the
// link was Wi-Fi; an old log shows them with today's names.)
enum Ev : uint8_t { EV_BOOT, EV_JOIN, EV_LEAVE, EV_LINK, EV_UNLINK, EV_AP_RESTART };
static const char *EV_NAMES[] = {"start", "cart radio heard", "cart radio lost", "linked", "link lost", "network restarted"};
struct LogEntry { uint16_t boot, mv; uint32_t up; uint8_t ev, extra; };
static const int LOG_N = 64;
LogEntry evlog[LOG_N];
uint16_t logNext = 0, bootNo = 0;

void logSave() {
  prefs.begin("evlog", false);
  prefs.putBytes("log", evlog, sizeof evlog);
  prefs.putUShort("next", logNext);
  prefs.end();
}

void logEvent(Ev ev, uint8_t extra = 0) {
  evlog[logNext] = {bootNo, (uint16_t)(batNow * 1000), millis() / 1000, ev, extra};
  logNext = (logNext + 1) % LOG_N;
  logSave();
}

void logBegin() {
  prefs.begin("evlog", false);
  if (prefs.getBytes("log", evlog, sizeof evlog) != sizeof evlog) memset(evlog, 0, sizeof evlog);
  logNext = prefs.getUShort("next", 0) % LOG_N;
  bootNo = prefs.getUShort("boots", 0) + 1;
  prefs.putUShort("boots", bootNo);
  prefs.end();
  logEvent(EV_BOOT, (uint8_t)esp_reset_reason());
}

void logWatch() {
  static bool joined = false, link = false;
  if (radioUp() != joined) logEvent((joined = !joined) ? EV_JOIN : EV_LEAVE);
  if (linked() != link) logEvent((link = !link) ? EV_LINK : EV_UNLINK);
}

void logPrint() {
  Serial.printf("LOG start %u now, up %lus, battery %.2f V (lowest %.2f V since start)\n", bootNo,
                (unsigned long)(millis() / 1000), batNow, batMin);
  for (int i = 0; i < LOG_N; i++) {
    const LogEntry &e = evlog[(logNext + i) % LOG_N];
    if (!e.boot) continue;
    Serial.printf("  start %u  %6lus  %.2f V  %s", e.boot, (unsigned long)e.up, e.mv / 1000.0, EV_NAMES[e.ev]);
    if (e.ev == EV_BOOT) Serial.printf(" (reset %u%s)", e.extra, e.extra == ESP_RST_BROWNOUT ? ": brownout" : e.extra == ESP_RST_POWERON ? ": power on" : "");
    Serial.println();
  }
}

// ---- joystick -------------------------------------------------------------------
void joyRead(uint32_t &x, uint32_t &y) {  // mV, average of 8
  x = y = 0;
  for (int i = 0; i < 8; i++) x += analogReadMilliVolts(JOY_X), y += analogReadMilliVolts(JOY_Y);
  x /= 8, y /= 8;
}

void readStick() {
  static uint32_t last = 0;
  if (millis() - last < STICK_MS) return;
  last = millis();
  uint32_t x, y;
  joyRead(x, y);
  uiStick(stick.feed(x, y, millis()));
}

uint32_t joyUntil = 0;

void joyPrint() {
  uint32_t x, y;
  joyRead(x, y);
  Serial.printf("JOY x=%lu mV  y=%lu mV  sw=%s  v=%.2f w=%.2f%s\n", (unsigned long)x, (unsigned long)y,
                digitalRead(JOY_SW) ? "up" : "PRESSED", stick.v, stick.w,
                !stick.ready ? "  (not seen at rest yet)" : stick.held ? "  (held: let go first)" : "");
}

void joyWatch() {
  static uint32_t last = 0;
  if (!joyUntil || millis() - last < 250) return;
  last = millis();
  joyPrint();
  if (millis() > joyUntil) joyUntil = 0;
}

void serialCommand() {
  static String line;
  while (Serial.available()) {
    char c = Serial.read();
    if (c != '\n' && c != '\r') {
      if (line.length() < 200) line += c;
      continue;
    }
    line.trim();
    if (line.startsWith("PAIR ")) {
      // the key is the last word: an old "PAIR <ssid> <password> <key>" line still works
      String k = line.substring(line.lastIndexOf(' ') + 1);
      uint8_t tmp[16];
      if (!parseKey(k, tmp)) {
        Serial.println("ERR expected: PAIR <32 hex key>");
      } else {
        prefs.begin("remote", false);
        prefs.clear();  // drops the Wi-Fi name and password of the old link
        prefs.putString("key", k);
        prefs.end();
        loadPairing();
        Serial.println("OK paired");
      }
    } else if (line == "UNPAIR") {
      prefs.begin("remote", false);
      prefs.clear();
      prefs.end();
      loadPairing();
      Serial.println("OK unpaired");
    } else if (line.startsWith("TXP ")) {  // diagnostic, until restart: power in quarter dBm (60 = 15 dBm)
      WiFi.setTxPower((wifi_power_t)constrain(line.substring(4).toInt(), 8, 80));
      Serial.printf("OK txp=%d\n", (int)WiFi.getTxPower());
    } else if (line == "STATUS") {
      char b[13] = "none";
      if (haveBridge) snprintf(b, sizeof b, "%02x%02x%02x%02x%02x%02x", bridge[0], bridge[1], bridge[2], bridge[3], bridge[4], bridge[5]);
      Serial.printf("paired=%d me=%s ch=%d txp=%d bridge=%s radio=%d linked=%d trolley=%s hole=%d gps_baud=%lu fix=%d sats=%d bat=%d%% up=%lus reset=%d\n",
                    isPaired, WiFi.macAddress().c_str(), espl::channel(), (int)WiFi.getTxPower(), b, radioUp(), linked(), pi.trolley, pi.hole,
                    (unsigned long)GPS_BAUDS[baudIdx], fixFresh(), fixSats(), batteryPct(),
                    (unsigned long)(millis() / 1000), (int)esp_reset_reason());
    } else if (line == "JOY" || line.startsWith("JOY ")) {  // JOY: once; JOY 20: four a second for 20 s
      int secs = constrain(line.substring(3).toInt(), 0, 120);
      if (secs) joyUntil = millis() + secs * 1000UL;
      else joyPrint();
    } else if (line == "LOG") {
      logPrint();
    } else if (line == "LOG CLEAR") {
      memset(evlog, 0, sizeof evlog);
      logNext = 0;
      logSave();
      Serial.println("OK log cleared");
    } else if (line.length()) {
      Serial.println("ERR commands: PAIR <key>, UNPAIR, STATUS, TXP <quarter dBm>, LOG, LOG CLEAR, JOY [seconds]");
    }
    line = "";
  }
}

// ---- touch (CST816T) -----------------------------------------------------------------
void touchBegin() {
  pinMode(TP_RST, OUTPUT);
  digitalWrite(TP_RST, LOW);
  delay(10);
  digitalWrite(TP_RST, HIGH);
  delay(50);
  Wire.begin(TP_SDA, TP_SCL);
  Wire.beginTransmission(TP_ADDR);  // DisAutoSleep: else it naps and misses the first tap
  Wire.write(0xFE);
  Wire.write(1);
  Wire.endTransmission();
}

bool touchRead(int16_t &x, int16_t &y) {
  Wire.beginTransmission(TP_ADDR);
  Wire.write(0x02);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(TP_ADDR, 5) != 5) return false;
  uint8_t d[5];
  for (int i = 0; i < 5; i++) d[i] = Wire.read();
  if (!(d[0] & 0x0F)) return false;
  x = ((d[1] & 0x0F) << 8) | d[2];
  y = ((d[3] & 0x0F) << 8) | d[4];
  return true;
}

// ---- LVGL: display and touch --------------------------------------------------------------
void lvFlush(lv_disp_drv_t *d, const lv_area_t *a, lv_color_t *c) {
  gfx->draw16bitRGBBitmap(a->x1, a->y1, (uint16_t *)c, a->x2 - a->x1 + 1, a->y2 - a->y1 + 1);
  lv_disp_flush_ready(d);
}

void lvTouch(lv_indev_drv_t *, lv_indev_data_t *data) {
  static int16_t x = 0, y = 0;  // LVGL wants the last point on release too
  data->state = touchRead(x, y) ? LV_INDEV_STATE_PR : LV_INDEV_STATE_REL;
  data->point.x = x;
  data->point.y = y;
}

void lvBegin() {
  static lv_disp_draw_buf_t db;
  static lv_color_t buf[LCD_W * LV_ROWS];
  static lv_disp_drv_t dd;
  static lv_indev_drv_t id;
  lv_init();
  lv_disp_draw_buf_init(&db, buf, NULL, LCD_W * LV_ROWS);
  lv_disp_drv_init(&dd);
  dd.hor_res = LCD_W, dd.ver_res = LCD_H, dd.flush_cb = lvFlush, dd.draw_buf = &db;
  lv_disp_drv_register(&dd);
  lv_indev_drv_init(&id);
  id.type = LV_INDEV_TYPE_POINTER, id.read_cb = lvTouch;
  lv_indev_drv_register(&id);
}

void powerKey() {
  if (digitalRead(PWR_KEY) == LOW) {
    if (!pwrDown) pwrDown = millis();
    if (millis() - pwrDown > POWER_HOLD_MS) {
      gfx->fillScreen(0);
      digitalWrite(LCD_BL, LOW);
      digitalWrite(SYS_EN, LOW);  // cuts battery power; on USB it just stays dark
      while (digitalRead(PWR_KEY) == LOW) delay(10);
      ESP.restart();
    }
  } else {
    pwrDown = 0;
  }
}

// ---- startup logo (logo.h, made by ../logo/make_logo.py) ----------------------------------
static const uint32_t LOGO_MS = 6000;
uint32_t logoUntil = 0;  // 0 = gone

void showLogo() {
  static uint16_t line[LOGO_W];
  int x = 0, y = 0;
  for (int i = 0; i < LOGO_RUNS; i++) {
    for (uint16_t n = LOGO[2 * i], c = LOGO[2 * i + 1]; n; n--) {
      line[x++] = c;
      if (x == LOGO_W) gfx->draw16bitRGBBitmap(0, y++, line, LOGO_W, 1), x = 0;
    }
  }
}

// Gone after LOGO_MS, or on a tap: once the finger lifts, so the tap doesn't
// also land on a Home tile. Then LVGL draws the whole screen afresh.
bool logoDone() {
  static bool touched = false;
  int16_t x, y;
  bool down = touchRead(x, y);
  touched |= down;
  if (down || (millis() < logoUntil && !touched)) return false;
  logoUntil = 0;
  lv_obj_invalidate(lv_scr_act());
  return true;
}

// ---- main -----------------------------------------------------------------------------
void setup() {
  pinMode(SYS_EN, OUTPUT);
  digitalWrite(SYS_EN, HIGH);  // keep running on battery once the PWR key is let go
  pinMode(PWR_KEY, INPUT_PULLUP);
  pinMode(JOY_SW, INPUT_PULLUP);
  Serial.begin(115200);
  GPS.begin(GPS_BAUDS[0], SERIAL_8N1, GPS_RX, GPS_TX);
  baudSince = millis();
  readBattery();  // before the first screen is drawn
  logBegin();

  gfx->begin();
  touchBegin();
  showLogo();  // before the backlight comes on
  pinMode(LCD_BL, OUTPUT);
  digitalWrite(LCD_BL, HIGH);
  logoUntil = millis() + LOGO_MS;
  lvBegin();
  uiBegin();  // drawn when the logo goes

  radioBegin();
  loadPairing();
}

void loop() {
  static uint32_t lastTick = millis(), lastUi = 0;
  serialCommand();
  readGps();
  readBattery();
  lv_tick_inc(millis() - lastTick);
  lastTick = millis();
  network();
  logWatch();
  joyWatch();
  powerKey();
  if (logoUntil && !logoDone()) {
    delay(2);
    return;
  }
  readStick();
  lv_timer_handler();  // reads touch (every 30 ms) and redraws what changed
  if (millis() - lastUi >= UI_MS) {
    lastUi = millis();
    uiTick();
  }
  delay(2);
}
