#!/usr/bin/env python3
"""Ember for Linux: a libadwaita (GTK4) companion for Claude Code.

A small floating bubble shows session state; click it for the panel (sessions, chat,
reply box, question and permission cards). Desktop notifications carry Allow/Deny and
answer buttons. The server and session store live in ember_core.py.
"""
import ctypes
import json
import os
import subprocess
import time

# GNOME on Wayland ignores "keep above" and window positions from ordinary apps. Through
# XWayland they work, so the bubble can stay on top. Must be set before GTK loads.
if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
    os.environ.setdefault("GDK_BACKEND", "x11")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Notify", "0.7")
try:
    gi.require_version("GdkX11", "4.0")
    from gi.repository import GdkX11
except (ValueError, ImportError):
    GdkX11 = None
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Notify  # noqa: E402

import ember_commands as commands  # noqa: E402
import ember_markdown as md  # noqa: E402
import ember_core as core  # noqa: E402

APP_ID = "dev.ember.Linux"
CONFIG = os.path.join(core.HOME_DIR, "linux-settings.json")
ICONS = {"edit": "document-edit-symbolic", "bash": "utilities-terminal-symbolic",
         "read": "text-x-generic-symbolic", "search": "edit-find-symbolic",
         "web": "web-browser-symbolic", "agent": "system-users-symbolic",
         "tool": "applications-system-symbolic"}
STATE_LABEL = {"idle": "Idle", "working": "Working…", "needs": "Needs you", "done": "Done"}
LIMIT_NAMES = {"five_hour": "5-hour limit", "seven_day": "Weekly limit", "seven_day_opus": "Weekly Opus limit"}
SPIN_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
SETTINGS_MENU = (("sounds", "Sounds"), ("notifications", "Notifications"), ("always_visible", "Bubble always visible"))
esc = GLib.markup_escape_text

CSS = """
@define-color accent_bg_color #d97757;
@define-color accent_color #e8896a;
@define-color accent_fg_color #ffffff;
.user-bubble { background-image: linear-gradient(135deg, #e6916c, #c9603c); color: #fff; border-radius: 18px 18px 4px 18px;
  padding: 9px 14px; box-shadow: 0 3px 12px alpha(#c9603c, 0.35); }
.user-cmd { font-family: monospace; background-image: none; background-color: alpha(#d97757, 0.14); color: #f0a487;
  border: 1px solid alpha(#d97757, 0.45); box-shadow: none; }
.claude-avatar { background-image: linear-gradient(135deg, #e6916c, #c9603c); color: #fff; border-radius: 99px;
  min-width: 24px; min-height: 24px; font-size: 12px; font-weight: 800; }
.code-block { background: alpha(black, 0.26); border-left: 3px solid #d97757; border-radius: 4px 10px 10px 4px; padding: 8px 12px;
  font-family: monospace; }
.diff-block { font-family: monospace; font-size: 90%; padding: 6px 12px; }
.diff-add { color: @success_color; font-weight: bold; }
.diff-del { color: @error_color; font-weight: bold; }
.dot-idle { color: alpha(currentColor, 0.35); }
.dot-needs { color: #f5b83d; }
.dot-done { color: @success_color; }
.ask-card { background-image: linear-gradient(160deg, alpha(#d97757, 0.18), alpha(#d97757, 0.06)); border: 1px solid alpha(#d97757, 0.5);
  border-radius: 16px; padding: 12px; }
.navigation-sidebar row { transition: background 200ms ease; }
button, entry { transition: background 150ms ease, box-shadow 150ms ease; }
progressbar progress { transition: min-width 400ms ease; }
window.ember-widget { background: transparent; }
.ember-shell { background: rgba(38,35,33,0.96); color: white; border: 4px solid #8a817a; border-radius: 30px;
  min-width: 52px; min-height: 52px;  /* + the 4 px ring = BUBBLE */
  transition: border-color 350ms ease, background 350ms ease, border-radius 320ms ease, border-width 320ms ease; }
.ember-shell spinner { color: #d97757; }
.ember-shell.idle .glyph { color: #d97757; }
.ember-shell.working { border-color: #d97757; }
.ember-shell.needs { border-color: #f5b83d; }
.ember-shell.needs.ping { animation: ember-halo-urgent 1.2s ease-out 1; }  /* a ping every few seconds, not a loop */
.ember-shell.done { border-color: #57ab5a; animation: ember-halo-done 1.2s ease-out 1; }
.ember-shell .glyph { font-size: 22px; font-weight: 800; }
.ember-shell.expanded, .ember-shell.expanded.working, .ember-shell.expanded.needs, .ember-shell.expanded.done {
  background: @window_bg_color; color: @window_fg_color; border: 1px solid alpha(currentColor, 0.18);
  border-radius: 20px; animation: none; box-shadow: 0 10px 34px rgba(0,0,0,0.5); }
.ember-badge { background: #d97757; color: white; border-radius: 99px; min-width: 18px; min-height: 18px; font-size: 11px; font-weight: bold; }
/* the header bars: a plain box that looks like one */
.ember-header { min-height: 46px; padding: 0 8px; }
/* the panel: a warm gradient, soft surfaces, hairlines; colours that must differ by scheme hang off .dark / .light */
.ember-shell.expanded.dark { background-image: linear-gradient(160deg, #35302c 0%, #25211f 48%, #1a1816 100%); background-color: #1f1c1a; color: #f1ece6; }
.ember-shell.expanded.light { background-image: linear-gradient(160deg, #fffdf9 0%, #f6f2ea 55%, #eee8dc 100%); background-color: #f6f2ea; color: #2b2620; }
.ember-shell.dark .ember-sidebar { background: alpha(black, 0.22); border-right: 1px solid alpha(white, 0.06); }
.ember-shell.light .ember-sidebar { background: alpha(black, 0.035); border-right: 1px solid alpha(black, 0.07); }
.ember-header { border-bottom: 1px solid alpha(currentColor, 0.07); background: alpha(currentColor, 0.025); }
.ember-sidebar row { border-radius: 14px; margin: 2px 6px; padding: 3px 4px; }
.ember-sidebar row:selected { background: alpha(#d97757, 0.18); }
.ember-shell.expanded .boxed-list { background: alpha(currentColor, 0.05); border: 1px solid alpha(currentColor, 0.08); border-radius: 14px; box-shadow: none; }
.ember-shell.expanded .boxed-list > row { background: transparent; }
.avatar { border-radius: 99px; font-weight: 800; font-size: 15px; color: #fff; }
.avatar-0 { background-image: linear-gradient(135deg, #e6916c, #c9603c); }
.avatar-1 { background-image: linear-gradient(135deg, #7aa2f7, #4c6fd1); }
.avatar-2 { background-image: linear-gradient(135deg, #6fcf97, #3d9b68); }
.avatar-3 { background-image: linear-gradient(135deg, #c792ea, #8a5bd1); }
.avatar-4 { background-image: linear-gradient(135deg, #f2c94c, #d49a1c); }
.avatar-5 { background-image: linear-gradient(135deg, #56c2c9, #2f8f98); }
.pill { border-radius: 99px; padding: 1px 9px; font-size: 11px; font-weight: 700; }
.pill-idle { background: alpha(currentColor, 0.10); color: alpha(currentColor, 0.6); }
.pill-working { background: alpha(#d97757, 0.22); color: #e8896a; }
.pill-needs { background: alpha(#f5b83d, 0.22); color: #f5b83d; }
.pill-done { background: alpha(#57ab5a, 0.22); color: #6fcf8a; }
progressbar trough { min-height: 6px; border-radius: 99px; background: alpha(currentColor, 0.10); border: none; }
progressbar progress { min-height: 6px; border-radius: 99px; background-image: linear-gradient(90deg, #d97757, #f0b36a); border: none; }
.ember-input { border-radius: 22px; background: alpha(currentColor, 0.06); border: 1px solid alpha(currentColor, 0.10);
  transition: border-color 150ms ease, box-shadow 150ms ease; }
.ember-input:focus-within { border-color: #d97757; box-shadow: 0 0 0 3px alpha(#d97757, 0.25); }
textview.composer, textview.composer text { background: transparent; color: inherit; }
.copy-btn { opacity: 0; transition: opacity 150ms ease; min-width: 26px; min-height: 26px; padding: 0; }
.msg-row:hover .copy-btn, .code-wrap:hover .copy-btn { opacity: 1; }
.code-wrap .copy-btn { background: alpha(black, 0.4); color: #fff; }
.md-table { border: 1px solid alpha(currentColor, 0.14); border-radius: 10px; }
.md-cell { padding: 6px 12px; border-bottom: 1px solid alpha(currentColor, 0.08); border-right: 1px solid alpha(currentColor, 0.08); }
.md-th { font-weight: 700; background: alpha(#d97757, 0.14); }
label link, label link:visited { color: #e8896a; }
label link:hover { color: #f4a98b; }
.working-row { background: alpha(#d97757, 0.10); border: 1px solid alpha(#d97757, 0.28); border-radius: 14px; padding: 8px 14px; }
.working-row .spin { color: #e8896a; font-size: 18px; font-weight: 800; }
button.ember-send { background-image: linear-gradient(135deg, #e6916c, #c9603c); color: #fff; box-shadow: 0 3px 10px alpha(#c9603c, 0.4); }
.palette row { border-radius: 10px; padding: 4px 6px; }
.palette row:selected { background: alpha(#d97757, 0.22); }
.palette .cmd-name { font-family: monospace; font-weight: 700; color: #e8896a; }
@keyframes ember-halo { 0% { box-shadow: 0 0 0 0 rgba(217,119,87,0.55); } 70% { box-shadow: 0 0 0 12px rgba(217,119,87,0); } 100% { box-shadow: 0 0 0 0 rgba(217,119,87,0); } }
@keyframes ember-halo-urgent { 0% { box-shadow: 0 0 0 0 rgba(245,184,61,0.7); } 70% { box-shadow: 0 0 0 13px rgba(245,184,61,0); } 100% { box-shadow: 0 0 0 0 rgba(245,184,61,0); } }
@keyframes ember-halo-done { 0% { box-shadow: 0 0 0 0 rgba(87,171,90,0.7); } 100% { box-shadow: 0 0 0 14px rgba(87,171,90,0); } }
"""


