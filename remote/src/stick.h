// The thumb joystick, from raw readings to what the cart is told. Plain C++ with no
// Arduino types, so sim/test_stick.py can test it on a PC.
//
// Rules: a push counts only after the stick has been seen at rest (a stick held or
// not wired at start-up drives nothing), and after a STOP, a lost link or the cart
// stopping itself, nothing is sent until the stick is let go and pushed again.
#pragma once
#include <math.h>
#include <stdint.h>
#include <string.h>

struct Stick {
  static const int REST_X = 1620, REST_Y = 1680, TOP = 3150;  // mV, as measured: board.h
  static const int REST_TOL = 250;             // this near those counts as at rest
  static const uint32_t REST_MS = 300;         // for this long, before the first push counts
  static const uint32_t DRIVE_MS = 200;        // PROTOCOL.md; the cart stops 600 ms after the last one
  static const uint32_t ACK_MS = 1000;         // no answer this long while driving: hold
  static constexpr float DEAD = 0.12f;         // of full travel, round the middle
  static constexpr float START = 0.16f;        // a push starts a little further out, so noise can't

  bool ready = false;   // seen at rest since power-on
  bool moved = false;   // being pushed
  bool held = false;    // pushed, but ignored until let go
  float v = 0, w = 0;   // forward 1 .. back -1, right 1 .. left -1

  // One reading in mV. True when a push starts.
  bool feed(int x, int y, uint32_t now) {
    if (!ready) {
      if (abs_(x - REST_X) > REST_TOL || abs_(y - REST_Y) > REST_TOL) n = 0;
      else {
        if (!n) restAt = now, sx = sy = 0;
        sx += x, sy += y, n++;
        if (now - restAt >= REST_MS) cx = sx / n, cy = sy / n, ready = true, n = 0;
      }
      return false;
    }
    float fv = axis(x, cx), fw = axis(y, cy);  // forward and right are the low ends
    if (!moved) {
      n = fabsf(fv) > START || fabsf(fw) > START ? n + 1 : 0;
      if (n < 2) return false;  // two readings in a row: one may be a spike
      moved = true, held = seen = false, n = 0, startAt = now, sentAt = 0;
      v = shape(fv), w = shape(fw);
      return true;
    }
    v = shape(fv), w = shape(fw);
    if (!v && !w) moved = held = false, zeros = 2;
    return false;
  }

  // STOP, or leaving the Drive screen: nothing more from this push
  void hold() {
    if (moved && !held) held = true, zeros = 2;
  }

  enum Msg { NONE, DRIVE, LET_GO };
  // What to send now: v, w every DRIVE_MS while driving; 0, 0 twice once it ends.
  Msg due(bool linked, const char *trolley, uint32_t ackAge, uint32_t now) {
    if (moved && !held) {
      // stopped from its own screen or by itself (keep-out ground, say). Only once it
      // was seen driving: "stopped" may be left over from before this push
      if (!strcmp(trolley, "manual")) seen = true;
      bool stopped = seen && !strcmp(trolley, "stopped");
      if (!linked || stopped || (now - startAt > ACK_MS && ackAge > ACK_MS)) hold();
    }
    if (moved && !held) {
      if (sentAt && now - sentAt < DRIVE_MS) return NONE;
      sentAt = now ? now : 1;
      return DRIVE;
    }
    if (!zeros || (zeros == 1 && now - zeroAt < 100)) return NONE;
    zeros--, zeroAt = now;
    return LET_GO;
  }

 private:
  int n = 0, cx = REST_X, cy = REST_Y, zeros = 0;
  int64_t sx = 0, sy = 0;
  uint32_t restAt = 0, startAt = 0, sentAt = 0, zeroAt = 0;
  bool seen = false;

  static int abs_(int a) { return a < 0 ? -a : a; }
  static float axis(int mv, int c) {
    float a = mv < c ? (float)(c - mv) / c : -(float)(mv - c) / (TOP - c);
    return a > 1 ? 1 : a < -1 ? -1 : a;
  }
  static float shape(float a) {  // nothing in the dead zone, then from 0 up to 1
    float m = (fabsf(a) - DEAD) / (1 - DEAD);
    return m <= 0 ? 0 : a < 0 ? -m : m;
  }
};
