// Draws each of the remote's screens with the real ui.cpp and LVGL into memory
// and writes them as raw RGB565 files (sim/render.py turns them into a PNG).
// The functions main.cpp normally provides return a typical linked state.
#include <lvgl.h>
#include <stdio.h>
#include <string.h>

#include "remote.h"

PiInfo pi;
Stick stick;
uint32_t stopPressed = 0;
uint32_t nowMs() { return 100000; }
bool paired() { return true; }
bool radioUp() { return true; }
bool linked() { return true; }
bool fixFresh() { return true; }
int fixSats() { return 9; }
float fixAccM() { return 3.8f; }
bool gpsData() { return true; }
int batteryPct() { return 87; }
void stopNow() {}
void sendGoto(bool) {}
void sendAnswer(int, bool) {}
bool sendScore(int, int) { return true; }

static const int W = 240, H = 280;
static lv_color_t fb[W * H], buf[W * H];

static void flush(lv_disp_drv_t *d, const lv_area_t *a, lv_color_t *c) {
  for (int y = a->y1; y <= a->y2; y++)
    for (int x = a->x1; x <= a->x2; x++) fb[y * W + x] = *c++;
  lv_disp_flush_ready(d);
}

int main(int argc, char **argv) {
  const char *out = argc > 1 ? argv[1] : ".";
  pi.hole = 6, pi.next = 7, pi.cart = 23, pi.cg = 140;  // cart 140 m short of the green
  pi.yd[0] = 140, pi.yd[1] = 152, pi.yd[2] = 165;
  strcpy(pi.trolley, "idle");
  // an 18-hole card, played through hole 5; the Score screen opens on hole 6
  static const int8_t par[18] = {4, 5, 3, 4, 4, 4, 3, 5, 4, 4, 3, 4, 5, 4, 4, 3, 4, 5};
  static const int8_t sc[18] = {5, 5, 3, 6, 4, 5};
  pi.holes = 18;
  memcpy(pi.par, par, sizeof par);
  memcpy(pi.sc, sc, sizeof sc);

  lv_init();
  static lv_disp_draw_buf_t db;
  lv_disp_draw_buf_init(&db, buf, NULL, W * H);
  static lv_disp_drv_t dd;
  lv_disp_drv_init(&dd);
  dd.hor_res = W, dd.ver_res = H, dd.flush_cb = flush, dd.draw_buf = &db;
  lv_disp_drv_register(&dd);

  uiBegin();
  for (int s = 0; s < 8; s++) {
    if (s == 6) {  // the stick pushed forward and a little right
      pi.askId = -1, strcpy(pi.trolley, "manual");
      stick.moved = true, stick.v = 0.7f, stick.w = 0.25f;
      uiStick(true);
    } else if (s == 7) stick.held = true, strcpy(pi.trolley, "stopped"), uiStick(false);
    else if (s < 5) uiShow((UiScreen)s);
    else pi.askId = 1, pi.askYd = 140, uiTick();  // a spot held on the cart's map
    for (int i = 0; i < 4; i++) {
      lv_tick_inc(50);
      lv_timer_handler();
    }
    lv_obj_invalidate(lv_scr_act());
    lv_refr_now(NULL);
    char path[512];
    snprintf(path, sizeof path, "%s/screen%d.raw", out, s);
    FILE *f = fopen(path, "wb");
    if (!f) return 1;
    fwrite(fb, sizeof fb, 1, f);
    fclose(f);
  }
  return 0;
}
