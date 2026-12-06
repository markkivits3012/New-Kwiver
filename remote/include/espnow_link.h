// ESP-NOW framing shared by the remote (src/main.cpp) and the cart's radio
// bridge (../../bridge). One message, a signed "<mac> <json>" line of up to
// MAX_MSG bytes, goes as up to MAX_PARTS frames: 'G', message id, part, parts,
// then up to PART bytes. ESP-NOW frames carry at most 250 bytes and an ack with
// a 36-hole card is about 430, so long ones are split. See ../PROTOCOL.md.
#pragma once
#include <esp_now.h>
#include <esp_wifi.h>
#include <string.h>

namespace espl {

static const uint8_t MAGIC = 'G';
static const int HDR = 4, PART = ESP_NOW_MAX_DATA_LEN - HDR, MAX_PARTS = 4, MAX_MSG = PART * MAX_PARTS;
static const uint8_t BCAST[6] = {0xff, 0xff, 0xff, 0xff, 0xff, 0xff};
// Both ends: ESP-NOW needs the same channel, and there's no network to say which.
// Not 11: a busy channel 11 (Dec 6) stopped every frame, even boards side by side.
static const int CHANNEL = 1;

// The channel the radio is really on (a scan for a saved network can move it off CHANNEL).
inline int channel() {
  uint8_t ch = 0;
  wifi_second_chan_t s;
  esp_wifi_get_channel(&ch, &s);
  return ch;
}

inline bool addPeer(const uint8_t mac[6]) {
  if (esp_now_is_peer_exist(mac)) return true;
  esp_now_peer_num_t n;
  if (esp_now_get_peer_num(&n) == ESP_OK && n.total_num >= ESP_NOW_MAX_TOTAL_PEER_NUM - 1) {
    esp_now_peer_info_t old;  // full (a lot of remotes over time): forget one
    if (esp_now_fetch_peer(true, &old) == ESP_OK) esp_now_del_peer(old.peer_addr);
  }
  esp_now_peer_info_t p = {};
  memcpy(p.peer_addr, mac, 6);
  p.channel = 0;  // whatever the radio is on (CHANNEL)
  p.ifidx = WIFI_IF_STA;
  return esp_now_add_peer(&p) == ESP_OK;
}

inline bool send(const uint8_t to[6], const char *msg, size_t n) {
  static uint8_t id = 0;
  if (n > (size_t)MAX_MSG || !addPeer(to)) return false;
  int parts = n ? (n + PART - 1) / PART : 1;
  id++;
  bool ok = true;
  for (int i = 0; i < parts; i++) {
    uint8_t f[ESP_NOW_MAX_DATA_LEN];
    size_t len = n - i * PART < (size_t)PART ? n - i * PART : PART;
    f[0] = MAGIC, f[1] = id, f[2] = i, f[3] = parts;
    memcpy(f + HDR, msg + i * PART, len);
    ok &= esp_now_send(to, f, HDR + len) == ESP_OK;
  }
  return ok;
}

// A received frame, copied out of the Wi-Fi task's callback into a queue.
struct Frame {
  uint8_t mac[6];
  uint8_t len;
  uint8_t d[ESP_NOW_MAX_DATA_LEN];
};

// Puts one sender's message back together; parts may arrive in any order. A
// frame from another sender or with another id starts afresh.
struct Assembler {
  uint8_t from[6] = {}, id = 0, parts = 0, got = 0;
  int last = 0;  // bytes in the final part
  char buf[MAX_MSG + 1];

  // -> the message length once complete (buf is NUL-terminated), else 0
  int feed(const Frame &f) {
    if (f.len <= HDR || f.d[0] != MAGIC || !f.d[3] || f.d[3] > MAX_PARTS || f.d[2] >= f.d[3]) return 0;
    if (memcmp(f.mac, from, 6) || f.d[1] != id || f.d[3] != parts) {
      memcpy(from, f.mac, 6);
      id = f.d[1], parts = f.d[3], got = 0;
    }
    int i = f.d[2], len = f.len - HDR;
    if (i < parts - 1 && len != PART) return 0;  // only the last part may be short
    memcpy(buf + i * PART, f.d + HDR, len);
    if (i == parts - 1) last = len;
    got |= 1 << i;
    if (got != (1 << parts) - 1) return 0;
    got = 0;
    int n = (parts - 1) * PART + last;
    buf[n] = 0;
    return n;
  }
};

}  // namespace espl
