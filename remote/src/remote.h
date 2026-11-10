// What the screens (ui.cpp) and the link/GPS code (main.cpp) share. Plain C++
// with no Arduino types, so sim/render.py can build ui.cpp on a PC.
#pragma once
#include <stdint.h>

// From the Pi's last ack (PROTOCOL.md); -1 = not known
struct PiInfo {
  int hole = -1, next = -1;
  int yd[3] = {-1, -1, -1};  // front, center, back yards from the remote
  int cart = -1;             // yards from the remote to the cart
  char trolley[12] = "";     // none, idle, driving, manual, stopped
  char res[64] = "";         // reply to the last command, and when it came
  bool resOk = false;
  uint32_t resAt = 0;
};
extern PiInfo pi;

// main.cpp (or the PC renderer's stand-ins)
uint32_t nowMs();
bool paired();
bool wifiUp();
bool linked();
bool fixFresh();
int fixSats();
float fixAccM();
bool gpsData();
int batteryPct();
void stopNow();                     // STOP burst; also ends manual driving
void driveSet(int8_t v, int8_t w);  // hold-to-drive; 0, 0 = let go
void sendNextTee();
extern uint32_t stopPressed;        // nowMs() of the last STOP, 0 = none

// ui.cpp: LVGL must be set up (display and touch) before uiBegin()
enum UiScreen { UI_HOME, UI_CONTROL, UI_GPS, UI_NEXT, UI_FOLLOW };
void uiBegin();
void uiShow(UiScreen s);
void uiTick();                      // every 250 ms: refresh what changes
