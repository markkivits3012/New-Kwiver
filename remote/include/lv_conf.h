// LVGL 8.3 settings for the remote. Anything not set here keeps LVGL's
// default (lv_conf_internal.h). Also used by sim/render.py on the PC.
#ifndef LV_CONF_H
#define LV_CONF_H

#define LV_COLOR_DEPTH 16
#define LV_COLOR_16_SWAP 0       // Arduino_GFX's draw16bitRGBBitmap takes native RGB565
#define LV_MEM_SIZE (64U * 1024U)
#define LV_DPI_DEF 220           // 240x280 on 1.69"

#define LV_USE_LOG 0
#define LV_USE_PERF_MONITOR 0
#define LV_USE_MEM_MONITOR 0

// anti-aliased Montserrat (with LVGL's built-in symbols) in the sizes the screens use
#define LV_FONT_MONTSERRAT_14 1
#define LV_FONT_MONTSERRAT_16 1
#define LV_FONT_MONTSERRAT_20 1
#define LV_FONT_MONTSERRAT_24 1
#define LV_FONT_MONTSERRAT_28 1
#define LV_FONT_MONTSERRAT_36 1
#define LV_FONT_MONTSERRAT_48 1
#define LV_FONT_DEFAULT &lv_font_montserrat_16

#define LV_USE_THEME_DEFAULT 0   // every style is set in ui.cpp
#define LV_USE_THEME_BASIC 0

#endif