def load_settings():
    defaults = {"sounds": True, "notifications": True, "always_visible": True}
    try:
        with open(CONFIG) as f:
            return {**defaults, **json.load(f)}
    except (OSError, ValueError):
        return defaults


def save_settings(settings):
    core._write_private("linux-settings.json", json.dumps(settings))


def clear(box):
    while child := box.get_first_child():
        box.remove(child)


def reveal_terminal(session):
    """Best effort: raise the X11 terminal window hosting the claude process (needs wmctrl).
    Wayland doesn't let one app focus another's window, so the caller falls back to a note."""
    if not (os.environ.get("DISPLAY") and os.environ.get("XDG_SESSION_TYPE") != "wayland"):
        return False
    try:
        windows = {}
        for line in subprocess.run(["wmctrl", "-lp"], capture_output=True, text=True).stdout.splitlines():
            parts = line.split(None, 3)
            windows[int(parts[2])] = parts[0]
        pid = session.pid
        for _ in range(12):
            if pid in windows:
                subprocess.run(["wmctrl", "-ia", windows[pid]])
                return True
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
            if pid <= 1:
                break
    except (OSError, ValueError, IndexError):
        pass
    return False


def _xlib():
    """libX11 with the few calls we need typed for 64-bit."""
    xlib = ctypes.CDLL("libX11.so.6")
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XInternAtom.restype = ctypes.c_ulong
    xlib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    xlib.XDefaultRootWindow.restype = ctypes.c_ulong
    xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xlib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
    xlib.XMoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
    xlib.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                           ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_ulong)]
    xlib.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                                   ctypes.POINTER(ctypes.c_ulong)] + [ctypes.POINTER(ctypes.c_int)] * 4 + [
                                   ctypes.POINTER(ctypes.c_uint)]
    xlib.XFlush.argtypes = [ctypes.c_void_p]
    xlib.XCloseDisplay.argtypes = [ctypes.c_void_p]
    return xlib


_x_connection = None


def _x11(window):
    """(xlib, display, xid) for an X11 window, over one connection kept open for dragging; else None."""
    global _x_connection
    surface = window.get_surface()
    if GdkX11 is None or not isinstance(surface, GdkX11.X11Surface):
        return None
    if _x_connection is None:
        xlib = _xlib()
        _x_connection = (xlib, xlib.XOpenDisplay(None))
    xlib, display = _x_connection
    return (xlib, display, surface.get_xid()) if display else None


def x11_position(window):
    """The window's top-left corner on screen, or None when it isn't an X11 window."""
    conn = _x11(window)
    if not conn:
        return None
    xlib, display, xid = conn
    x, y, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
    xlib.XTranslateCoordinates(display, xid, xlib.XDefaultRootWindow(display), 0, 0,
                               ctypes.byref(x), ctypes.byref(y), ctypes.byref(child))
    return x.value, y.value


def x11_pointer(window):
    """The pointer's position on screen, or None."""
    conn = _x11(window)
    if not conn:
        return None
    xlib, display, _ = conn
    root, child, rx, ry, wx, wy, mask = (ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_int(), ctypes.c_int(),
                                         ctypes.c_int(), ctypes.c_int(), ctypes.c_uint())
    xlib.XQueryPointer(display, xlib.XDefaultRootWindow(display), ctypes.byref(root), ctypes.byref(child),
                       ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
    return rx.value, ry.value


def x11_move(window, x, y):
    conn = _x11(window)
    if conn:
        xlib, display, xid = conn
        xlib.XMoveWindow(display, xid, x, y)
        xlib.XFlush(display)


def x11_set_input_rect(window, x, y, w, h):
    """Makes only this rectangle of the window take mouse input; clicks elsewhere fall through to the windows
    below. This is what lets one large transparent window act as a small bubble."""
    conn = _x11(window)
    if not conn:
        return
    xlib, display, xid = conn

    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short), ("width", ctypes.c_ushort),
                    ("height", ctypes.c_ushort)]
    xext = ctypes.CDLL("libXext.so.6")
    xext.XShapeCombineRectangles.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, ctypes.POINTER(Rect), ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int]
    rect = Rect(int(x), int(y), max(1, int(w)), max(1, int(h)))
    xext.XShapeCombineRectangles(display, xid, 2, 0, 0, ctypes.byref(rect), 1, 0, 0)  # ShapeInput, ShapeSet
    xlib.XFlush(display)


def pin_x11_window(window, x, y):
    """Keeps a mapped X11 window above others on every workspace, out of the taskbar, at x,y.
    GTK4 dropped set_keep_above, so this sends the EWMH hints straight to the window manager."""
    surface = window.get_surface()
    if GdkX11 is None or not isinstance(surface, GdkX11.X11Surface):
        return
    xlib = _xlib()

    class ClientMessage(ctypes.Structure):
        _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                    ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                    ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]

    class XEvent(ctypes.Union):
        _fields_ = [("client", ClientMessage), ("pad", ctypes.c_long * 24)]

    display = xlib.XOpenDisplay(None)
    if not display:
        return
    try:
        def atom(name):
            return xlib.XInternAtom(display, name, 0)
        xid = surface.get_xid()
        for first, second in ((b"_NET_WM_STATE_ABOVE", b"_NET_WM_STATE_STICKY"),
                              (b"_NET_WM_STATE_SKIP_TASKBAR", b"_NET_WM_STATE_SKIP_PAGER")):
            ev = XEvent()
            ev.client.type, ev.client.window, ev.client.format = 33, xid, 32  # ClientMessage
            ev.client.message_type = atom(b"_NET_WM_STATE")
            ev.client.data[:] = [1, atom(first), atom(second), 1, 0]  # _NET_WM_STATE_ADD, from an app
            xlib.XSendEvent(display, xlib.XDefaultRootWindow(display), 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
        xlib.XMoveWindow(display, xid, x, y)
        xlib.XFlush(display)
    finally:
        xlib.XCloseDisplay(display)


def fmt_duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds:02d}s"
    return f"{minutes // 60}h {minutes % 60:02d}m"


