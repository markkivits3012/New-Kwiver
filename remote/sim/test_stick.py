#!/usr/bin/env python3
"""Test the joystick rules (src/stick.h) on a PC: python remote/sim/test_stick.py
Needs zig, like render.py:  python -m pip install ziglang"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = r'''
#include <stdio.h>
#include "stick.h"
static int bad = 0;
#define CHECK(c) do { if (!(c)) bad++, printf("FAIL line %d: %s\n", __LINE__, #c); } while (0)

struct Sim {  // 20 ms a step, like the firmware
  Stick s; uint32_t t = 1000; int drives = 0, zeros = 0, starts = 0;
  const char *trolley = "idle"; bool link = true; uint32_t ackAge = 0;
  void run(int x, int y, int ms) {
    for (int i = 0; i < ms; i += 20, t += 20) {
      starts += s.feed(x, y, t);
      Stick::Msg m = s.due(link, trolley, ackAge, t);
      drives += m == Stick::DRIVE, zeros += m == Stick::LET_GO;
      if (m == Stick::DRIVE && strcmp(trolley, "none")) trolley = "manual";
    }
  }
  void clear() { drives = zeros = starts = 0; }
};
static const int X = 1622, Y = 1681;

int main() {
  { Sim a; a.run(0, Y, 2000); CHECK(!a.s.ready && !a.drives);          // held at power-on: nothing
    a.run(X, Y, 500); CHECK(a.s.ready); a.run(0, Y, 1000);
    CHECK(a.starts == 1 && a.drives == 5 && a.s.v == 1 && a.s.w == 0);
    a.run(X, Y, 1000); CHECK(a.zeros == 2 && !a.s.moved && a.drives == 5); }
  { Sim a; a.run(X, Y, 500);                                          // directions
    a.run(3163, Y, 200); CHECK(a.s.v == -1 && a.s.w == 0); a.run(X, Y, 100);
    a.run(X, 3163, 200); CHECK(a.s.w == -1 && a.s.v == 0); a.run(X, Y, 100);
    a.run(X, 0, 200); CHECK(a.s.w == 1); a.run(X, Y, 100);
    a.run(X / 2, Y, 200); CHECK(a.s.v > 0.35f && a.s.v < 0.5f); }
  { Sim a; a.run(X, Y, 500); a.run(X + 120, Y - 120, 2000); CHECK(!a.starts);  // small wobble
    a.run(X, Y, 100); a.run(0, Y, 20); a.run(X, Y, 200); CHECK(!a.starts); }   // one spike
  { Sim a; a.run(X, Y, 500); a.run(0, Y, 1000); a.clear();            // STOP with the stick pushed
    a.s.hold(); a.trolley = "stopped"; a.run(0, Y, 3000); CHECK(!a.drives && a.zeros == 2 && a.s.held);
    a.run(X, Y, 500); a.run(0, Y, 400); CHECK(a.drives == 2 && !a.s.held); } // pushed again: drives
  { Sim a; a.run(X, Y, 500); a.run(0, Y, 1000); a.clear();            // stopped on the cart's screen
    a.trolley = "stopped"; a.run(0, Y, 1000); CHECK(!a.drives && a.s.held); }
  { Sim a; a.run(X, Y, 500); a.link = false; a.run(0, Y, 500);        // link comes up mid-push
    a.link = true; a.run(0, Y, 2000); CHECK(!a.drives && a.s.held); }
  { Sim a; a.run(X, Y, 500); a.run(0, Y, 1200); a.clear();            // answers stop coming
    a.ackAge = 1100; a.run(0, Y, 100); a.ackAge = 0; a.run(0, Y, 1000); CHECK(!a.drives && a.s.held); }
  { Sim a; a.t = 0xFFFFFF00u; a.run(X, Y, 500); a.run(0, Y, 1000); CHECK(a.drives == 5); }  // millis() wraps
  puts(bad ? "stick: FAILED" : "stick: all passed");
  return bad;
}
'''
with tempfile.TemporaryDirectory() as tmp:
    cpp, exe = os.path.join(tmp, "t.cpp"), os.path.join(tmp, "t.exe")
    with open(cpp, "w") as f:
        f.write(SRC)
    if subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", cpp, "-o", exe,
                       "-I", os.path.join(HERE, "..", "src")]).returncode:
        sys.exit("didn't compile")
    sys.exit(subprocess.run([exe]).returncode)
