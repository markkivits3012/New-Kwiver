// Radio bridge: the Pi's side of the remote link. The Pi's own Wi-Fi chip
// couldn't hold a link with the remote (joins timed out, links dropped every few
// seconds), so the Pi keeps off Wi-Fi for the remote and this ESP32 carries it
// over ESP-NOW. It knows nothing of the protocol or the key: it only moves whole
// signed messages (../../remote/PROTOCOL.md, "Radio bridge").
//
// Serial lines at 115200, one each way per message:
//   to the Pi:    R <remote's MAC, 12 hex> <message>
//   from the Pi:  T <remote's MAC, 12 hex> <message>
//   lines starting with # are notes for people (the Pi ignores them)
// The same lines go out on two ports, and either may send T lines: the Pi's
// GPIO UART (PI_TX/PI_RX, wired to the Pi's UART2: USB next to the GPS
// drowned it) and Serial (USB, for checks from a PC; USB to the Pi still works).
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#include "espnow_link.h"

static const uint32_t NOTE_MS = 10000;  // "# bridge ..." line, so a person can see it's alive
static const int LINE_LEN = 2 * espl::MAX_MSG;

struct Port {
  Stream *s;
  char line[LINE_LEN + 1];
  int len;
};
Port usb{&Serial, {}, 0}, pi{&Serial1, {}, 0};

// One line to both ports; printf so the line goes out in one piece.
void out(const char *fmt, ...) {
  static char buf[LINE_LEN + 64];
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(buf, sizeof buf, fmt, ap);
  va_end(ap);
  if (n <= 0) return;
  if (n >= (int)sizeof buf) n = sizeof buf - 1;
  usb.s->write((const uint8_t *)buf, n);
  pi.s->write((const uint8_t *)buf, n);
}

QueueHandle_t rx;
espl::Assembler asm_;
volatile uint32_t sent = 0, delivered = 0, frames = 0;

void onRecv(const uint8_t *mac, const uint8_t *d, int n) {  // Wi-Fi task: just queue it
  espl::Frame f;
  if (n <= 0 || n > (int)sizeof f.d) return;
  memcpy(f.mac, mac, 6);
  f.len = n;
  memcpy(f.d, d, n);
  xQueueSend(rx, &f, 0);
}

void onSent(const uint8_t *, esp_now_send_status_t s) {
  sent++;
  if (s == ESP_NOW_SEND_SUCCESS) delivered++;
}

bool printable(const char *s, int n) {
  for (int i = 0; i < n; i++)
    if (s[i] < 32 || s[i] > 126) return false;
  return true;
}

void hex6(const uint8_t *m, char out[13]) {
  for (int i = 0; i < 6; i++) sprintf(out + 2 * i, "%02x", m[i]);
}

bool unhex6(const char *s, uint8_t out[6]) {
  for (int i = 0; i < 6; i++) {
    char two[3] = {s[2 * i], s[2 * i + 1], 0}, *end;
    out[i] = strtoul(two, &end, 16);
    if (*end || !isxdigit(two[0])) return false;
  }
  return true;
}

void fromRadio() {
  espl::Frame f;
  while (xQueueReceive(rx, &f, 0) == pdTRUE) {
    frames++;
    int n = asm_.feed(f);
    if (!n || !printable(asm_.buf, n)) continue;
    char m[13];
    hex6(f.mac, m);
    out("R %s %s\n", m, asm_.buf);
  }
}

void note() {
  out("# bridge %s ch=%d frames=%lu sent=%lu delivered=%lu\n", WiFi.macAddress().c_str(),
      espl::channel(), (unsigned long)frames, (unsigned long)sent, (unsigned long)delivered);
}

void readLines(Port &p) {
  char *line = p.line;
  while (p.s->available()) {
    char c = p.s->read();
    if (c != '\n') {
      if (c != '\r' && p.len < LINE_LEN) line[p.len++] = c;
      continue;
    }
    int len = p.len;
    line[len] = 0;
    p.len = 0;
    uint8_t to[6];
    if (len > 16 && line[0] == 'T' && line[1] == ' ' && line[14] == ' ' && unhex6(line + 2, to)) {
      if (!espl::send(to, line + 15, len - 15)) out("# send failed\n");
    } else if (!strcmp(line, "?")) {
      note();
    }
  }
}

void setup() {
  Serial.setRxBufferSize(2048);
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT
  Serial.setTxTimeoutMs(0);  // no PC on the USB (on the cart): drop, don't stall
#endif
  Serial1.setRxBufferSize(2048);
  Serial1.begin(115200, SERIAL_8N1, PI_RX, PI_TX);
  rx = xQueueCreate(16, sizeof(espl::Frame));
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  esp_wifi_set_channel(espl::CHANNEL, WIFI_SECOND_CHAN_NONE);
  WiFi.setTxPower(WIFI_POWER_15dBm);  // as the remote: plenty at golf-course distances
  if (esp_now_init() != ESP_OK) out("# ESP-NOW didn't start\n");
  esp_wifi_config_espnow_rate(WIFI_IF_STA, WIFI_PHY_RATE_1M_L);  // slowest rate reaches farthest
  esp_now_register_recv_cb(onRecv);
  esp_now_register_send_cb(onSent);
  note();
}

void loop() {
  static uint32_t lastNote = 0;
  fromRadio();
  readLines(usb);
  readLines(pi);
  if (millis() - lastNote > NOTE_MS) {
    lastNote = millis();
    note();
  }
  delay(1);
}
