// The link to the Pi: lines on a UART, each with a checksum, because these wires run
// beside motor wiring and a garbled speed must never be obeyed. Plain C++ with no
// Arduino types, so sim/test_link.py can test it on a PC. Keep in step with
// server/motorlink.py; the messages are in README.md ("The link to the Pi").
//
//   $<text>*<CRC-16 of the text, 4 hex digits>\n
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <string.h>

namespace pilink {

inline uint16_t crc(const char *s, size_t n) {  // CRC-16/CCITT, start 0xFFFF: Python's binascii.crc_hqx
  uint16_t c = 0xFFFF;
  while (n--) {
    c ^= (uint16_t)(uint8_t)*s++ << 8;
    for (int i = 0; i < 8; i++) c = c & 0x8000 ? (c << 1) ^ 0x1021 : c << 1;
  }
  return c;
}

inline int frame(char *out, size_t size, const char *text) {
  return snprintf(out, size, "$%s*%04X\n", text, crc(text, strlen(text)));
}

enum Kind { NOTHING, STOP, DRIVE };
static const int MAX_CMPH = 400;  // nothing faster is obeyed; server/store.py SPEED_RANGE
struct Command { Kind kind; int left, right; };  // 1/100 mph, + forward

// Feed it every byte; a whole, intact command comes out, anything else is dropped.
struct Reader {
  char buf[40];
  uint8_t n = 0;
  bool in = false;  // since a $

  Command feed(char ch) {
    Command none = {NOTHING, 0, 0};
    if (ch == '$') {
      in = true, n = 0;
      return none;
    }
    if (!in) return none;
    if (ch != '\n' && ch != '\r') {
      if (n < sizeof buf - 1) buf[n++] = ch;
      else in = false;  // too long to be ours
      return none;
    }
    in = false;
    buf[n] = 0;
    unsigned sum;
    char junk;
    if (n < 6 || buf[n - 5] != '*' || sscanf(buf + n - 4, "%4x%c", &sum, &junk) != 1) return none;
    buf[n - 5] = 0;
    if (crc(buf, n - 5) != sum) return none;
    Command c = {DRIVE, 0, 0};
    if (!strcmp(buf, "S")) c.kind = STOP;
    else if (sscanf(buf, "V %d %d%c", &c.left, &c.right, &junk) != 2 || c.left < -MAX_CMPH ||
             c.left > MAX_CMPH || c.right < -MAX_CMPH || c.right > MAX_CMPH) return none;
    return c;
  }
};

}  // namespace pilink
