// What the screens (ui.cpp) and the link/GPS code (main.cpp) share. Plain C++
// with no Arduino types, so sim/render.py can build ui.cpp on a PC.
#pragma once
#include <stdint.h>

#include "stick.h"

static const int MAX_HOLES = 36;

// From the Pi's last ack (PROTOCOL.md); -1 = not known
struct PiInfo {
  int hole = -1, next = -1;
  int yd[3] = {-1, -1, -1};  // front, center, back yards from the remote
  int cart = -1;             // yards from the remote to the cart
  int cg = -1;               // metres from the cart to the middle of the hole's green
  int holes = 0;             // the cart screen's scorecard; 0 = none
  int8_t par[MAX_HOLES] = {}, sc[MAX_HOLES] = {};  // hole n at n - 1; 0 = no par / no score
  int askId = -1, askYd = -1;  // the cart's screen wants to send it to a marker, this far; -1 = no
  char trolley[12] = "";     // none, idle, driving, manual, stopped
  char res[64] = "";         // reply to the last command, and when it came
  bool resOk = false;
  uint32_t resAt = 0;
};
extern PiInfo pi;
extern Stick stick;

// main.cpp (or the PC renderer's stand-ins)
uint32_t nowMs();
bool paired();
bool radioUp();                     // the cart's radio bridge acknowledges what we send
bool linked();
bool fixFresh();
int fixSats();
float fixAccM();
bool gpsData();
int batteryPct();
void stopNow();                     // STOP burst
void sendGoto(bool green);          // the cart to the next tee, or beside this hole's green
void sendAnswer(int id, bool go);   // to that request: GO or Cancel
bool sendScore(int hole, int strokes);  // false: not linked, or one is still going out
extern uint32_t stopPressed;        // nowMs() of the last STOP, 0 = none

// ui.cpp: LVGL must be set up (display and touch) before uiBegin()
enum UiScreen { UI_HOME, UI_SCORE, UI_GPS, UI_NEXT, UI_FOLLOW, UI_DRIVE };
void uiBegin();
void uiShow(UiScreen s);
void uiTick();                      // every 250 ms: refresh what changes
void uiStick(bool pushed);          // after each stick reading; pushed: a push just started
