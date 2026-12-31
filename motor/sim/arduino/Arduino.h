// Just enough Arduino to run src/main.cpp on a PC: test_link.py talks to it on
// stdin / stdout as the Pi (Serial1); the USB monitor and the pins go to stderr.
#pragma once
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <string>
#include <thread>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
extern "C" __declspec(dllimport) unsigned __stdcall timeBeginPeriod(unsigned);
#endif
using std::min;
using std::max;
#define IRAM_ATTR
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLDOWN 2
#define SERIAL_8N1 0
#define constrain(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))
extern int pins[64], pwm[4];
inline uint32_t micros() {
  using namespace std::chrono;
  static auto t0 = steady_clock::now();
  return (uint32_t)duration_cast<microseconds>(steady_clock::now() - t0).count();
}
inline uint32_t millis() { return micros() / 1000; }
inline void delay(int ms) { std::this_thread::sleep_for(std::chrono::milliseconds(ms)); }
inline void delayMicroseconds(int) {}
extern float batteryV;  // -1 = nothing connected: the pin floats at 2 V until it's pulled down
extern bool pulledDown;
inline void pinMode(int, int mode) { pulledDown = mode == INPUT_PULLDOWN; }
inline uint32_t analogReadMilliVolts(int) {
  return batteryV >= 0 ? batteryV * 1000 * 4.7f / 92.7f : pulledDown ? 0 : 2000;
}
inline void digitalWrite(int p, int v) { pins[p] = v; }
inline int digitalRead(int p) { return pins[p]; }
inline void noInterrupts() {}
inline void interrupts() {}
inline void ledcSetup(int, int, int) {}
inline void ledcAttachPin(int, int) {}
inline void ledcWrite(int c, int v) { pwm[c] = v; }
typedef int hw_timer_t;
inline hw_timer_t *timerBegin(int, int, bool) { return nullptr; }
inline void timerAttachInterrupt(hw_timer_t *, void (*)(), bool) {}
inline void timerAlarmWrite(hw_timer_t *, int, bool) {}
inline void timerAlarmEnable(hw_timer_t *) {}

struct String : std::string {
  String(const char *s = "") : std::string(s) {}
  void trim() {
    while (size() && isspace(back())) pop_back();
    while (size() && isspace(front())) erase(begin());
  }
  void toUpperCase() { for (char &c : *this) c = toupper(c); }
  String substring(int i) const { return String(c_str() + min((size_t)i, size())); }
  int toInt() const { return atoi(c_str()); }
  void remove(int i) { erase(i); }
};

struct Port {
  FILE *out = nullptr;
  char ring[4096];
  std::atomic<unsigned> head{0}, tail{0};
  void begin(int, int = 0, int = 0, int = 0) {}
  int available() { return head - tail; }
  int read() { return (uint8_t)ring[tail++ % sizeof ring]; }
  void write(const uint8_t *b, int n) { fwrite(b, 1, n, out), fflush(out); }
  void println(const char *s) { fprintf(out, "%s\n", s), fflush(out); }
  void printf(const char *f, ...) {
    va_list a;
    va_start(a, f);
    vfprintf(out, f, a), fflush(out);
    va_end(a);
  }
};
extern Port Serial, Serial1;