def copy_button(text):
    """A small copy button; it shows on hover (see .copy-btn in the CSS) and ticks for a moment once used."""
    button = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy", halign=Gtk.Align.END,
                        valign=Gtk.Align.START, margin_top=4, margin_end=4)
    for css in ("flat", "circular", "copy-btn"):
        button.add_css_class(css)

    def clicked(_b):
        Gdk.Display.get_default().get_clipboard().set_content(Gdk.ContentProvider.new_for_value(GObject.Value(str, text)))
        button.set_icon_name("object-select-symbolic")
        GLib.timeout_add(1200, lambda: (button.set_icon_name("edit-copy-symbolic"), False)[1])
    button.connect("clicked", clicked)
    return button


def _label(markup, **kw):
    label = Gtk.Label(xalign=0, wrap=True, wrap_mode=2, selectable=True, use_markup=True, **kw)
    label.set_markup(markup)
    return label


def block_widget(block):
    kind = block[0]
    if kind == "heading":
        size = {1: "x-large", 2: "large"}.get(block[1], "medium")
        return _label(f'<span size="{size}" weight="bold">{md.inline(block[2])}</span>')
    if kind == "list":
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        for depth, marker, text in block[1]:
            row = Gtk.Box(spacing=8, margin_start=depth * 20)
            mark = Gtk.Label(label=marker, xalign=1, valign=Gtk.Align.START, width_request=20)
            mark.add_css_class("dim-label")
            item = _label(md.inline(text), hexpand=True)
            row.append(mark)
            row.append(item)
            box.append(row)
        return box
    if kind == "code":
        code = Gtk.Label(label=block[2], xalign=0, selectable=True, wrap=True, wrap_mode=1)
        code.add_css_class("code-block")
        wrap = Gtk.Overlay(child=code)
        wrap.add_css_class("code-wrap")
        wrap.add_overlay(copy_button(block[2]))
        return wrap
    if kind == "table":
        grid = Gtk.Grid()
        grid.add_css_class("md-table")
        header, rows = block[1], block[2]
        for r, row in enumerate([header] + rows):
            for c in range(len(header)):
                cell = _label(md.inline(row[c]) if c < len(row) else "", hexpand=True)
                cell.add_css_class("md-cell")
                if r == 0:
                    cell.add_css_class("md-th")
                grid.attach(cell, c, r, 1, 1)
        return grid
    return _label(md.inline(block[1]))


def message_widget(text):
    """An assistant message: paragraphs, headings, lists, tables and code, with copy buttons on hover."""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
    for block in md.parse_blocks(text):
        box.append(block_widget(block))
    overlay = Gtk.Overlay(child=box, hexpand=True)
    overlay.add_css_class("msg-row")
    overlay.add_overlay(copy_button(text))
    return overlay


