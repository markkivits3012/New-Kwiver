// The remote's screens, drawn with LVGL on the 240x280 LCD:
//   Home     four tiles (Control, Follow, GPS, Next tee) with STOP across the middle
//   Control  hold an arrow to drive the cart; it stops when you let go
//   GPS      front/center/back yards to the green on the cart's screen, and to the cart
//   Next tee asks "Send the cart to hole N tee?" before anything moves
//   Follow   not built yet
// STOP is on every screen and acts on touch-down; everything else on release.
// Buttons get a top-lit gradient, a light top edge and a drop shadow, and sink
// when pressed. sim/render.py builds this file on a PC to draw the screens.
#include <lvgl.h>
#include <stdio.h>
#include <string.h>

#include "remote.h"

static const uint32_t ASK_MS = 8000;      // unanswered "Send the cart?" goes back home
static const uint32_t REPLY_MS = 3000;    // no answer from the Pi this long: say so
static const uint32_t RESULT_MS = 4000;   // how long the Pi's answer stays up

struct Tone { uint32_t top, bottom, edge; };
static const Tone T_CONTROL = {0x3A8BF0, 0x15459A, 0x9CC6FF};
static const Tone T_FOLLOW = {0x5A6570, 0x30373E, 0x8E9AA6};
static const Tone T_GPS = {0x27BA72, 0x0E6B3B, 0x8BEDBA};
static const Tone T_NEXT = {0xF5A33A, 0xA0570B, 0xFFD69A};
static const Tone T_STOP = {0xFF5560, 0xB0101B, 0xFFC2C6};
static const Tone T_GREY = {0x4E5861, 0x262C31, 0x87929C};
static const uint32_t BG_TOP = 0x16281E, BG_BOTTOM = 0x050907, WHITE = 0xFFFFFF, MUTED = 0xA7B3AC,
                      AMBER = 0xFFC24D, GREEN = 0x52E592, RED = 0xFF6066, CHIP = 0x1C2B23;

static lv_obj_t *scr[5];
static UiScreen cur = UI_HOME;
static lv_obj_t *status;                           // on the top layer: every screen
static lv_obj_t *gpsSub, *nextSub, *homeLine;      // home
static lv_obj_t *arrows[4], *driveLine;            // control
static lv_obj_t *gHole, *gCenter, *gFront, *gBack, *gInfo;  // gps
static lv_obj_t *nAsk, *nAskHole, *nMsgBox, *nMsg;  // next tee
enum Phase { ASK, NO_LINK, SENT, DONE };
static Phase phase;
static uint32_t phaseAt;

// ---- building blocks ---------------------------------------------------------------------
static lv_color_t hex(uint32_t c) { return lv_color_hex(c); }

static lv_obj_t *label(lv_obj_t *p, const lv_font_t *f, uint32_t color, const char *txt) {
  lv_obj_t *l = lv_label_create(p);
  lv_obj_set_style_text_font(l, f, 0);
  lv_obj_set_style_text_color(l, hex(color), 0);
  lv_label_set_text(l, txt);
  return l;
}

