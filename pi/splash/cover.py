#!/usr/bin/env python3
"""Cover the desktop with the Kwiver logo while Chromium loads (started by kiosk.sh).

    cover.py <image> [seconds]

Chromium's window opens on top of this one; it goes away by itself a while later,
so if the browser never starts the desktop is still reachable.
"""
import sys

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk

secs = int(sys.argv[2]) if len(sys.argv) > 2 else 90
css = Gtk.CssProvider()
css.load_from_data(b"window { background: #16264A; }")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
win = Gtk.Window(title="Kwiver")
win.set_decorated(False)
win.add(Gtk.Image.new_from_file(sys.argv[1]))
win.connect("destroy", Gtk.main_quit)
win.fullscreen()
win.show_all()
win.get_window().set_cursor(Gdk.Cursor.new_for_display(win.get_display(), Gdk.CursorType.BLANK_CURSOR))
GLib.timeout_add_seconds(secs, Gtk.main_quit)
Gtk.main()
