// The remote's screens, drawn with LVGL on the 240x280 LCD:
//   Home     four icon tiles (Score, Follow, GPS, Next tee) round an octagonal STOP
//   Score    the cart screen's scorecard: a header with the hole, its par and the
//            round so far, then a big score between four arrows: swipe up/down
//            to change it, left for the next hole, right for the hole before
//   GPS      front/center/back yards to the green on the cart's screen, and to the cart
//   Next tee asks "Send the cart to hole N tee?" before anything moves. With the
//            cart more than GREEN_FAR_M from the green it shows a flag and asks
//            about this hole's green instead, with "Hole N tee instead" too
//   Follow   not built yet
//   Drive    opens by itself when the joystick is pushed, over any screen, and goes
//            back to that screen DRIVE_BACK_MS after the stick is let go
// STOP is on every screen and acts on touch-down; everything else on release.
// The status line (link, battery) shows on Home only.
// Buttons get a top-lit gradient, a light top edge and a drop shadow, and sink
// when pressed. Icons are drawn from shapes, so they stay sharp at any size.
// sim/render.py builds this file on a PC to draw the screens.
#include <lvgl.h>
#include <stdio.h>
#include <string.h>

#include "remote.h"

static const uint32_t ASK_MS = 8000;      // unanswered "Send the cart?" goes back home
static const uint32_t ASK_GUARD_MS = 700; // the cart's own question pops up: ignore a tap already on its way
static const uint32_t REPLY_MS = 3000;    // no answer from the Pi this long: say so
static const uint32_t RESULT_MS = 4000;   // how long the Pi's answer stays up
static const uint32_t QUIET_MS = 600;     // a score goes out once the swiping stops this long
static const uint32_t RESEND_MS = 2000;   // not on the Pi's card yet: send it again
static const uint32_t GIVE_UP_MS = 30000; // still not there: say it wasn't saved
static const int GREEN_FAR_M = 30;         // the cart this far from the green: offer the green

static const uint32_t DRIVE_BACK_MS = 4000; // stick let go this long: back to the screen before

struct Tone { uint32_t top, bottom, edge; };
static const Tone T_SCORE = {0x3A8BF0, 0x15459A, 0x9CC6FF};
static const Tone T_FOLLOW = {0x5A6570, 0x30373E, 0x8E9AA6};
static const Tone T_GPS = {0x27BA72, 0x0E6B3B, 0x8BEDBA};
static const Tone T_NEXT = {0xF5A33A, 0xA0570B, 0xFFD69A};
static const Tone T_STOP = {0xFF5560, 0xB0101B, 0xFFC2C6};
static const Tone T_GREY = {0x4E5861, 0x262C31, 0x87929C};
static const uint32_t BG_TOP = 0x16281E, BG_BOTTOM = 0x050907, WHITE = 0xFFFFFF, MUTED = 0xA7B3AC,
                      AMBER = 0xFFC24D, GREEN = 0x52E592, RED = 0xFF6066, CHIP = 0x1C2B23,
                      GOLD = 0xFFCC00, ORANGE = 0xFF8A2A;
LV_FONT_DECLARE(font_score);  // the big digits: fonts/make_score_font.py

static lv_obj_t *scr[6];
static UiScreen cur = UI_HOME;
static lv_obj_t *status;                                       // on the top layer: every screen
static lv_obj_t *scoreSub, *gpsSub, *nextSub;                  // home
static lv_obj_t *sHole, *sPar, *sSum, *sNum, *sUp, *sDown, *sPrev, *sNext;  // score
static lv_obj_t *gHole, *gCenter, *gFront, *gBack, *gInfo;     // gps
static lv_obj_t *nAsk, *nAskTop, *nAskHole, *nNo, *nGo, *nInstead, *nMsgBox, *nMsg;  // next tee / green
static lv_obj_t *nextIcon;
static lv_obj_t *dHead, *dSub, *dKnob;                          // drive
static UiScreen driveFrom = UI_HOME;                            // where to go back to
static uint32_t restAt;                                         // the stick was last seen pushed
static bool nGreen;                                             // what GO sends, fixed when asked
enum Phase { ASK, NO_LINK, SENT, DONE };
static Phase phase;
static int nSpot = 0;                       // the request being asked about (pi.askId), 0 = tee or green
static int spotDone = 0;                    // the last one answered: don't ask again
static uint32_t phaseAt;

// Scores entered here that the Pi's card doesn't show yet (0 = none)
static int sIdx = 0;                        // hole shown on Score, 0-based
static int8_t pend[MAX_HOLES];
static uint32_t pendAt[MAX_HOLES], sentAt[MAX_HOLES], lostAt;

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