static void raised(lv_obj_t *o, const Tone &t, int radius) {
  lv_obj_clear_flag(o, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_style_radius(o, radius, 0);
  lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(o, hex(t.top), 0);
  lv_obj_set_style_bg_grad_color(o, hex(t.bottom), 0);
  lv_obj_set_style_bg_grad_dir(o, LV_GRAD_DIR_VER, 0);
  lv_obj_set_style_border_width(o, 2, 0);
  lv_obj_set_style_border_side(o, LV_BORDER_SIDE_TOP, 0);  // lit from above
  lv_obj_set_style_border_color(o, hex(t.edge), 0);
  lv_obj_set_style_border_opa(o, LV_OPA_70, 0);
  lv_obj_set_style_shadow_width(o, 16, 0);
  lv_obj_set_style_shadow_ofs_y(o, 6, 0);
  lv_obj_set_style_shadow_color(o, lv_color_black(), 0);
  lv_obj_set_style_shadow_opa(o, LV_OPA_80, 0);
  lv_obj_set_style_text_color(o, hex(WHITE), 0);
  // pressed: sinks, gradient turns over, shadow tucks in
  lv_obj_set_style_bg_color(o, hex(t.bottom), LV_STATE_PRESSED);
  lv_obj_set_style_bg_grad_color(o, hex(t.top), LV_STATE_PRESSED);
  lv_obj_set_style_border_opa(o, LV_OPA_20, LV_STATE_PRESSED);
  lv_obj_set_style_translate_y(o, 3, LV_STATE_PRESSED);
  lv_obj_set_style_shadow_ofs_y(o, 2, LV_STATE_PRESSED);
  lv_obj_set_style_shadow_width(o, 6, LV_STATE_PRESSED);
}

static lv_obj_t *button(lv_obj_t *p, int x, int y, int w, int h, const Tone &t, int radius) {
  lv_obj_t *b = lv_btn_create(p);
  lv_obj_set_pos(b, x, y);
  lv_obj_set_size(b, w, h);
  raised(b, t, radius);
  return b;
}

static lv_obj_t *textButton(lv_obj_t *p, int x, int y, int w, int h, const Tone &t, const lv_font_t *f,
                            const char *txt) {
  lv_obj_t *b = button(p, x, y, w, h, t, 14);
  lv_obj_center(label(b, f, WHITE, txt));
  return b;
}

static lv_obj_t *screen() {
  lv_obj_t *s = lv_obj_create(NULL);
  lv_obj_clear_flag(s, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_style_bg_opa(s, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(s, hex(BG_TOP), 0);
  lv_obj_set_style_bg_grad_color(s, hex(BG_BOTTOM), 0);
  lv_obj_set_style_bg_grad_dir(s, LV_GRAD_DIR_VER, 0);
  return s;
}

// ---- events ---------------------------------------------------------------------------------
static void onStop(lv_event_t *) { stopNow(); }

static void onGo(lv_event_t *e) { uiShow((UiScreen)(intptr_t)lv_event_get_user_data(e)); }

static const int8_t DRIVE[4][2] = {{1, 0}, {-1, 0}, {0, -1}, {0, 1}};  // up, down, left, right

static void onArrow(lv_event_t *e) {
  intptr_t i = (intptr_t)lv_event_get_user_data(e);
  if (lv_event_get_code(e) == LV_EVENT_PRESSED && linked()) driveSet(DRIVE[i][0], DRIVE[i][1]);
  else driveSet(0, 0);  // released, or slid off the arrow
}

static void stopButton(lv_obj_t *b) { lv_obj_add_event_cb(b, onStop, LV_EVENT_PRESSED, NULL); }

// the wide STOP at the bottom of the GPS, Next tee and Follow screens
static void stopBar(lv_obj_t *s) {
  lv_obj_t *b = textButton(s, 12, 222, 216, 46, T_STOP, &lv_font_montserrat_28, "STOP");
  lv_obj_set_style_radius(b, 16, 0);
  stopButton(b);
}

static void backButton(lv_obj_t *s, const char *title) {
  lv_obj_t *b = textButton(s, 10, 32, 82, 36, T_GREY, &lv_font_montserrat_16, LV_SYMBOL_LEFT " Back");
  lv_obj_add_event_cb(b, onGo, LV_EVENT_CLICKED, (void *)UI_HOME);
  if (title) lv_obj_align(label(s, &lv_font_montserrat_20, WHITE, title), LV_ALIGN_TOP_RIGHT, -16, 39);
}

// ---- home --------------------------------------------------------------------------------------
static void tile(lv_obj_t *s, int x, int y, const Tone &t, UiScreen go, const char *icon, const char *name,
                 bool top, lv_obj_t **sub) {
  lv_obj_t *b = button(s, x, y, 111, 107, t, 22);
  lv_obj_add_event_cb(b, onGo, LV_EVENT_CLICKED, (void *)go);
  uint32_t c = go == UI_FOLLOW ? MUTED : WHITE;
  // keep the words clear of STOP, which covers the tiles' inner corners
  if (top) {
    lv_obj_align(label(b, &lv_font_montserrat_24, c, icon), LV_ALIGN_TOP_MID, 0, 12);
    lv_obj_align(label(b, &lv_font_montserrat_16, c, name), LV_ALIGN_TOP_MID, 0, 46);
  } else {
    lv_obj_align(label(b, &lv_font_montserrat_16, c, name), LV_ALIGN_BOTTOM_MID, 0, -44);
  }
  if (sub) {
    *sub = label(b, &lv_font_montserrat_20, c, "");
    lv_obj_align(*sub, LV_ALIGN_BOTTOM_MID, 0, -16);
  }
}

static void buildHome(lv_obj_t *s) {
  tile(s, 6, 30, T_CONTROL, UI_CONTROL, LV_SYMBOL_LEFT LV_SYMBOL_UP LV_SYMBOL_RIGHT, "Control", true, NULL);
  tile(s, 123, 30, T_FOLLOW, UI_FOLLOW, LV_SYMBOL_LOOP, "Follow", true, NULL);
  tile(s, 6, 143, T_GPS, UI_GPS, NULL, LV_SYMBOL_GPS " GPS", false, &gpsSub);
  tile(s, 123, 143, T_NEXT, UI_NEXT, NULL, LV_SYMBOL_NEXT " Next tee", false, &nextSub);
  lv_obj_t *stop = textButton(s, 52, 100, 136, 80, T_STOP, &lv_font_montserrat_36, "STOP");
  lv_obj_set_style_radius(stop, 22, 0);
  lv_obj_set_style_border_side(stop, LV_BORDER_SIDE_FULL, 0);  // a white rim, like the sign
  lv_obj_set_style_border_width(stop, 3, 0);
  lv_obj_set_style_border_color(stop, hex(WHITE), 0);
  lv_obj_set_style_border_opa(stop, LV_OPA_90, 0);
  lv_obj_set_style_border_opa(stop, LV_OPA_60, LV_STATE_PRESSED);
  lv_obj_set_style_shadow_width(stop, 24, 0);
  stopButton(stop);
  homeLine = label(s, &lv_font_montserrat_14, MUTED, "");
  lv_obj_align(homeLine, LV_ALIGN_BOTTOM_MID, 0, -6);
}

// ---- control --------------------------------------------------------------------------------------
static void buildControl(lv_obj_t *s) {
  backButton(s, "Drive");
  static const int box[4][4] = {{85, 76, 70, 54}, {85, 198, 70, 54}, {10, 136, 70, 58}, {160, 136, 70, 58}};
  static const char *icon[4] = {LV_SYMBOL_UP, LV_SYMBOL_DOWN, LV_SYMBOL_LEFT, LV_SYMBOL_RIGHT};
  for (int i = 0; i < 4; i++) {
    lv_obj_t *b = button(s, box[i][0], box[i][1], box[i][2], box[i][3], T_CONTROL, 16);
    lv_obj_center(label(b, &lv_font_montserrat_28, WHITE, icon[i]));
    // greyed while not linked: nothing would move
    lv_obj_set_style_bg_color(b, hex(T_GREY.top), LV_STATE_DISABLED);
    lv_obj_set_style_bg_grad_color(b, hex(T_GREY.bottom), LV_STATE_DISABLED);
    lv_obj_set_style_border_color(b, hex(T_GREY.edge), LV_STATE_DISABLED);
    lv_obj_add_event_cb(b, onArrow, LV_EVENT_PRESSED, (void *)(intptr_t)i);
    lv_obj_add_event_cb(b, onArrow, LV_EVENT_RELEASED, (void *)(intptr_t)i);
    lv_obj_add_event_cb(b, onArrow, LV_EVENT_PRESS_LOST, (void *)(intptr_t)i);
    arrows[i] = b;
  }
  stopButton(textButton(s, 85, 136, 70, 58, T_STOP, &lv_font_montserrat_16, "STOP"));
  driveLine = label(s, &lv_font_montserrat_14, MUTED, "");
  lv_obj_align(driveLine, LV_ALIGN_BOTTOM_MID, 0, -6);
}

// ---- gps ----------------------------------------------------------------------------------------------
static lv_obj_t *chip(lv_obj_t *s, int x, const char *name) {
  lv_obj_t *c = lv_obj_create(s);
  lv_obj_clear_flag(c, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_pos(c, x, 150);
  lv_obj_set_size(c, 102, 40);
  lv_obj_set_style_radius(c, 12, 0);
  lv_obj_set_style_bg_opa(c, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(c, hex(CHIP), 0);
  lv_obj_set_style_border_width(c, 1, 0);
  lv_obj_set_style_border_color(c, hex(0x33473C), 0);
  lv_obj_align(label(c, &lv_font_montserrat_14, MUTED, name), LV_ALIGN_LEFT_MID, 10, 0);
  lv_obj_t *v = label(c, &lv_font_montserrat_20, WHITE, "--");
  lv_obj_align(v, LV_ALIGN_RIGHT_MID, -10, 0);
  return v;
}

static void buildGps(lv_obj_t *s) {
  backButton(s, NULL);
  gHole = label(s, &lv_font_montserrat_20, WHITE, "");
  lv_obj_align(gHole, LV_ALIGN_TOP_RIGHT, -16, 39);
  gCenter = label(s, &lv_font_montserrat_48, WHITE, "--");
  lv_obj_align(gCenter, LV_ALIGN_TOP_MID, 0, 78);
  lv_obj_align(label(s, &lv_font_montserrat_14, MUTED, "yards to the center"), LV_ALIGN_TOP_MID, 0, 128);
  gFront = chip(s, 14, "Front");
  gBack = chip(s, 124, "Back");
  gInfo = label(s, &lv_font_montserrat_14, MUTED, "");
  lv_obj_align(gInfo, LV_ALIGN_TOP_MID, 0, 198);
  stopBar(s);
}

// ---- next tee ------------------------------------------------------------------------------------------
static void onAnswer(lv_event_t *e) {
  if (!lv_event_get_user_data(e)) return uiShow(UI_HOME);
  sendNextTee();
  phase = SENT, phaseAt = nowMs();
  lv_label_set_text(nMsg, "Sending...");
  lv_obj_set_style_text_color(nMsg, hex(WHITE), 0);
  lv_obj_add_flag(nAsk, LV_OBJ_FLAG_HIDDEN);
  lv_obj_clear_flag(nMsgBox, LV_OBJ_FLAG_HIDDEN);
}

static lv_obj_t *panel(lv_obj_t *s) {
  lv_obj_t *p = lv_obj_create(s);
  lv_obj_remove_style_all(p);
  lv_obj_clear_flag(p, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_size(p, 240, 220);
  return p;
}

static void buildNext(lv_obj_t *s) {
  nAsk = panel(s);  // the question and its buttons
  lv_obj_align(label(nAsk, &lv_font_montserrat_16, MUTED, "Send the cart to"), LV_ALIGN_TOP_MID, 0, 56);
  nAskHole = label(nAsk, &lv_font_montserrat_28, WHITE, "");
  lv_obj_align(nAskHole, LV_ALIGN_TOP_MID, 0, 80);
  lv_obj_t *no = textButton(nAsk, 12, 134, 104, 66, T_GREY, &lv_font_montserrat_20, "Cancel");
  lv_obj_t *go = textButton(nAsk, 124, 134, 104, 66, T_GPS, &lv_font_montserrat_28, "GO");
  lv_obj_add_event_cb(no, onAnswer, LV_EVENT_CLICKED, NULL);
  lv_obj_add_event_cb(go, onAnswer, LV_EVENT_CLICKED, (void *)1);

  nMsgBox = panel(s);  // the cart's answer, or why it can't be asked
  backButton(nMsgBox, NULL);
  nMsg = label(nMsgBox, &lv_font_montserrat_20, WHITE, "");
  lv_label_set_long_mode(nMsg, LV_LABEL_LONG_WRAP);
  lv_obj_set_width(nMsg, 210);
  lv_obj_set_style_text_align(nMsg, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_align(nMsg, LV_ALIGN_TOP_MID, 0, 96);
  stopBar(s);
}

static void show(lv_obj_t *o, bool on) {
  if (on) lv_obj_clear_flag(o, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

static void nextSetup() {
  bool ok = linked() && pi.next > 0;
  phase = ok ? ASK : NO_LINK;
  phaseAt = nowMs();
  if (ok) lv_label_set_text_fmt(nAskHole, "Hole %d tee?", pi.next);
  else lv_label_set_text(nMsg, linked() ? "The cart's screen isn't showing a hole." : "Not linked to the cart.");
  lv_obj_set_style_text_color(nMsg, hex(AMBER), 0);
  show(nAsk, ok);
  show(nMsgBox, !ok);
}

// ---- follow ----------------------------------------------------------------------------------------------
static void buildFollow(lv_obj_t *s) {
  backButton(s, NULL);
  lv_obj_align(label(s, &lv_font_montserrat_48, MUTED, LV_SYMBOL_LOOP), LV_ALIGN_TOP_MID, 0, 80);
  lv_obj_align(label(s, &lv_font_montserrat_24, WHITE, "Follow me"), LV_ALIGN_TOP_MID, 0, 138);
  lv_obj_align(label(s, &lv_font_montserrat_16, AMBER, "Coming soon"), LV_ALIGN_TOP_MID, 0, 172);
  stopBar(s);
}

// ---- status and refresh ------------------------------------------------------------------------------------
static const char *battery(int p) {
  return p > 80 ? LV_SYMBOL_BATTERY_FULL : p > 60 ? LV_SYMBOL_BATTERY_3 : p > 35 ? LV_SYMBOL_BATTERY_2
       : p > 10 ? LV_SYMBOL_BATTERY_1 : LV_SYMBOL_BATTERY_EMPTY;
}

static void refreshStatus() {
  const char *word;
  uint32_t c;
  if (!paired()) word = "Not paired", c = AMBER;
  else if (!wifiUp()) word = "No hotspot", c = RED;
  else if (linked()) word = "Linked", c = GREEN;
  else word = "Finding cart", c = AMBER;
  int b = batteryPct();
  lv_label_set_text_fmt(status, "#%06lx " LV_SYMBOL_WIFI "# %s    %s %d%%", (unsigned long)c, word, battery(b), b);
}

static const char *trolleyLine() {
  const char *t = pi.trolley;
  if (stopPressed && nowMs() - stopPressed < 15000)
    return !strcmp(t, "stopped") ? "Cart stopped" : !strcmp(t, "none") ? "No trolley" : "STOP sent";
  if (!linked()) return "";
  if (!strcmp(t, "idle")) return "Cart ready";
  if (!strcmp(t, "driving")) return "Cart on its way";
  if (!strcmp(t, "manual")) return "Driving by hand";
  if (!strcmp(t, "stopped")) return "Cart stopped";
  return "No trolley";
}

static void yd(lv_obj_t *l, int v, bool ok) {
  if (ok && v >= 0) lv_label_set_text_fmt(l, "%d", v);
  else lv_label_set_text(l, "--");
}

static void refresh() {
  refreshStatus();
  bool l = linked(), fix = fixFresh();
  switch (cur) {
    case UI_HOME:
      if (l && pi.yd[1] >= 0) lv_label_set_text_fmt(gpsSub, "%d yd", pi.yd[1]);
      else lv_label_set_text(gpsSub, "");
      if (l && pi.next > 0) lv_label_set_text_fmt(nextSub, "hole %d", pi.next);
      else lv_label_set_text(nextSub, "");
      lv_label_set_text(homeLine, trolleyLine());
      break;
    case UI_CONTROL:
      for (lv_obj_t *a : arrows) {
        if (l) lv_obj_clear_state(a, LV_STATE_DISABLED);
        else lv_obj_add_state(a, LV_STATE_DISABLED);
      }
      if (!l) driveSet(0, 0);
      lv_label_set_text(driveLine, l ? trolleyLine() : "Not linked: arrows are off");
      break;
    case UI_GPS: {
      bool ok = l && pi.hole > 0;
      if (ok) lv_label_set_text_fmt(gHole, "Hole %d", pi.hole);
      else lv_label_set_text(gHole, "No hole");
      yd(gCenter, pi.yd[1], ok && fix);
      yd(gFront, pi.yd[0], ok && fix);
      yd(gBack, pi.yd[2], ok && fix);
      char g[24];
      if (!gpsData()) snprintf(g, sizeof g, "No GPS data");
      else if (!fix) snprintf(g, sizeof g, "No GPS fix");
      else snprintf(g, sizeof g, "%d sats  +/-%d m", fixSats(), (int)(fixAccM() + 0.5f));
      if (l && pi.cart >= 0) lv_label_set_text_fmt(gInfo, "Cart %d yd    %s", pi.cart, g);
      else lv_label_set_text(gInfo, g);
      lv_obj_set_style_text_color(gInfo, hex(fix ? MUTED : AMBER), 0);
      break;
    }
    case UI_NEXT: {
      uint32_t age = nowMs() - phaseAt;
      if (phase == ASK && age > ASK_MS) return uiShow(UI_HOME);
      if (phase == SENT && (pi.resAt > phaseAt || age > REPLY_MS)) {
        bool got = pi.resAt > phaseAt;
        lv_label_set_text(nMsg, got ? pi.res : "No answer from the cart.");
        lv_obj_set_style_text_color(nMsg, hex(got && pi.resOk ? GREEN : AMBER), 0);
        phase = DONE, phaseAt = nowMs();
      } else if ((phase == DONE || phase == NO_LINK) && age > RESULT_MS) {
        return uiShow(UI_HOME);
      }
      break;
    }
    default: break;
  }
}

// ---- entry points ---------------------------------------------------------------------------------------------
void uiBegin() {
  void (*build[5])(lv_obj_t *) = {buildHome, buildControl, buildGps, buildNext, buildFollow};
  for (int i = 0; i < 5; i++) build[i](scr[i] = screen());
  status = label(lv_layer_top(), &lv_font_montserrat_16, WHITE, "");
  lv_label_set_recolor(status, true);
  lv_obj_align(status, LV_ALIGN_TOP_MID, 0, 5);
  uiShow(UI_HOME);
}

void uiShow(UiScreen s) {
  if (cur == UI_CONTROL && s != UI_CONTROL) driveSet(0, 0);
  cur = s;
  if (s == UI_NEXT) nextSetup();
  refresh();
  lv_scr_load(scr[s]);
}

void uiTick() { refresh(); }