class Composer(Gtk.Overlay):
    """The reply box: grows to a few lines (Shift+Enter for a new line). It offers the small subset of the
    Gtk.Entry API the panel uses."""

    def __init__(self):
        super().__init__(hexpand=True)
        self.add_css_class("ember-input")
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, top_margin=9, bottom_margin=9,
                                 left_margin=14, right_margin=14)
        self.view.add_css_class("composer")
        self.buffer = self.view.get_buffer()
        self.set_child(Gtk.ScrolledWindow(child=self.view, propagate_natural_height=True, min_content_height=40,
                                          max_content_height=140, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.on_changed = lambda: None
        self.buffer.connect("changed", lambda *_: self.on_changed())

    def get_text(self):
        return self.buffer.get_text(self.buffer.get_start_iter(), self.buffer.get_end_iter(), False)

    def set_text(self, text):
        self.buffer.set_text(text)

    def set_position(self, _position):  # the panel only ever means "the end"
        self.buffer.place_cursor(self.buffer.get_end_iter())

    def grab_focus_without_selecting(self):
        self.view.grab_focus()

    def grab_focus(self):
        return self.view.grab_focus()

    def on_first_line(self):
        return self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line() == 0

    def on_last_line(self):
        return self.buffer.get_iter_at_mark(self.buffer.get_insert()).get_line() == self.buffer.get_line_count() - 1


MARGIN = 18  # transparent room around the shell for the halo and the shadow
BUBBLE = 60  # collapsed shell: a circle this wide, ring included
SMALL = BUBBLE + 2 * MARGIN  # the bubble with its margin
PANEL_W, PANEL_H = 740, 620  # the expanded shell
PANEL_ITEMS = 60  # chat items drawn in the panel
WIN_W, WIN_H = PANEL_W + 2 * MARGIN, PANEL_H + 2 * MARGIN  # the window: always this big, mostly transparent


class Widget(Gtk.Window):
    """Ember's one window. Collapsed it is the floating bubble; click it and the same shell grows from the
    bubble's corner into the chat panel (and shrinks back). Drag moves it (the bubble anywhere, the open panel by its header).

    The window itself never resizes (resizing from outside makes GTK wait on the window manager every frame,
    which stalls the animation). It is always panel-sized and transparent, its input region is cut down to the
    shell, and only the shell inside it grows."""

    def __init__(self, app):
        super().__init__(title="Ember", decorated=False, resizable=False, default_width=WIN_W, default_height=WIN_H)
        self.app = app
        self.expanded = False
        self.anim = None
        self.moved = False
        self.drag_ok = False
        self.grab = (0, 0)
        self.grow_left = self.grow_up = False  # which corner of the window the bubble sits in
        self.progress = 0.0  # 0 = bubble, 1 = panel
        self.warming = False  # the hidden start-up cycle is running
        self.shown = None  # (state, session count) last drawn, so refreshes that change nothing cost nothing
        self.spin_timer = 0
        self.spin_i = 0
        self.add_css_class("ember-widget")

        self.shell = Gtk.Overlay(margin_start=MARGIN, margin_end=MARGIN, margin_top=MARGIN, margin_bottom=MARGIN,
                                 width_request=BUBBLE, height_request=BUBBLE)
        self.shell.add_css_class("ember-shell")
        style = Adw.StyleManager.get_default()  # follow the system's dark / light setting
        self.apply_scheme = lambda *_: (self.shell.add_css_class("dark" if style.get_dark() else "light"),
                                        self.shell.remove_css_class("light" if style.get_dark() else "dark"))
        self.apply_scheme()
        style.connect("notify::dark", self.apply_scheme)
        self.shell.set_overflow(Gtk.Overflow.HIDDEN)  # clips the content to the shell's rounded corners
        self.shell.set_child(Gtk.Box())  # the main child has no size of its own

        self.glyph = Gtk.Label()
        self.glyph.add_css_class("glyph")
        self.stack = Gtk.Stack(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, hexpand=True, vexpand=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=250)
        self.spin_label = Gtk.Label(label=SPIN_FRAMES[0])  # ~9 fps while working: a 60 fps spinner cost ~50% CPU
        self.spin_label.add_css_class("glyph")
        self.spin_label.add_css_class("spin")
        self.stack.add_named(self.spin_label, "working")
        self.stack.add_named(self.glyph, "glyph")
        self.bubble_view = Gtk.Box(width_request=BUBBLE - 8, height_request=BUBBLE - 8)  # inside the 4 px ring
        self.bubble_view.append(self.stack)
        self.panel = PanelView(app)
        self.panel.set_visible(False)
        self.panel.set_opacity(0)
        for view in (self.bubble_view, self.panel):  # sized by themselves, clipped by the shell
            self.shell.add_overlay(view)
            self.shell.set_measure_overlay(view, False)
            self.shell.set_clip_overlay(view, True)

        self.badge = Gtk.Label()
        self.badge.add_css_class("ember-badge")
        outer = Gtk.Overlay(child=Gtk.Box(width_request=WIN_W, height_request=WIN_H))
        outer.add_overlay(self.shell)
        outer.add_overlay(self.badge)
        self.set_child(outer)
        self.align_views()

        click = Gtk.GestureClick(button=0)
        click.connect("pressed", lambda *_: setattr(self, "moved", False))
        click.connect("released", self.on_click)
        self.shell.add_controller(click)
        # Dragging: the collapsed bubble anywhere; the open panel by either header bar. The header bar has its
        # own "move the window" handler, so ours listens first (capture) and claims the drag once it starts.
        for target, always in ((self.shell, False), (self.panel.head, True), (self.panel.side_head, True)):
            drag = Gtk.GestureDrag(button=1)
            drag.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            drag.connect("drag-begin", self.drag_begin, always)
            drag.connect("drag-update", self.drag_update)
            drag.connect("drag-end", self.drag_end)
            target.add_controller(drag)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, keyval, *_: (self.set_expanded(False), True)[1]
                     if keyval == Gdk.KEY_Escape and self.expanded else False)
        self.add_controller(keys)
        self.connect("notify::is-active", lambda *_: app.store.mark_seen() if self.is_active() else None)

        self.menu = Gtk.PopoverMenu.new_from_model(app.menu_model)
        self.menu.set_parent(self.shell)
        self.menu.set_has_arrow(False)
        self.connect("map", lambda *_: GLib.timeout_add(150, self.pin))
        GLib.timeout_add_seconds(4, self.ping)
        self.update()

    def ping(self):
        """One halo pulse every 4 s while something needs you (an endless 60 fps halo burned CPU)."""
        if not self.expanded and self.app.store.aggregate() == "needs":
            self.shell.add_css_class("ping")
            GLib.timeout_add(1400, lambda: (self.shell.remove_css_class("ping"), False)[1])
        return True

    def spin(self):
        self.spin_i = (self.spin_i + 1) % len(SPIN_FRAMES)
        self.spin_label.set_text(SPIN_FRAMES[self.spin_i])
        keep = self.app.store.aggregate() == "working"
        if not keep:
            self.spin_timer = 0
        return keep

    # -- geometry: the bubble sits in one corner of the window, the panel grows away from it --
    def align_views(self):
        """Hugs the bubble's corner with the shell, its contents and the badge."""
        h = Gtk.Align.END if self.grow_left else Gtk.Align.START
        v = Gtk.Align.END if self.grow_up else Gtk.Align.START
        for view in (self.shell, self.bubble_view, self.panel):
            view.set_halign(h)
            view.set_valign(v)
        self.badge.set_halign(Gtk.Align.START)
        self.badge.set_valign(Gtk.Align.START)
        self.badge.set_margin_start((WIN_W - MARGIN - 12) if self.grow_left else (MARGIN + BUBBLE - 12))
        self.badge.set_margin_top((WIN_H - SMALL + MARGIN - 6) if self.grow_up else (MARGIN - 6))

    def screen(self):
        return Gdk.Display.get_default().get_monitors().get_item(0).get_geometry()

    def bubble_origin(self):
        """Where the collapsed bubble's outer square is on screen, from the window's position."""
        pos = x11_position(self)
        if pos is None:
            return None
        return (pos[0] + WIN_W - SMALL if self.grow_left else pos[0], pos[1] + WIN_H - SMALL if self.grow_up else pos[1])

    def place_bubble(self, bx, by):
        """Puts the bubble's outer square at bx,by, choosing which way the panel will open: towards the side
        with room for it. The window moves so the bubble stays where it is."""
        area = self.screen()
        room_right, room_down = area.x + area.width - bx, area.y + area.height - by
        room_left, room_up = bx + SMALL - area.x, by + SMALL - area.y
        self.grow_left = room_right < WIN_W <= room_left or (
            (room_right >= WIN_W) == (room_left >= WIN_W) and bx + SMALL / 2 > area.x + area.width / 2)
        self.grow_up = room_down < WIN_H <= room_up or (
            (room_down >= WIN_H) == (room_up >= WIN_H) and by + SMALL / 2 > area.y + area.height / 2)
        self.align_views()
        x11_move(self, bx + SMALL - WIN_W if self.grow_left else bx, by + SMALL - WIN_H if self.grow_up else by)
        self.apply_input_region()

    def apply_input_region(self, inflate=None):
        """Only the shell (plus a little halo room around the bubble) takes mouse input."""
        v = self.progress
        sw, sh = BUBBLE + (PANEL_W - BUBBLE) * v, BUBBLE + (PANEL_H - BUBBLE) * v
        m = MARGIN * (1 - v) if inflate is None else inflate
        x = WIN_W - MARGIN - sw if self.grow_left else MARGIN
        y = WIN_H - MARGIN - sh if self.grow_up else MARGIN
        x11_set_input_rect(self, x - m, y - m, sw + 2 * m, sh + 2 * m)

    def pin(self):
        area = self.screen()
        bx, by = self.app.settings.get("bubble_pos") or (area.x + area.width - SMALL - 30, area.y + 30)  # top-right
        bx, by = min(max(bx, area.x), area.x + area.width - SMALL), min(max(by, area.y), area.y + area.height - SMALL)
        pin_x11_window(self, bx, by)  # above everything, on every workspace
        self.place_bubble(bx, by)
        GLib.timeout_add(700, self.warm_up)
        return False

    def warm_up(self):
        """GTK compiles its GPU shaders and lays the panel out the first time it is drawn, which froze the first
        expansion for ~0.7 s. Do that now, invisibly (1% opacity), so the first real click is as smooth as the rest."""
        self.warming = True
        self.set_opacity(0.01)
        self.set_expanded(True, quiet=True)
        GLib.timeout_add(1100, self.warm_down)
        return False

    def warm_down(self):
        self.set_expanded(False, quiet=True)

        def finish():
            self.set_opacity(1)
            self.warming = False
            return False
        GLib.timeout_add(700, finish)
        return False

    # -- expand / collapse --
    def set_expanded(self, expand, quiet=False):
        """Grows the shell from the bubble into the panel, or back, in one smooth motion. `quiet` is the hidden
        warm-up: no focus, no 'seen' marks."""
        if expand == self.expanded:
            return
        self.expanded = expand
        store = self.app.store
        if not quiet:
            store.chat_visible = expand
        if self.anim:
            self.anim.pause()  # reversing mid-way starts from wherever it got to
        if expand:
            origin = self.bubble_origin()
            if origin:
                self.place_bubble(*origin)  # re-pick the direction for where the bubble is now
            self.shell.add_css_class("expanded")
            self.badge.set_visible(False)
            self.panel.set_visible(True)
            self.panel.refresh()  # rebuilds only if something changed since the last time
            if not quiet:
                store.mark_seen()
        else:
            self.shell.remove_css_class("expanded")

        def step(v):  # 0 = bubble, 1 = panel
            self.progress = v
            self.shell.set_size_request(round(BUBBLE + (PANEL_W - BUBBLE) * v), round(BUBBLE + (PANEL_H - BUBBLE) * v))
            self.panel.set_opacity(max(0.0, (v - 0.3) / 0.7))
            self.bubble_view.set_opacity(max(0.0, 1 - v / 0.3))
            self.apply_input_region()

        def done(*_):
            if expand:
                if not quiet:
                    self.present()
                    self.panel.entry.grab_focus()
            else:
                self.panel.set_visible(False)
                self.update()
                if not quiet:
                    self.remember_position()
        anim = Adw.TimedAnimation.new(self.shell, self.progress, 1.0 if expand else 0.0, 380 if expand else 280,
                                      Adw.CallbackAnimationTarget.new(step))
        anim.set_easing(Adw.Easing.EASE_OUT_CUBIC if expand else Adw.Easing.EASE_IN_OUT_CUBIC)
        anim.connect("done", done)
        self.anim = anim
        if expand:
            # The first frames after the panel appears are slow (it is laid out for the first time). Let them
            # pass before the motion starts, so the motion itself runs at full frame rate.
            frames = [0]

            def after_layout(*_):
                frames[0] += 1
                if frames[0] < 3:
                    return GLib.SOURCE_CONTINUE
                if self.anim is anim:
                    anim.play()
                return GLib.SOURCE_REMOVE
            self.shell.add_tick_callback(after_layout)
        else:
            anim.play()

    # -- dragging --
    def drag_begin(self, gesture, x, y, always):
        self.drag_ok = always or not self.expanded  # the open panel only moves by its header
        self.moved = False
        if always:
            # On the empty part of a header, take the press at once: the header bar's own "move the window" handler
            # would otherwise race us and start a window-manager move. Presses on its buttons stay with the buttons.
            hit = gesture.get_widget().pick(x, y, Gtk.PickFlags.DEFAULT)
            while hit is not None and hit is not gesture.get_widget():
                if isinstance(hit, Gtk.Button | Gtk.MenuButton | Gtk.ToggleButton):
                    break
                hit = hit.get_parent()
            else:
                gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        pointer, pos = x11_pointer(self), x11_position(self)
        self.grab = (pointer[0] - pos[0], pointer[1] - pos[1]) if pointer and pos else (0, 0)

    def drag_update(self, gesture, dx, dy):
        if not self.drag_ok or (not self.moved and dx * dx + dy * dy < 64):  # a click until it moves ~8 px
            return
        if not self.moved:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)  # not a click on a header button, not a header move
        self.moved = True
        pointer = x11_pointer(self)  # screen coordinates: the window moves under the pointer
        if pointer:  # moved by us rather than the window manager, which wants a real pointer device
            x11_move(self, pointer[0] - self.grab[0], pointer[1] - self.grab[1])

    def drag_end(self, *_):
        if self.drag_ok and self.moved:
            self.remember_position()
            if not self.expanded:  # dropped somewhere new: pick the side the panel will open towards
                self.place_bubble(*self.bubble_origin())

    def remember_position(self):
        """Saves where the bubble sits (the open panel's fixed corner is the bubble's)."""
        origin = self.bubble_origin()
        if origin:
            self.app.settings["bubble_pos"] = list(origin)
            save_settings(self.app.settings)

    def update(self):
        state = self.app.store.aggregate()
        count = len(self.app.store.sessions)
        if (state, count, self.expanded) != self.shown:  # restyling and redrawing a big window is not free
            self.shown = (state, count, self.expanded)
            for s in STATE_LABEL:
                self.shell.remove_css_class(s)
            self.shell.add_css_class(state)
            if state == "working":
                self.stack.set_visible_child_name("working")
                if not self.spin_timer:
                    self.spin_timer = GLib.timeout_add(110, self.spin)
            else:
                self.glyph.set_text({"needs": "!", "done": "✓"}.get(state, "✦"))
                self.stack.set_visible_child_name("glyph")
            self.badge.set_visible(bool(count) and not self.expanded)
            self.badge.set_text(str(min(count, 9)))

    def on_click(self, gesture, n, x, y):
        if self.expanded or self.moved or self.warming:
            return
        if gesture.get_current_button() == 3:
            self.menu.popup()
        else:
            self.set_expanded(True)