static void show(lv_obj_t *o, bool on) {
  if (on) lv_obj_clear_flag(o, LV_OBJ_FLAG_HIDDEN);
  else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

// ---- icons ----------------------------------------------------------------------------------
// Drawn on a 56-unit grid, scaled to the object's size, twice: a soft shadow,
// then white. "cut" is the tile's colour, for holes and gaps in the shape.
enum Icon { I_SCORE, I_FOLLOW, I_GPS, I_NEXT, I_FLAG };
struct IconSpec { Icon icon; uint32_t cut; };
static IconSpec nextSpec;  // the Next tee tile's icon: a ball on a tee, or a flag

struct Pen {
  lv_draw_ctx_t *ctx;
  int x0, y0, size, dx, dy;
  bool shadow;
  int px(float v) const { return (int)(v * size / 56 + 0.5f); }
  lv_color_t ink(uint32_t c) const { return shadow ? lv_color_black() : hex(c); }
  lv_opa_t opa() const { return shadow ? LV_OPA_40 : LV_OPA_COVER; }
};

static void disc(const Pen &p, float x, float y, float r, uint32_t c = WHITE) {
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  d.radius = LV_RADIUS_CIRCLE, d.bg_color = p.ink(c), d.bg_opa = p.opa();
  lv_area_t a = {(lv_coord_t)(p.x0 + p.dx + p.px(x - r)), (lv_coord_t)(p.y0 + p.dy + p.px(y - r)),
                 (lv_coord_t)(p.x0 + p.dx + p.px(x + r)), (lv_coord_t)(p.y0 + p.dy + p.px(y + r))};
  lv_draw_rect(p.ctx, &d, &a);
}

static void box(const Pen &p, float x1, float y1, float x2, float y2, float r, float border, uint32_t c = WHITE) {
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  d.radius = p.px(r);
  if (border > 0) d.bg_opa = LV_OPA_TRANSP, d.border_width = p.px(border), d.border_color = p.ink(c), d.border_opa = p.opa();
  else d.bg_color = p.ink(c), d.bg_opa = p.opa();
  lv_area_t a = {(lv_coord_t)(p.x0 + p.dx + p.px(x1)), (lv_coord_t)(p.y0 + p.dy + p.px(y1)),
                 (lv_coord_t)(p.x0 + p.dx + p.px(x2)), (lv_coord_t)(p.y0 + p.dy + p.px(y2))};
  lv_draw_rect(p.ctx, &d, &a);
}

static void line(const Pen &p, float x1, float y1, float x2, float y2, float w, uint32_t c = WHITE) {
  lv_draw_line_dsc_t d;
  lv_draw_line_dsc_init(&d);
  d.width = p.px(w), d.color = p.ink(c), d.opa = p.opa(), d.round_start = d.round_end = 1;
  lv_point_t a = {(lv_coord_t)(p.x0 + p.dx + p.px(x1)), (lv_coord_t)(p.y0 + p.dy + p.px(y1))};
  lv_point_t b = {(lv_coord_t)(p.x0 + p.dx + p.px(x2)), (lv_coord_t)(p.y0 + p.dy + p.px(y2))};
  lv_draw_line(p.ctx, &d, &a, &b);
}

static void poly(const Pen &p, const float (*pts)[2], int n, uint32_t c = WHITE) {  // convex only
  lv_point_t q[8];
  for (int i = 0; i < n; i++)
    q[i] = {(lv_coord_t)(p.x0 + p.dx + p.px(pts[i][0])), (lv_coord_t)(p.y0 + p.dy + p.px(pts[i][1]))};
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  d.bg_color = p.ink(c), d.bg_opa = p.opa();
  lv_draw_polygon(p.ctx, &d, q, n);
}

static void drawShape(const Pen &p, const IconSpec &s) {
  // the parts that cut into the shape are skipped in the shadow pass
  uint32_t cut = s.cut;
  switch (s.icon) {
    case I_SCORE: {  // a scorecard and a pencil
      box(p, 7, 5, 37, 51, 5, 4);
      line(p, 14, 16, 30, 16, 3.5f);
      line(p, 14, 25, 30, 25, 3.5f);
      line(p, 14, 34, 23, 34, 3.5f);
      if (!p.shadow) line(p, 49, 13, 31, 39, 14, cut);
      line(p, 49, 13, 33, 36, 7);
      static const float tip[3][2] = {{36.5f, 38.5f}, {29.5f, 33.5f}, {28, 45}};
      poly(p, tip, 3);
      break;
    }
    case I_GPS: {  // a map pin
      disc(p, 28, 21, 16);
      static const float point[3][2] = {{14, 28}, {42, 28}, {28, 52}};
      poly(p, point, 3);
      if (!p.shadow) disc(p, 28, 21, 6.5f, cut);
      break;
    }
    case I_NEXT: {  // a ball on a tee, and on to the next one
      disc(p, 18, 17, 10);
      static const float cup[4][2] = {{7, 30}, {29, 30}, {21, 37}, {15, 37}};
      poly(p, cup, 4);
      box(p, 16, 35, 20, 52, 2, 0);
      line(p, 35, 17, 43, 27, 4.5f);
      line(p, 43, 27, 35, 37, 4.5f);
      line(p, 44, 17, 52, 27, 4.5f);
      line(p, 52, 27, 44, 37, 4.5f);
      break;
    }
    case I_FLAG: {  // a green with the hole and the flag in it
      disc(p, 20, 41, 15, 0x2FA84A);
      disc(p, 37, 43, 13, 0x2FA84A);
      if (!p.shadow) box(p, 24, 45, 34, 49, 2, 0, 0x0A1F0E);
      line(p, 29, 47, 29, 5, 3.5f);
      static const float flag[3][2] = {{30, 3}, {52, 11}, {30, 20}};
      poly(p, flag, 3, 0xFF3B3B);
      break;
    }
    case I_FOLLOW: {  // someone walking
      disc(p, 31, 8, 6.5f);
      line(p, 30, 19, 26, 34, 7);
      line(p, 26, 34, 17, 51, 6);
      line(p, 26, 34, 34, 42, 6);
      line(p, 34, 42, 34, 51, 6);
      line(p, 29, 22, 20, 30, 5);
      line(p, 29, 22, 38, 28, 5);
      break;
    }
  }
}

static void onIconDraw(lv_event_t *e) {
  lv_obj_t *o = lv_event_get_target(e);
  const IconSpec *s = (const IconSpec *)lv_event_get_user_data(e);
  lv_area_t a;
  lv_obj_get_coords(o, &a);
  int size = lv_area_get_width(&a);
  Pen p = {lv_event_get_draw_ctx(e), a.x1, a.y1, size, size / 28, size / 20, true};
  drawShape(p, *s);
  p.dx = p.dy = 0, p.shadow = false;
  drawShape(p, *s);
}

static void onExtDraw(lv_event_t *e) {
  lv_event_set_ext_draw_size(e, (lv_coord_t)(intptr_t)lv_event_get_user_data(e));
}

static lv_obj_t *icon(lv_obj_t *parent, const IconSpec *s, int size) {
  lv_obj_t *o = lv_obj_create(parent);
  lv_obj_remove_style_all(o);
  lv_obj_clear_flag(o, (lv_obj_flag_t)(LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE));
  lv_obj_set_size(o, size, size);
  lv_obj_add_event_cb(o, onIconDraw, LV_EVENT_DRAW_MAIN, (void *)s);
  lv_obj_add_event_cb(o, onExtDraw, LV_EVENT_REFR_EXT_DRAW_SIZE, (void *)(intptr_t)(size / 14 + 2));
  return o;
}

// ---- events ---------------------------------------------------------------------------------
static void onStop(lv_event_t *) { stopNow(); }

// LVGL still sends a click at the end of a swipe: only a tap counts
static bool swiped() { return lv_indev_get_gesture_dir(lv_indev_get_act()) != LV_DIR_NONE; }

static void onGo(lv_event_t *e) {
  if (swiped()) return;
  if (nSpot && cur == UI_NEXT && phase == ASK) {  // Back from the cart's question means no
    spotDone = nSpot;
    sendAnswer(nSpot, false);
  }
  stick.hold();  // BACK with the stick still pushed: stop driving
  uiShow((UiScreen)(intptr_t)lv_event_get_user_data(e));
}

static void stopButton(lv_obj_t *b) { lv_obj_add_event_cb(b, onStop, LV_EVENT_PRESSED, NULL); }

// BACK and STOP side by side at the bottom of every screen but Home, same size everywhere
static void backStopBar(lv_obj_t *s) {
  lv_obj_t *back = textButton(s, 8, 222, 104, 46, T_GREY, &lv_font_montserrat_24, "BACK");
  lv_obj_set_style_radius(back, 16, 0);
  lv_obj_add_event_cb(back, onGo, LV_EVENT_CLICKED, (void *)UI_HOME);
  lv_obj_t *stop = textButton(s, 118, 222, 114, 46, T_STOP, &lv_font_montserrat_24, "STOP");
  lv_obj_set_style_radius(stop, 16, 0);
  stopButton(stop);
}

// ---- home --------------------------------------------------------------------------------------
// Tiles fill the screen below the status line; the STOP sign sits where their
// inner corners meet, so each icon keeps to the tile's outer part.
static const int TILE_W = 111, TILE_H = 119, GAP = 6, TOP = 30;
static const int OCT = 84, OCT_CX = 120, OCT_CY = TOP + TILE_H + GAP / 2;

static lv_obj_t *tile(lv_obj_t *s, int col, int row, const Tone &t, UiScreen go, const IconSpec *ic, lv_obj_t **sub) {
  lv_obj_t *b = button(s, GAP + col * (TILE_W + GAP), TOP + row * (TILE_H + GAP), TILE_W, TILE_H, t, 24);
  lv_obj_add_event_cb(b, onGo, LV_EVENT_CLICKED, (void *)go);
  lv_obj_t *i = icon(b, ic, 60);
  lv_obj_align(i, row ? LV_ALIGN_BOTTOM_MID : LV_ALIGN_TOP_MID, 0, row ? -28 : 14);
  if (sub) {
    *sub = label(b, &lv_font_montserrat_16, WHITE, "");
    lv_obj_align(*sub, row ? LV_ALIGN_BOTTOM_MID : LV_ALIGN_TOP_MID, 0, row ? -6 : 80);
  }
  return i;
}

// the cart well short of the green (on the fairway, say): the green is where it goes next
static bool greenFirst() { return linked() && pi.hole > 0 && pi.cg > GREEN_FAR_M; }

// a regular octagon filling the w x w square at (x, y)
static void octagon(lv_point_t q[8], int x, int y, int w) {
  int c = (int)(w / 3.4142f + 0.5f);
  const int pts[8][2] = {{c, 0}, {w - c, 0}, {w, c}, {w, w - c}, {w - c, w}, {c, w}, {0, w - c}, {0, c}};
  for (int i = 0; i < 8; i++) q[i] = {(lv_coord_t)(x + pts[i][0]), (lv_coord_t)(y + pts[i][1])};
}

static void onOctDraw(lv_event_t *e) {
  lv_obj_t *o = lv_event_get_target(e);
  lv_draw_ctx_t *ctx = lv_event_get_draw_ctx(e);
  bool down = lv_obj_has_state(o, LV_STATE_PRESSED);
  lv_area_t a;
  lv_obj_get_coords(o, &a);
  int x = a.x1, y = a.y1, w = lv_area_get_width(&a) - 1;  // pressed: the style moves it down 3
  lv_point_t q[8];
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  // shadow, white rim, then the red face lit from above
  d.bg_color = lv_color_black(), d.bg_opa = down ? LV_OPA_50 : LV_OPA_60;
  octagon(q, x - 1, y + (down ? 1 : 5), w + 2);
  lv_draw_polygon(ctx, &d, q, 8);
  d.bg_color = hex(WHITE), d.bg_opa = LV_OPA_COVER;
  octagon(q, x, y, w);
  lv_draw_polygon(ctx, &d, q, 8);
  d.bg_color = hex(down ? T_STOP.bottom : T_STOP.top);
  d.bg_grad.dir = LV_GRAD_DIR_VER, d.bg_grad.stops_count = 2;
  d.bg_grad.stops[0].color = d.bg_color, d.bg_grad.stops[0].frac = 0;
  d.bg_grad.stops[1].color = hex(down ? T_STOP.top : T_STOP.bottom), d.bg_grad.stops[1].frac = 255;
  octagon(q, x + 4, y + 4, w - 8);
  lv_draw_polygon(ctx, &d, q, 8);
}

static void buildHome(lv_obj_t *s) {
  static const IconSpec score = {I_SCORE, T_SCORE.bottom}, follow = {I_FOLLOW, T_FOLLOW.bottom},
                        gps = {I_GPS, T_GPS.bottom};
  nextSpec = {I_NEXT, T_NEXT.bottom};  // turns into a flag: greenFirst()
  tile(s, 0, 0, T_SCORE, UI_SCORE, &score, &scoreSub);
  tile(s, 1, 0, T_FOLLOW, UI_FOLLOW, &follow, NULL);
  tile(s, 0, 1, T_GPS, UI_GPS, &gps, &gpsSub);
  nextIcon = tile(s, 1, 1, T_NEXT, UI_NEXT, &nextSpec, &nextSub);

  lv_obj_t *stop = lv_obj_create(s);  // drawn by onOctDraw; only the label is a child
  lv_obj_remove_style_all(stop);
  lv_obj_clear_flag(stop, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_add_flag(stop, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_pos(stop, OCT_CX - OCT / 2, OCT_CY - OCT / 2);
  lv_obj_set_size(stop, OCT, OCT);
  lv_obj_add_event_cb(stop, onOctDraw, LV_EVENT_DRAW_MAIN, NULL);
  lv_obj_add_event_cb(stop, onExtDraw, LV_EVENT_REFR_EXT_DRAW_SIZE, (void *)10);
  lv_obj_set_style_translate_y(stop, 3, LV_STATE_PRESSED);
  lv_obj_center(label(stop, &lv_font_montserrat_24, WHITE, "STOP"));
  stopButton(stop);
}

// ---- score --------------------------------------------------------------------------------------
static int holes() { return pi.holes; }
static int parOf(int i) { return i < pi.holes ? pi.par[i] : 0; }
static int scoreOf(int i) { return pend[i] ? pend[i] : i < pi.holes ? pi.sc[i] : 0; }

static void setScore(int i, int v) {
  pend[i] = v < 1 ? 1 : v > 30 ? 30 : v;
  pendAt[i] = nowMs(), sentAt[i] = 0;
}

// Send what was entered here until the Pi's card shows it (the cart screen saves it)
static void syncScores() {
  for (int i = 0; i < MAX_HOLES; i++) {
    if (!pend[i]) continue;
    uint32_t now = nowMs();
    if (i < pi.holes && pi.sc[i] == pend[i]) pend[i] = 0;
    else if (now - pendAt[i] > GIVE_UP_MS) pend[i] = 0, lostAt = now;
    else if (now - pendAt[i] >= QUIET_MS && (!sentAt[i] || now - sentAt[i] >= RESEND_MS) && sendScore(i + 1, pend[i]))
      sentAt[i] = now;
  }
}

// the round so far, e.g. "+3 thru 7 (31)"
static void drawSummary(int n) {
  int strokes = 0, over = 0, played = 0;
  bool allPar = true;
  for (int i = 0; i < n; i++) {
    int s = scoreOf(i);
    if (!s) continue;
    strokes += s, played++;
    if (parOf(i)) over += s - parOf(i);
    else allPar = false;
  }
  if (!played) lv_label_set_text(sSum, "No scores yet");
  else if (!allPar) lv_label_set_text_fmt(sSum, "%d thru %d", strokes, played);
  else if (over) lv_label_set_text_fmt(sSum, "%+d thru %d (%d)", over, played, strokes);
  else lv_label_set_text_fmt(sSum, "E thru %d (%d)", played, strokes);
}

static void drawScore() {
  int n = holes();
  lv_obj_t *arrows[] = {sUp, sDown, sPrev, sNext};
  if (!n) {
    lv_label_set_text(sHole, "");
    lv_label_set_text(sPar, "");
    lv_label_set_text(sNum, "--");
    lv_obj_set_style_text_color(sNum, hex(MUTED), 0);
    lv_label_set_text(sSum, linked() ? "The cart's screen isn't on" : "Not linked to the cart");
    lv_obj_set_style_text_color(sSum, hex(AMBER), 0);
    for (lv_obj_t *o : arrows) show(o, false);
    return;
  }
  if (sIdx >= n) sIdx = n - 1;
  int p = parOf(sIdx), v = scoreOf(sIdx);
  lv_label_set_text_fmt(sHole, "%d", sIdx + 1);
  if (p) lv_label_set_text_fmt(sPar, "Par %d", p);
  else lv_label_set_text(sPar, "");
  show(sPrev, sIdx > 0);
  show(sNext, sIdx < n - 1);
  show(sUp, true);
  show(sDown, true);
  if (v) {
    lv_label_set_text_fmt(sNum, "%d", v);
    int d = p ? v - p : 0;
    lv_obj_set_style_text_color(sNum, hex(d == 0 ? GOLD : d < 0 ? GREEN : d == 1 ? ORANGE : RED), 0);
  } else {  // nothing yet: par in grey, a tap enters it
    lv_label_set_text_fmt(sNum, "%d", p ? p : 4);
    lv_obj_set_style_text_color(sNum, hex(0x5E6B64), 0);
  }
  // the round so far, or how the save is going
  uint32_t c = WHITE;
  if (pend[sIdx] && !linked()) {
    lv_label_set_text(sSum, "Saved here: not linked");
    c = AMBER;
  } else if (lostAt && nowMs() - lostAt < RESULT_MS) {
    lv_label_set_text(sSum, "Not saved: the cart didn't take it");
    c = AMBER;
  } else {
    drawSummary(n);
  }
  lv_obj_set_style_text_color(sSum, hex(c), 0);
}

static void onScoreSwipe(lv_event_t *) {
  int n = holes();
  if (!n) return;
  int v = scoreOf(sIdx), p = parOf(sIdx) ? parOf(sIdx) : 4;
  switch (lv_indev_get_gesture_dir(lv_indev_get_act())) {
    case LV_DIR_LEFT: if (sIdx < n - 1) sIdx++; break;  // like turning a page: the next hole comes in from the right
    case LV_DIR_RIGHT: if (sIdx > 0) sIdx--; break;
    case LV_DIR_TOP: setScore(sIdx, (v ? v : p) + 1); break;
    case LV_DIR_BOTTOM: setScore(sIdx, (v ? v : p) - 1); break;
    default: return;
  }
  drawScore();
}

static void onScoreTap(lv_event_t *) {
  if (swiped() || !holes() || scoreOf(sIdx)) return;
  setScore(sIdx, parOf(sIdx) ? parOf(sIdx) : 4);
  drawScore();
}

// A triangle filling its object, pointing the way in the user data. Drawn
// for "up" in (across, along) units, then turned.
static void onArrowDraw(lv_event_t *e) {
  lv_obj_t *o = lv_event_get_target(e);
  lv_dir_t dir = (lv_dir_t)(intptr_t)lv_event_get_user_data(e);
  lv_area_t a;
  lv_obj_get_coords(o, &a);
  int w = lv_area_get_width(&a) - 1, h = lv_area_get_height(&a) - 1;
  static const float head[3][2] = {{0.5f, 0}, {1, 1}, {0, 1}};
  auto pt = [&](const float *u) -> lv_point_t {
    float x = u[0], y = u[1];
    switch (dir) {
      case LV_DIR_BOTTOM: y = 1 - y; break;
      case LV_DIR_LEFT: x = u[1], y = u[0]; break;
      case LV_DIR_RIGHT: x = 1 - u[1], y = u[0]; break;
      default: break;
    }
    return {(lv_coord_t)(a.x1 + x * w + 0.5f), (lv_coord_t)(a.y1 + y * h + 0.5f)};
  };
  lv_draw_rect_dsc_t d;
  lv_draw_rect_dsc_init(&d);
  d.bg_color = hex(WHITE), d.bg_opa = LV_OPA_COVER;
  lv_point_t q[3];
  for (int i = 0; i < 3; i++) q[i] = pt(head[i]);
  lv_draw_polygon(lv_event_get_draw_ctx(e), &d, q, 3);
}

// the arrows only show the swipes: the whole screen takes them
static lv_obj_t *arrow(lv_obj_t *s, lv_dir_t dir, int x, int y, int w, int h) {
  lv_obj_t *o = lv_obj_create(s);
  lv_obj_remove_style_all(o);
  lv_obj_clear_flag(o, (lv_obj_flag_t)(LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE));
  lv_obj_set_pos(o, x, y);
  lv_obj_set_size(o, w, h);
  lv_obj_add_event_cb(o, onArrowDraw, LV_EVENT_DRAW_MAIN, (void *)(intptr_t)dir);
  return o;
}

static void buildScore(lv_obj_t *s) {
  static const IconSpec flag = {I_FLAG, T_GREY.bottom};
  lv_obj_t *hdr = lv_obj_create(s);  // hole, par and the round so far
  raised(hdr, T_GREY, 14);
  lv_obj_clear_flag(hdr, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_style_pad_all(hdr, 0, 0);
  lv_obj_set_pos(hdr, 10, 8);
  lv_obj_set_size(hdr, 220, 52);
  lv_obj_align(icon(hdr, &flag, 36), LV_ALIGN_LEFT_MID, 4, 0);
  sHole = label(hdr, &lv_font_montserrat_28, WHITE, "");
  lv_obj_set_pos(sHole, 44, 0);
  sPar = label(hdr, &lv_font_montserrat_14, WHITE, "");
  lv_obj_set_pos(sPar, 44, 29);
  sSum = label(hdr, &lv_font_montserrat_14, WHITE, "");
  lv_label_set_long_mode(sSum, LV_LABEL_LONG_WRAP);  // one line, unless it's a warning
  lv_obj_set_width(sSum, 136);  // starts right of the hole number and par
  lv_obj_set_style_text_align(sSum, LV_TEXT_ALIGN_RIGHT, 0);
  lv_obj_align(sSum, LV_ALIGN_TOP_RIGHT, -8, 9);  // in line with the hole number

  sUp = arrow(s, LV_DIR_TOP, 92, 70, 56, 26);
  sDown = arrow(s, LV_DIR_BOTTOM, 92, 186, 56, 26);
  sPrev = arrow(s, LV_DIR_LEFT, 12, 112, 26, 56);
  sNext = arrow(s, LV_DIR_RIGHT, 202, 112, 26, 56);
  sNum = label(s, &font_score, GOLD, "");
  lv_obj_align(sNum, LV_ALIGN_TOP_MID, 0, 104);
  lv_obj_add_event_cb(s, onScoreSwipe, LV_EVENT_GESTURE, NULL);
  lv_obj_add_event_cb(s, onScoreTap, LV_EVENT_CLICKED, NULL);
  backStopBar(s);
}

// ---- gps ----------------------------------------------------------------------------------------------
static lv_obj_t *chip(lv_obj_t *s, int x, const char *name) {
  lv_obj_t *c = lv_obj_create(s);
  lv_obj_clear_flag(c, LV_OBJ_FLAG_SCROLLABLE);
  lv_obj_set_pos(c, x, 132);
  lv_obj_set_size(c, 102, 44);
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
  gHole = label(s, &lv_font_montserrat_24, WHITE, "");
  lv_obj_align(gHole, LV_ALIGN_TOP_MID, 0, 14);
  gCenter = label(s, &lv_font_montserrat_48, WHITE, "--");
  lv_obj_align(gCenter, LV_ALIGN_TOP_MID, 0, 50);
  lv_obj_align(label(s, &lv_font_montserrat_14, MUTED, "yards to the center"), LV_ALIGN_TOP_MID, 0, 102);
  gFront = chip(s, 14, "Front");
  gBack = chip(s, 124, "Back");
  gInfo = label(s, &lv_font_montserrat_14, MUTED, "");
  lv_obj_align(gInfo, LV_ALIGN_TOP_MID, 0, 192);
  backStopBar(s);
}

// ---- next tee ------------------------------------------------------------------------------------------
// user data: 0 Cancel, 1 GO, 2 "next tee instead"
static void onAnswer(lv_event_t *e) {
  intptr_t a = (intptr_t)lv_event_get_user_data(e);
  if (nSpot) {
    if (nowMs() - phaseAt < ASK_GUARD_MS) return;
    spotDone = nSpot;
    sendAnswer(nSpot, a == 1);
  }
  if (!a) return uiShow(UI_HOME);
  if (!nSpot) sendGoto(a == 1 && nGreen);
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
  nAskTop = label(nAsk, &lv_font_montserrat_16, MUTED, "");
  lv_obj_align(nAskTop, LV_ALIGN_TOP_MID, 0, 26);
  nAskHole = label(nAsk, &lv_font_montserrat_28, WHITE, "");
  lv_obj_align(nAskHole, LV_ALIGN_TOP_MID, 0, 50);
  nNo = textButton(nAsk, 12, 104, 104, 80, T_GREY, &lv_font_montserrat_20, "Cancel");
  nGo = textButton(nAsk, 124, 104, 104, 80, T_GPS, &lv_font_montserrat_28, "GO");
  nInstead = textButton(nAsk, 12, 168, 216, 44, T_NEXT, &lv_font_montserrat_20, "");
  lv_obj_add_event_cb(nNo, onAnswer, LV_EVENT_CLICKED, NULL);
  lv_obj_add_event_cb(nGo, onAnswer, LV_EVENT_CLICKED, (void *)1);
  lv_obj_add_event_cb(nInstead, onAnswer, LV_EVENT_CLICKED, (void *)2);

  nMsgBox = panel(s);  // the cart's answer, or why it can't be asked
  nMsg = label(nMsgBox, &lv_font_montserrat_20, WHITE, "");
  lv_label_set_long_mode(nMsg, LV_LABEL_LONG_WRAP);
  lv_obj_set_width(nMsg, 210);
  lv_obj_set_style_text_align(nMsg, LV_TEXT_ALIGN_CENTER, 0);
  lv_obj_align(nMsg, LV_ALIGN_TOP_MID, 0, 70);
  backStopBar(s);
}

static void nextSetup() {
  bool ok = linked() && (nSpot || pi.next > 0);
  phase = ok ? ASK : NO_LINK;
  phaseAt = nowMs();
  nGreen = !nSpot && greenFirst();
  lv_label_set_text(nAskTop, nSpot ? "Send cart to the marker" : "Send the cart to");
  // asking about the green: shorter Cancel / GO, and the tee as a second choice
  int y = nGreen ? 92 : 104, h = nGreen ? 66 : 80;
  lv_obj_set_pos(nNo, 12, y), lv_obj_set_height(nNo, h);
  lv_obj_set_pos(nGo, 124, y), lv_obj_set_height(nGo, h);
  show(nInstead, nGreen);
  lv_label_set_text_fmt(lv_obj_get_child(nInstead, 0), "Hole %d tee instead", pi.next);
  if (ok && nSpot) lv_label_set_text_fmt(nAskHole, "%d yards?", pi.askYd);
  else if (ok && nGreen) lv_label_set_text_fmt(nAskHole, "Hole %d green?", pi.hole);
  else if (ok) lv_label_set_text_fmt(nAskHole, "Hole %d tee?", pi.next);
  else lv_label_set_text(nMsg, linked() ? "The cart's screen isn't showing a hole." : "Not linked to the cart.");
  lv_obj_set_style_text_color(nMsg, hex(AMBER), 0);
  show(nAsk, ok);
  show(nMsgBox, !ok);
}

// ---- follow ----------------------------------------------------------------------------------------------
static void buildFollow(lv_obj_t *s) {
  static const IconSpec walker = {I_FOLLOW, BG_TOP};
  lv_obj_align(icon(s, &walker, 76), LV_ALIGN_TOP_MID, 0, 40);
  lv_obj_align(label(s, &lv_font_montserrat_24, WHITE, "Follow me"), LV_ALIGN_TOP_MID, 0, 134);
  lv_obj_align(label(s, &lv_font_montserrat_16, AMBER, "Coming soon"), LV_ALIGN_TOP_MID, 0, 168);
  backStopBar(s);
}

// ---- drive -------------------------------------------------------------------------------------------------
static const int PAD = 124, KNOB = 46, PAD_CY = 146;  // the ring, and the knob that moves in it

static lv_obj_t *disk(lv_obj_t *s, int d, uint32_t fill, uint32_t rim) {
  lv_obj_t *o = lv_obj_create(s);
  lv_obj_remove_style_all(o);
  lv_obj_clear_flag(o, (lv_obj_flag_t)(LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE));
  lv_obj_set_size(o, d, d);
  lv_obj_set_style_radius(o, LV_RADIUS_CIRCLE, 0);
  lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
  lv_obj_set_style_bg_color(o, hex(fill), 0);
  lv_obj_set_style_border_width(o, 2, 0);
  lv_obj_set_style_border_color(o, hex(rim), 0);
  return o;
}

static void buildDrive(lv_obj_t *s) {
  dHead = label(s, &lv_font_montserrat_24, WHITE, "");
  lv_obj_align(dHead, LV_ALIGN_TOP_MID, 0, 12);
  dSub = label(s, &lv_font_montserrat_16, MUTED, "");
  lv_obj_align(dSub, LV_ALIGN_TOP_MID, 0, 46);
  lv_obj_set_pos(disk(s, PAD, CHIP, 0x33473C), 120 - PAD / 2, PAD_CY - PAD / 2);
  dKnob = disk(s, KNOB, 0x5E6B64, WHITE);
  backStopBar(s);
}

// Only what changed is set, so a stick reading every 20 ms doesn't redraw everything
static void say(lv_obj_t *l, const char *txt, uint32_t c) {
  if (strcmp(lv_label_get_text(l), txt)) lv_label_set_text(l, txt);
  if (lv_obj_get_style_text_color(l, 0).full != hex(c).full) lv_obj_set_style_text_color(l, hex(c), 0);
}

static void drawDrive() {
  bool on = stick.moved && !stick.held, none = !strcmp(pi.trolley, "none"), going = !strcmp(pi.trolley, "manual");
  if (!linked()) say(dHead, "Not linked", RED), say(dSub, "The cart can't hear the stick", AMBER);
  else if (none) say(dHead, "No trolley", AMBER), say(dSub, "Nothing to drive on the cart", AMBER);
  else if (stick.held) say(dHead, "Stopped", RED), say(dSub, "Let go, then push again", AMBER);
  else if (!on) say(dHead, "Drive", WHITE), say(dSub, "Push the stick to move", MUTED);
  else {
    char t[32];
    int v = (int)lroundf(stick.v * 100), w = (int)lroundf(stick.w * 100);
    const char *turn = w < 0 ? "left" : w > 0 ? "right" : "";
    if (v) snprintf(t, sizeof t, "%s %d%% %s", v > 0 ? "Forward" : "Back", v > 0 ? v : -v, turn);
    else snprintf(t, sizeof t, "Turn %s", turn);
    say(dHead, going ? "Driving" : "Starting...", going ? GREEN : WHITE);
    say(dSub, t, WHITE);
  }
  // the stick's corners reach past a circle: keep the knob inside the ring
  float x = stick.w, y = -stick.v, r = sqrtf(x * x + y * y);
  if (r > 1) x /= r, y /= r;
  int k = (PAD - KNOB) / 2 - 3;
  int px = 120 - KNOB / 2 + (int)lroundf(x * k), py = PAD_CY - KNOB / 2 + (int)lroundf(y * k);
  if (px != lv_obj_get_style_x(dKnob, 0) || py != lv_obj_get_style_y(dKnob, 0)) lv_obj_set_pos(dKnob, px, py);
  lv_color_t c = hex(on && linked() && !none ? 0x1E9E5E : stick.held ? 0xB0101B : 0x5E6B64);
  if (lv_obj_get_style_bg_color(dKnob, 0).full != c.full) lv_obj_set_style_bg_color(dKnob, c, 0);
}

// ---- status and refresh ------------------------------------------------------------------------------------
static const char *battery(int p) {
  return p > 80 ? LV_SYMBOL_BATTERY_FULL : p > 60 ? LV_SYMBOL_BATTERY_3 : p > 35 ? LV_SYMBOL_BATTERY_2
       : p > 10 ? LV_SYMBOL_BATTERY_1 : LV_SYMBOL_BATTERY_EMPTY;
}

// what the cart is doing, when it's worth saying instead of "Linked"
static const char *cartNote(uint32_t *c) {
  const char *t = pi.trolley;
  if (stopPressed && nowMs() - stopPressed < 15000) {
    *c = RED;
    return !strcmp(t, "stopped") ? "Cart stopped" : !strcmp(t, "none") ? "No trolley" : "STOP sent";
  }
  *c = GREEN;
  return linked() && !strcmp(t, "driving") ? "Cart on its way" : NULL;
}

static void refreshStatus() {
  const char *word;
  uint32_t c;
  if (!paired()) word = "Not paired", c = AMBER;
  else if (!radioUp()) word = "No cart", c = RED;  // the cart's radio bridge isn't answering
  else if (linked()) word = "Linked", c = GREEN;
  else word = "Finding cart", c = AMBER;
  uint32_t nc;
  const char *note = cartNote(&nc);
  int b = batteryPct();
  if (note && radioUp())
    lv_label_set_text_fmt(status, "#%06lx " LV_SYMBOL_WIFI " %s#    %s %d%%", (unsigned long)nc, note, battery(b), b);
  else
    lv_label_set_text_fmt(status, "#%06lx " LV_SYMBOL_WIFI "# %s    %s %d%%", (unsigned long)c, word, battery(b), b);
}

static void yd(lv_obj_t *l, int v, bool ok) {
  if (ok && v >= 0) lv_label_set_text_fmt(l, "%d", v);
  else lv_label_set_text(l, "--");
}

// The golfer held a spot on the cart's map: ask here, whatever this screen shows
// (but not over an answer on its way). Only GO here can send the cart.
static void watchAsk() {
  if (stick.moved) return;  // driving by hand: the cart drops its request
  if (linked() && pi.askId > 0 && pi.askId != spotDone && pi.askId != nSpot
      && !(cur == UI_NEXT && phase == SENT)) {
    nSpot = pi.askId;
    uiShow(UI_NEXT);
  }
}

static void refresh() {
  refreshStatus();
  syncScores();
  bool l = linked(), fix = fixFresh();
  switch (cur) {
    case UI_HOME: {
      int over = 0, played = 0;
      for (int i = 0; i < holes(); i++)
        if (scoreOf(i) && parOf(i)) over += scoreOf(i) - parOf(i), played++;
      if (!played) lv_label_set_text(scoreSub, "");
      else if (over) lv_label_set_text_fmt(scoreSub, "%+d", over);
      else lv_label_set_text(scoreSub, "E");
      if (l && pi.yd[1] >= 0) lv_label_set_text_fmt(gpsSub, "%d yd", pi.yd[1]);
      else lv_label_set_text(gpsSub, "");
      bool g = greenFirst();
      if (g) lv_label_set_text_fmt(nextSub, "Green %d", pi.hole);
      else if (l && pi.next > 0) lv_label_set_text_fmt(nextSub, "Tee %d", pi.next);
      else lv_label_set_text(nextSub, "");
      if (nextSpec.icon != (g ? I_FLAG : I_NEXT)) {
        nextSpec.icon = g ? I_FLAG : I_NEXT;
        lv_obj_invalidate(nextIcon);
      }
      break;
    }
    case UI_SCORE:
      drawScore();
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
      if (phase == ASK && nSpot && pi.askId != nSpot) {  // taken back on the cart, or too late
        lv_label_set_text(nMsg, "The request has ended.");
        lv_obj_set_style_text_color(nMsg, hex(AMBER), 0);
        show(nAsk, false), show(nMsgBox, true);
        phase = DONE, phaseAt = nowMs();
        break;
      }
      if (phase == ASK && nSpot && !linked()) return uiShow(UI_HOME);
      if (phase == ASK && !nSpot && age > ASK_MS) return uiShow(UI_HOME);
      if (phase == SENT && (pi.resAt > phaseAt || age > REPLY_MS)) {
        bool got = pi.resAt > phaseAt;
        if (!got && nSpot) spotDone = 0;  // lost on the way: ask again if the cart still waits
        lv_label_set_text(nMsg, got ? pi.res : "No answer from the cart.");
        lv_obj_set_style_text_color(nMsg, hex(got && pi.resOk ? GREEN : AMBER), 0);
        phase = DONE, phaseAt = nowMs();
      } else if ((phase == DONE || phase == NO_LINK) && age > RESULT_MS) {
        return uiShow(UI_HOME);
      }
      break;
    }
    case UI_DRIVE:
      if (stick.moved) restAt = nowMs();
      else if (nowMs() - restAt > DRIVE_BACK_MS) return uiShow(driveFrom);
      drawDrive();
      break;
    default: break;
  }
}

// ---- entry points ---------------------------------------------------------------------------------------------
void uiBegin() {
  void (*build[6])(lv_obj_t *) = {buildHome, buildScore, buildGps, buildNext, buildFollow, buildDrive};
  for (int i = 0; i < 6; i++) build[i](scr[i] = screen());
  status = label(lv_layer_top(), &lv_font_montserrat_16, WHITE, "");
  lv_label_set_recolor(status, true);
  lv_obj_align(status, LV_ALIGN_TOP_MID, 0, 5);
  uiShow(UI_HOME);
}

void uiShow(UiScreen s) {
  if (s == UI_SCORE && pi.hole > 0) sIdx = pi.hole - 1;  // start on the cart screen's hole
  if (s != UI_NEXT) nSpot = 0;
  cur = s;
  show(status, s == UI_HOME);  // the other screens use the room
  if (s == UI_NEXT) nextSetup();
  refresh();
  lv_scr_load(scr[s]);
}

void uiTick() {
  watchAsk();
  refresh();
}

void uiStick(bool pushed) {
  if (pushed && cur != UI_DRIVE) {
    // a question on screen isn't worth coming back to: driving by hand answers it
    driveFrom = cur == UI_NEXT ? UI_HOME : cur;
    if (nSpot) spotDone = nSpot;
    restAt = nowMs();
    uiShow(UI_DRIVE);
  } else if (cur == UI_DRIVE) {
    drawDrive();
  }
}
