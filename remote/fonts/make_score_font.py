"""Make ../src/font_score.c, the big digits on the Score screen.

    python remote/fonts/make_score_font.py

LVGL's built-in fonts stop at 48 px. This draws '-' and 0-9 from the
Montserrat in LVGL's own download (.pio/libdeps; OFL licence) at SIZE px made bolder, with
Pillow (PC only) and writes them as an LVGL 8 font, 4 bits per pixel. The line
is cut to the digits' height, so the label is no taller than the number.
"""
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REMOTE = os.path.dirname(HERE)
TTF = os.path.join(REMOTE, ".pio", "libdeps", "remote", "lvgl", "scripts", "built_in_font", "Montserrat-Medium.ttf")
OUT = os.path.join(REMOTE, "src", "font_score.c")
SIZE = 92
BOLD = 3  # px of outline added round each stroke: there is no bold Montserrat here
CHARS = "-0123456789"


def glyph(font, ch):
    x0, y0, x1, y1 = font.getbbox(ch, anchor="ls", stroke_width=BOLD)  # relative to the baseline
    w, h = x1 - x0, y1 - y0
    im = Image.new("L", (w, h))
    ImageDraw.Draw(im).text((-x0, -y0), ch, font=font, fill=255, anchor="ls", stroke_width=BOLD, stroke_fill=255)
    px = [v >> 4 for v in im.get_flattened_data()]
    if len(px) % 2:
        px.append(0)
    data = bytes((px[i] << 4) | px[i + 1] for i in range(0, len(px), 2))  # rows packed with no padding
    return dict(adv=round((font.getlength(ch) + 2 * BOLD) * 16), w=w, h=h, x=x0 + BOLD, y=-y1, top=-y0, data=data)


def main():
    if not os.path.exists(TTF):
        raise SystemExit(f"no {TTF}: run `pio pkg install` in remote/ first")
    font = ImageFont.truetype(TTF, SIZE)
    gs = [glyph(font, c) for c in CHARS]
    bitmap, dsc, idx = [], [], 0
    for c, g in zip(CHARS, gs):
        dsc.append(f"    {{.bitmap_index = {idx}, .adv_w = {g['adv']}, .box_w = {g['w']}, .box_h = {g['h']}, "
                   f".ofs_x = {g['x']}, .ofs_y = {g['y']}}}, /* '{c}' */")
        bitmap.append(f"    /* '{c}' */\n" + "\n".join(
            "    " + ", ".join(f"0x{b:02x}" for b in g["data"][i:i + 16]) + ","
            for i in range(0, len(g["data"]), 16)))
        idx += len(g["data"])
    base = max(0, max(-g["y"] for g in gs))  # a pixel or so below the baseline
    line_h = max(g["top"] for g in gs) + base
    with open(OUT, "w", newline="\n") as f:
        f.write(f"""// Made by remote/fonts/make_score_font.py: Montserrat Medium {SIZE} px made bolder, '-' and 0-9. Don't edit.
#include <lvgl.h>

static const uint8_t glyph_bitmap[] = {{
{chr(10).join(bitmap)}
}};

static const lv_font_fmt_txt_glyph_dsc_t glyph_dsc[] = {{
    {{.bitmap_index = 0, .adv_w = 0, .box_w = 0, .box_h = 0, .ofs_x = 0, .ofs_y = 0}}, /* id 0: reserved */
{chr(10).join(dsc)}
}};

static const lv_font_fmt_txt_cmap_t cmaps[] = {{
    {{.range_start = '-', .range_length = 1, .glyph_id_start = 1, .unicode_list = NULL,
     .glyph_id_ofs_list = NULL, .list_length = 0, .type = LV_FONT_FMT_TXT_CMAP_FORMAT0_TINY}},
    {{.range_start = '0', .range_length = 10, .glyph_id_start = 2, .unicode_list = NULL,
     .glyph_id_ofs_list = NULL, .list_length = 0, .type = LV_FONT_FMT_TXT_CMAP_FORMAT0_TINY}},
}};

static lv_font_fmt_txt_glyph_cache_t cache;
static const lv_font_fmt_txt_dsc_t font_dsc = {{
    .glyph_bitmap = glyph_bitmap, .glyph_dsc = glyph_dsc, .cmaps = cmaps, .kern_dsc = NULL,
    .kern_scale = 0, .cmap_num = 2, .bpp = 4, .kern_classes = 0, .bitmap_format = 0, .cache = &cache,
}};

const lv_font_t font_score = {{
    .get_glyph_dsc = lv_font_get_glyph_dsc_fmt_txt, .get_glyph_bitmap = lv_font_get_bitmap_fmt_txt,
    .line_height = {line_h}, .base_line = {base}, .subpx = LV_FONT_SUBPX_NONE,
    .underline_position = 0, .underline_thickness = 0, .dsc = &font_dsc,
}};
""")
    print(f"wrote {OUT}: {len(CHARS)} glyphs, {idx} bytes, line {line_h} px")


if __name__ == "__main__":
    main()