class PanelView(Gtk.Box):
    """The chat panel: it lives inside the Widget's shell and is shown when the bubble is expanded."""

    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, width_request=PANEL_W - 2, height_request=PANEL_H - 2)
        self.app = app
        self._sigs = {}  # per part of the panel: what it was last built from, so only what changed is rebuilt

        self.split = Adw.OverlaySplitView(sidebar_width_fraction=0.3, min_sidebar_width=200, max_sidebar_width=250,
                                          collapsed=False, vexpand=True)
        self.toasts = Adw.ToastOverlay(child=self.split, vexpand=True)
        self.append(self.toasts)

        # sidebar: sessions + plan usage
        side = Adw.ToolbarView()
        side.add_css_class("ember-sidebar")
        # Plain boxes, not Adw.HeaderBar: its built-in "drag to move the window" handler starts a window-manager
        # move that fights our own dragging (the window snaps back on the first drag).
        self.side_head = Gtk.CenterBox(center_widget=Adw.WindowTitle(title="Sessions"))
        self.side_head.add_css_class("ember-header")
        side.add_top_bar(self.side_head)
        self.session_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, margin_start=6, margin_end=6)
        self.session_list.add_css_class("navigation-sidebar")
        self.session_list.connect("row-selected", self.on_session_row)  # click or arrow keys
        self.usage = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=14, margin_end=14,
                             margin_bottom=12, margin_top=6)
        side_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side_box.append(Gtk.ScrolledWindow(vexpand=True, child=self.session_list,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER))
        side_box.append(self.usage)
        side.set_content(side_box)
        self.split.set_sidebar(side)

        # content: header, chat, ask card, reply bar
        content = Adw.ToolbarView()
        self.title = Adw.WindowTitle(title="Ember", subtitle="")
        head = self.head = Gtk.CenterBox(center_widget=self.title)
        head.add_css_class("ember-header")
        head_start, head_end = Gtk.Box(spacing=4), Gtk.Box(spacing=4)
        head.set_start_widget(head_start)
        head.set_end_widget(head_end)
        toggle = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text="Sessions")
        toggle.set_active(True)
        toggle.bind_property("active", self.split, "show-sidebar", GObject.BindingFlags.BIDIRECTIONAL)
        self.split.bind_property("collapsed", toggle, "visible", GObject.BindingFlags.SYNC_CREATE)  # only needed when narrow
        head_start.append(toggle)
        collapse = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Collapse to the bubble (Esc)")
        collapse.add_css_class("flat")
        collapse.connect("clicked", lambda _b: app.hide_panel())
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=app.menu_model, primary=True)
        menu_button.add_css_class("flat")
        head_end.append(menu_button)
        head_end.append(collapse)
        content.add_top_bar(head)

        self.transcript = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=16, margin_end=16,
                                  margin_top=12, margin_bottom=12)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                         child=Adw.Clamp(maximum_size=760, tightening_threshold=600,
                                                         child=self.transcript))
        self.stick_to_end = False
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", lambda *_: setattr(self, "stick_to_end", False))  # you took over
        self.scroll.add_controller(wheel)
        empty = Adw.StatusPage(icon_name="chat-bubble-text-symbolic", title="No Claude Code sessions",
                               description="Start claude in a terminal and it will appear here.")
        self.pages = Gtk.Stack(vexpand=True, vhomogeneous=False, hhomogeneous=False)  # size to the page shown, not the biggest
        self.pages.add_named(self.scroll, "chat")
        self.pages.add_named(empty, "empty")

        # The card for questions and permissions: its content scrolls within a height cap, and its buttons are
        # pinned below it, so a long question can never push the buttons out of the panel.
        self.card_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.card_actions = Gtk.Box(halign=Gtk.Align.END)
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=12, margin_end=12)
        self.card.add_css_class("ask-card")
        self.card.append(Gtk.ScrolledWindow(child=self.card_body, propagate_natural_height=True,
                                            max_content_height=310, hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.card.append(self.card_actions)
        self.card.set_visible(False)
        self.entry = Composer()
        self.entry.on_changed = self.update_palette
        self.history, self.hist_i, self.hist_draft = {}, None, ""  # sent messages per session, for the up arrow
        self.drafts, self.draft_sid = {}, None  # unsent text per session, kept when you switch
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)  # before the text view, and before the panel's Esc
        keys.connect("key-pressed", self.on_entry_key)
        self.entry.view.add_controller(keys)
        self.send_btn = Gtk.Button(icon_name="mail-send-symbolic", tooltip_text="Send", valign=Gtk.Align.END)
        self.send_btn.add_css_class("circular")
        self.send_btn.add_css_class("ember-send")
        self.send_btn.connect("clicked", self.send)
        bar = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=2, margin_bottom=12, valign=Gtk.Align.END)
        bar.append(self.entry)
        bar.append(self.send_btn)
        # the command palette opens above the entry when the text starts with "/"
        self.palette_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, can_focus=False, focusable=False)
        self.palette_list.connect("row-activated", lambda _l, row: self.accept_command(row))
        self.palette = Gtk.Popover(autohide=False, has_arrow=False, position=Gtk.PositionType.TOP, can_focus=False,
                                   child=self.palette_list)
        self.palette.add_css_class("palette")
        self.palette.set_parent(self.entry)
        # "Claude is working": a row under the chat with a spinner, the last step and the elapsed time
        self.working = Gtk.Box(spacing=10, margin_start=12, margin_end=12)
        self.working.add_css_class("working-row")
        self.work_spin = Gtk.Label(label=SPIN_FRAMES[0])
        self.work_spin.add_css_class("spin")
        self.work_text = Gtk.Label(xalign=0, ellipsize=3, hexpand=True, use_markup=True)
        self.work_time = Gtk.Label()
        self.work_time.add_css_class("dim-label")
        for w in (self.work_spin, self.work_text, self.work_time):
            self.working.append(w)
        self.working.set_visible(False)
        self.work_since, self.work_activity, self.work_timer, self.work_frame = 0.0, "", 0, 0
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for w in (self.pages, self.working, self.card, bar):
            body.append(w)
        content.set_content(body)
        self.split.set_content(content)

    # -- actions --
    def send(self, *_):
        self.submit(self.entry.get_text().strip())

    def submit(self, text):
        """Sends a reply or a /command to the selected session."""
        s = self.app.store.selected()
        if not text or not s:
            return
        if self.app.store.send(text, s.id):
            self.entry.set_text("")
            sent = self.history.setdefault(s.id, [])
            if not sent or sent[-1] != text:
                sent.append(text)
            self.hist_i = None
        else:
            self.toasts.add_toast(Adw.Toast(title="That session isn't listening. Restart it or run /reload-plugins."))

    # -- command palette --
    def update_palette(self, *_):
        text = self.entry.get_text()
        if not text.startswith("/") or " " in text or "\n" in text:  # past the command name: it is arguments now
            self.palette.popdown()
            return
        s = self.app.store.selected()
        found = commands.match(text[1:], commands.all_commands(s.cwd if s else ""))
        self.palette_list.remove_all()
        for name, description in found:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=4, margin_end=4)
            title = Gtk.Label(label=name, xalign=0)
            title.add_css_class("cmd-name")
            sub = Gtk.Label(label=description, xalign=0, ellipsize=3, max_width_chars=46)
            sub.add_css_class("dim-label")
            sub.add_css_class("caption")
            box.append(title)
            box.append(sub)
            row = Gtk.ListBoxRow(child=box, can_focus=False, focusable=False)
            row.command = name
            self.palette_list.append(row)
        if not found:
            self.palette.popdown()
            return
        self.palette_list.select_row(self.palette_list.get_row_at_index(0))
        self.palette.popup()

    def move_palette(self, step):
        row = self.palette_list.get_selected_row()
        index = (row.get_index() if row else -1) + step
        target = self.palette_list.get_row_at_index(max(0, index))
        if target:
            self.palette_list.select_row(target)

    def accept_command(self, row):
        if row:
            self.entry.set_text(row.command + " ")
            self.entry.set_position(-1)
            self.palette.popdown()
            self.entry.grab_focus_without_selecting()

    def on_entry_key(self, _ctrl, keyval, _code, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if state & Gdk.ModifierType.SHIFT_MASK:
                return False  # a new line
            self.on_entry_activate()
            return True
        if self.palette.get_visible():
            if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
                self.move_palette(1 if keyval == Gdk.KEY_Down else -1)
            elif keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
                self.accept_command(self.palette_list.get_selected_row())
            elif keyval == Gdk.KEY_Escape:  # closes the palette only, not the whole panel
                self.palette.popdown()
            else:
                return False
            return True
        if keyval == Gdk.KEY_Up and self.entry.on_first_line():
            return self.recall(-1)
        if keyval == Gdk.KEY_Down and self.hist_i is not None and self.entry.on_last_line():
            return self.recall(1)
        return False

    def recall(self, step):
        """Up/Down through the messages sent to this session; going past the newest restores what you were typing."""
        sent = self.history.get(self.draft_sid, [])
        if not sent or (self.hist_i is None and step > 0):
            return False
        if self.hist_i is None:
            self.hist_draft, self.hist_i = self.entry.get_text(), len(sent)
        self.hist_i = max(0, self.hist_i + step)
        if self.hist_i >= len(sent):
            self.hist_i = None
            self.entry.set_text(self.hist_draft)
        else:
            self.entry.set_text(sent[self.hist_i])
        self.entry.set_position(-1)
        self.palette.popdown()
        return True

    def on_entry_activate(self, *_):
        row = self.palette_list.get_selected_row() if self.palette.get_visible() else None
        if row and self.entry.get_text().strip() != row.command:  # Enter completes a partial name first
            self.accept_command(row)
        else:
            self.send()

    @property
    def sig(self):
        return self._sigs

    @sig.setter
    def sig(self, _value):  # `panel.sig = None` means: rebuild everything next time
        self._sigs = {}

    def changed(self, part, value):
        if self._sigs.get(part) == value:
            return False
        self._sigs[part] = value
        return True

    def on_session_row(self, _list, row):
        current = self.app.store.selected()
        if row is None or (current and row.sid == current.id):  # our own rebuild re-selects the row
            return
        self.app.store.select(row.sid)
        self.refresh()

    # -- rendering --
    def refresh(self):
        store = self.app.store
        with store.lock:
            sessions = [(s.id, s.name, s.state, s.cwd) for s in store.sessions.values()]
            sel = store.selected()
            limits = [(l["kind"], l["percent"], l.get("resets_at")) for l in store.plan_limits]
            items = list(sel.items) if sel else []
            pending = dict(sel.pending) if sel and sel.pending else None
            ctx = sel.context_percent if sel else None
            cwd = sel.cwd if sel else ""
            can_reply = bool(sel) and store.can_reply(sel.id)
            sel_id, sel_name = (sel.id, sel.name) if sel else (None, "Ember")
            working = (sel.state == "working", sel.working_since, sel.activity) if sel else (False, 0.0, "")
        subtitle = (cwd.replace(os.path.expanduser("~"), "~", 1) if cwd else "") + (
            f" · context {round(ctx)}%" if ctx is not None else "")
        self.title.set_title(sel_name)
        self.title.set_subtitle(subtitle)
        self.entry.set_sensitive(can_reply)
        self.send_btn.set_sensitive(can_reply)
        if sel_id != self.draft_sid:  # each session keeps its own unsent text
            self.drafts[self.draft_sid] = self.entry.get_text()
            self.entry.set_text(self.drafts.get(sel_id, ""))
            self.draft_sid, self.hist_i = sel_id, None
        self.update_working(working)

        # Switching sessions must not rebuild the sidebar or the usage bars: only the chat and the card change.
        if self.changed("sessions", tuple(sessions)):
            self.build_sessions(sessions, sel_id)
        elif self.changed("selected", sel_id):
            row = self.session_list.get_first_child()
            while row and getattr(row, "sid", None) != sel_id:
                row = row.get_next_sibling()
            if row:
                self.session_list.select_row(row)
        self._sigs["selected"] = sel_id
        if self.changed("usage", tuple(limits)):
            self.build_usage(limits)
        self.pages.set_visible_child_name("chat" if sel_id else "empty")
        if self.changed("chat", (sel_id, len(items), items[-1]["kind"] if items else None)):
            self.build_transcript(items)
        if self.changed("card", (sel_id, json.dumps(pending, sort_keys=True) if pending else None)):
            self.build_card(pending, sel_id)

    def update_working(self, working):
        on, since, activity = working
        self.work_since, self.work_activity = since, activity
        self.working.set_visible(on)
        if on:
            self.paint_working()
            if not self.work_timer:
                self.work_timer = GLib.timeout_add(110, self.tick_working)

    def paint_working(self):
        self.work_text.set_markup(f"<b>Claude is working</b>  <span alpha=\"70%\">{esc(self.work_activity)}</span>")
        self.work_time.set_text(fmt_duration(time.time() - self.work_since) if self.work_since else "")

    def tick_working(self):
        if not (self.working.get_visible() and self.working.get_mapped()):  # collapsed or done: stop ticking
            self.work_timer = 0
            return False
        self.work_frame += 1
        self.work_spin.set_text(SPIN_FRAMES[self.work_frame % len(SPIN_FRAMES)])
        if self.work_frame % 9 == 0:  # about once a second
            self.paint_working()
        return True

    def build_sessions(self, sessions, sel_id):
        self.session_list.remove_all()
        home = os.path.expanduser("~")
        for sid, name, state, cwd in sessions:
            row = Adw.ActionRow(title=esc(name), subtitle=esc(cwd.replace(home, "~", 1)), subtitle_lines=1,
                                activatable=True)  # else clicks do nothing
            row.sid = sid
            avatar = Gtk.Label(label=(name[:1] or "?").upper(), halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                           width_request=34, height_request=34)  # a coloured initial, steady per project name
            avatar.add_css_class("avatar")
            avatar.add_css_class(f"avatar-{sum(map(ord, name)) % 6}")
            row.add_prefix(avatar)
            pill = Gtk.Label(label=STATE_LABEL[state].rstrip("…"), valign=Gtk.Align.CENTER)
            pill.add_css_class("pill")
            pill.add_css_class(f"pill-{state}")
            row.add_suffix(pill)
            self.session_list.append(row)
            if sid == sel_id:
                self.session_list.select_row(row)

    def build_usage(self, limits):
        clear(self.usage)
        for kind, percent, resets in limits[:3]:
            label = Gtk.Label(xalign=0, use_markup=True)
            label.set_markup(f"<small>{esc(LIMIT_NAMES.get(kind, kind.replace('_', ' ')))} · {round(percent)}%</small>")
            bar = Gtk.ProgressBar(fraction=max(0.0, min(1.0, percent / 100)))
            if resets:
                bar.set_tooltip_text(f"Resets {resets}")
            self.usage.append(label)
            self.usage.append(bar)

    def build_transcript(self, items):
        clear(self.transcript)
        group = None  # consecutive tool steps share one boxed list
        for item in items[-PANEL_ITEMS:]:  # older ones are rarely wanted and cost layout time
            if item["kind"] != "tool":
                group = None
            if item["kind"] == "user":
                label = Gtk.Label(label=item["text"], wrap=True, wrap_mode=2, xalign=0, selectable=True,
                                  halign=Gtk.Align.END, max_width_chars=48)
                label.add_css_class("user-bubble")
                if item["text"].startswith("/"):
                    label.add_css_class("user-cmd")
                self.transcript.append(label)
            elif item["kind"] == "assistant":
                row = Gtk.Box(spacing=8)
                avatar = Gtk.Label(label="✦", valign=Gtk.Align.START, halign=Gtk.Align.CENTER)
                avatar.add_css_class("claude-avatar")
                body = message_widget(item["text"])
                body.set_hexpand(True)
                row.append(avatar)
                row.append(body)
                self.transcript.append(row)
            elif item["kind"] == "tool":
                if group is None:
                    group = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
                    group.add_css_class("boxed-list")
                    self.transcript.append(group)
                group.append(self.tool_row(item))
            else:
                self.transcript.append(self.summary_widget(item))
        # Long transcripts keep laying out after this returns, so follow the end each frame
        # until it settles for 6 s or you scroll.
        if not self.stick_to_end:
            self.stick_to_end = True
            deadline = GLib.get_monotonic_time() + 6_000_000
            self.scroll.add_tick_callback(lambda *_: self.follow_end(deadline))

    def follow_end(self, deadline):
        if not self.stick_to_end or GLib.get_monotonic_time() > deadline:
            self.stick_to_end = False
            return GLib.SOURCE_REMOVE
        adj = self.scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return GLib.SOURCE_CONTINUE

    def tool_row(self, item):
        diff = item.get("diff")
        icon = Gtk.Image(icon_name=ICONS.get(item["symbol"], ICONS["tool"]))
        if not (diff and diff["hunks"]):
            # A plain box, not an Adw.ActionRow (about 15 widgets each): a transcript has dozens of these, and
            # laying them out was what made switching sessions feel slow.
            box = Gtk.Box(spacing=12, margin_start=14, margin_end=14, margin_top=11, margin_bottom=11)
            box.append(icon)
            box.append(Gtk.Label(label=item["text"], xalign=0, ellipsize=3, hexpand=True))
            if diff:
                box.append(self.diff_counts(diff))
            return Gtk.ListBoxRow(child=box, activatable=False, selectable=False)
        row = Adw.ExpanderRow(title=esc(item["text"]), title_lines=1)
        row.add_prefix(icon)
        row.add_suffix(self.diff_counts(diff))
        lines = []
        for h in diff["hunks"]:
            for line in h["lines"]:
                color = "#3fb950" if line.startswith("+") else "#f85149" if line.startswith("-") else "#8b949e"
                lines.append(f'<span foreground="{color}">{esc(line)}</span>')
        if diff["truncated"]:
            lines.append("…")
        body = Gtk.Label(xalign=0, selectable=True, use_markup=True)
        body.set_markup("\n".join(lines))
        body.add_css_class("diff-block")
        scroller = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, child=body, max_content_height=300,
                                      propagate_natural_height=True)
        row.add_row(Gtk.ListBoxRow(child=scroller, activatable=False, selectable=False))
        return row

    @staticmethod
    def diff_counts(diff):
        box = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        add, rem = Gtk.Label(label=f"+{diff['added']}"), Gtk.Label(label=f"−{diff['removed']}")
        add.add_css_class("diff-add")
        rem.add_css_class("diff-del")
        box.append(add)
        box.append(rem)
        return box

    @staticmethod
    def summary_widget(item):
        parts = []
        if item.get("seconds") is not None:
            parts.append(f"worked {fmt_duration(item['seconds'])}")
        if item["files"]:
            parts.append(f"{len(item['files'])} file{'s' if len(item['files']) != 1 else ''}")
        if item["commands"]:
            parts.append(f"{item['commands']} command{'s' if item['commands'] != 1 else ''}")
        if item["added"] or item["removed"]:
            parts.append(f"+{item['added']} −{item['removed']}")
        row = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        icon = Gtk.Image(icon_name="emblem-ok-symbolic")
        icon.add_css_class("dot-done")
        label = Gtk.Label(label="Done" + (" · " + " · ".join(parts) if parts else ""))
        label.add_css_class("dim-label")
        label.add_css_class("caption")
        row.append(icon)
        row.append(label)
        return row

    def build_card(self, p, sid):
        clear(self.card_body)
        clear(self.card_actions)
        self.card.set_visible(bool(p))
        if not p:
            return
        store = self.app.store
        title = {"permission": f"Allow {p.get('tool')}?", "questions": "Claude has a question",
                 "terminal": p.get("title")}[p["kind"]]
        head = Gtk.Label(label=title, xalign=0)
        head.add_css_class("heading")
        self.card_body.append(head)
        if p["kind"] in ("permission", "terminal"):
            detail = Gtk.Label(label=p.get("detail", ""), xalign=0, wrap=True, wrap_mode=2, lines=4, ellipsize=3)
            if p["kind"] == "permission":
                detail.add_css_class("code-block")
            self.card_body.append(detail)
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END)

        def button(label, cb, css=None):
            b = Gtk.Button(label=label)
            if css:
                b.add_css_class(css)
            b.connect("clicked", lambda _b: cb())
            row.append(b)
            return b

        to_terminal = lambda: store.finish(p["key"], None)  # noqa: E731
        if p["kind"] == "permission":
            button("Use the terminal", to_terminal, "flat")
            button("Deny", lambda: store.answer_permission(p["key"], False), "destructive-action")
            button("Allow", lambda: store.answer_permission(p["key"], True), "suggested-action")
        elif p["kind"] == "terminal":
            button("Open terminal", lambda: self.app.open_terminal(sid), "suggested-action")
        else:
            chosen = []  # per question: [(check, label)]
            for q in p["questions"]:
                self.card_body.append(Gtk.Label(label=q["text"], xalign=0, wrap=True))
                options = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
                options.add_css_class("boxed-list")
                first, buttons = None, []
                for o in q["options"]:
                    check = Gtk.CheckButton()
                    if not q["multi"]:  # radio behaviour; nothing starts selected
                        if first:
                            check.set_group(first)
                        first = first or check
                    r = Adw.ActionRow(title=esc(o["label"]), subtitle=esc(o["description"]), subtitle_lines=2,
                                      activatable_widget=check, tooltip_text=o["description"] or None)
                    r.add_prefix(check)
                    options.append(r)
                    buttons.append((check, o["label"]))
                self.card_body.append(options)
                chosen.append(buttons)

            def picks():
                return {q["text"]: [label for c, label in buttons if c.get_active()]
                        for q, buttons in zip(p["questions"], chosen)}

            button("Use the terminal", to_terminal, "flat")
            send = button("Send answer", lambda: store.answer_questions(
                p["key"], {k: ", ".join(v) for k, v in picks().items()}), "suggested-action")
            send.set_sensitive(False)  # every question needs a choice
            for buttons in chosen:
                for c, _label in buttons:
                    c.connect("toggled", lambda _c: send.set_sensitive(all(picks().values())))
        self.card_actions.append(row)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.settings = load_settings()
        self.store = core.Store()
        self.live = []  # notifications kept alive so their action callbacks fire
        self.widget = None
        self.started = False

    @property
    def panel_open(self):
        return bool(self.widget and self.widget.expanded)

    def do_startup(self):
        Adw.Application.do_startup(self)
        Notify.init("Ember")
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        for key, _label in SETTINGS_MENU:
            action = Gio.SimpleAction.new_stateful(key, None, GLib.Variant.new_boolean(self.settings[key]))
            action.connect("change-state", self.on_setting, key)
            self.add_action(action)
        for name, cb in (("about", self.show_about), ("quit", lambda *_: self.quit())):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", cb)
            self.add_action(action)
        self.menu_model = Gio.Menu()
        section, tail = Gio.Menu(), Gio.Menu()
        for key, label in SETTINGS_MENU:
            section.append(label, f"app.{key}")
        tail.append("About Ember", "app.about")
        tail.append("Quit Ember", "app.quit")
        self.menu_model.append_section(None, section)
        self.menu_model.append_section(None, tail)

        s = self.store
        s.on_change = lambda: GLib.idle_add(self.refresh)
        s.on_done = lambda session: GLib.idle_add(self.session_finished, session.id)
        s.on_needs_you = lambda session, title: GLib.idle_add(self.session_needs_you, session.id, title)
        try:
            self.server = core.start_server(s, core.load_or_create_token())
        except core.AlreadyRunning:
            print("Ember is already running.")
            os._exit(1)  # SystemExit inside a GApplication vfunc would only print a traceback
        self.widget = Widget(self)
        self.widget.set_application(self)
        self.hold()  # stay alive while collapsed to the bubble
        GLib.timeout_add_seconds(2, lambda: self.refresh() or True)  # reply-ability ages out without an event
        self.apply_visibility()

    def do_activate(self):
        if self.started:  # launching Ember again opens the panel; the first launch stays a bubble
            self.show_panel()
        self.started = True

    def on_setting(self, action, value, key):
        action.set_state(value)
        self.settings[key] = value.get_boolean()
        save_settings(self.settings)
        self.refresh()

    def show_about(self, *_):
        Adw.AboutWindow(transient_for=self.widget, application_name="Ember", application_icon="chat-bubble-text",
                        developer_name="Ember", version="1.0.0",
                        comments="A floating companion for Claude Code. Based on Glaude by Vaseem Cholakkan.",
                        license_type=Gtk.License.MIT_X11).present()

    # -- UI plumbing --
    def apply_visibility(self):
        w = self.widget
        w.set_visible(self.settings["always_visible"] or self.store.aggregate() == "needs" or w.expanded)

    def refresh(self):
        if not self.widget:
            return False
        self.widget.update()
        self.apply_visibility()
        if self.widget.expanded:
            self.widget.panel.refresh()
        return False  # as an idle callback it runs once

    def toggle_panel(self):
        self.widget.set_expanded(not self.widget.expanded)

    def show_panel(self, sid=None):
        if sid:
            self.store.select(sid)
        if self.widget.expanded:  # already open: bring it forward on the right session
            self.widget.panel.sig = None
            self.widget.panel.refresh()
            self.widget.present()
        else:
            self.widget.set_expanded(True)

    def hide_panel(self):
        self.widget.set_expanded(False)

    def open_terminal(self, sid):
        s = self.store.sessions.get(sid)
        if s and not reveal_terminal(s):
            self.notify("Switch to your terminal", f"{s.name}: claude is running on {s.tty or 'an unknown tty'}", [])

    # -- notifications --
    def sound(self, name):
        if self.settings["sounds"]:
            subprocess.Popen(["canberra-gtk-play", "-i", name], stderr=subprocess.DEVNULL)

    def notify(self, title, body, actions, icon="dialog-information"):
        if not self.settings["notifications"] or self.store.notify_mode != "ember":
            return
        n = Notify.Notification.new(title, body[:240], icon)
        for action_id, label, cb in actions:
            n.add_action(action_id, label, lambda _n, _a, cb=cb: GLib.idle_add(cb))
        n.connect("closed", lambda _n: self.live.remove(n) if n in self.live else None)
        self.live = self.live[-8:] + [n]
        try:
            n.show()
        except GLib.Error:
            pass

    def session_finished(self, sid):
        s = self.store.sessions.get(sid)
        if not s:
            return
        self.sound("complete")
        if self.widget.expanded and self.widget.is_active():
            return
        last = next((i["text"] for i in reversed(s.items) if i["kind"] == "assistant"), "")
        self.notify(f"{s.name} finished", last, [("open", "Open Ember", lambda: self.show_panel(sid))],
                    "emblem-ok-symbolic")

    def session_needs_you(self, sid, title):
        s = self.store.sessions.get(sid)
        p = s.pending if s else None
        if not p:
            return
        self.sound("message-new-instant")
        actions = [("open", "Open Ember", lambda: self.show_panel(sid))]
        body = p.get("detail", "")
        if p["kind"] == "permission":
            actions = [("allow", "Allow", lambda: self.store.answer_permission(p["key"], True)),
                       ("deny", "Deny", lambda: self.store.answer_permission(p["key"], False)),
                       ("open", "Open Ember", lambda: self.show_panel(sid))]
        elif p["kind"] == "terminal":
            actions = [("term", "Open terminal", lambda: self.open_terminal(sid))]
        elif p["kind"] == "questions" and p["questions"]:
            q = p["questions"][0]
            body = q["text"]
            if len(p["questions"]) == 1 and not q["multi"] and 1 <= len(q["options"]) <= 4:
                actions = [(f"o{i}", o["label"], lambda o=o: self.store.answer_questions(
                    p["key"], {q["text"]: o["label"]})) for i, o in enumerate(q["options"])]
        self.notify(f"{s.name} needs you", f"{title}\n{body}", actions, "dialog-question")


if __name__ == "__main__":
    raise SystemExit(App().run(None))
