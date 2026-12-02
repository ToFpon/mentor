"""Ce que GTK 4 ne sait plus faire pour une fenêtre, fait directement en X11 (libX11 par ctypes) — repris de
Nausicaa (`nausicaa/ui/x11.py`, image dans l'image) pour la bulle d'écoute :

- type « notification » (_NET_WM_WINDOW_TYPE_NOTIFICATION) : ni bordure, ni barre des tâches, au-dessus des autres ;
- ne prend jamais le clavier (WM_HINTS input = faux) : on peut parler en tapant ailleurs ;
- placée en bas à droite de la zone utile de l'écran (_NET_MOVERESIZE_WINDOW + XMoveWindow).

Sous Wayland, une application n'a pas ces droits : ces fonctions ne font rien (renvoient False).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from typing import Optional

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk  # noqa: E402

CLIENT_MESSAGE = 33
SUBSTRUCTURE_REDIRECT = 1 << 20
SUBSTRUCTURE_NOTIFY = 1 << 19
NET_WM_STATE_ADD = 1
XA_ATOM = 4
PROP_MODE_REPLACE = 0
INPUT_HINT = 1


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("l", ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [("xclient", _ClientMessage), ("pad", ctypes.c_long * 24)]


class _WMHints(ctypes.Structure):
    _fields_ = [("flags", ctypes.c_long), ("input", ctypes.c_int), ("initial_state", ctypes.c_int),
                ("icon_pixmap", ctypes.c_ulong), ("icon_window", ctypes.c_ulong), ("icon_x", ctypes.c_int),
                ("icon_y", ctypes.c_int), ("icon_mask", ctypes.c_ulong), ("window_group", ctypes.c_ulong)]


_lib = None
_dpy = None


def _display():
    """Notre connexion X (ouverte une fois), None hors X11."""
    global _lib, _dpy
    if _dpy is not None:
        return _dpy
    if not os.environ.get("DISPLAY") or not type(Gdk.Display.get_default()).__name__.startswith("X11"):
        return None
    try:
        _lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    except OSError:
        return None
    _lib.XOpenDisplay.restype = ctypes.c_void_p
    _lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    _lib.XInternAtom.restype = ctypes.c_ulong
    _lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    _lib.XDefaultRootWindow.restype = ctypes.c_ulong
    _lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    _lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long,
                                ctypes.POINTER(_XEvent)]
    _lib.XMoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
    _lib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    _lib.XSetWMHints.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_WMHints)]
    _lib.XFlush.argtypes = [ctypes.c_void_p]
    dpy = _lib.XOpenDisplay(None)
    _dpy = dpy or None
    return _dpy


def xid(window) -> Optional[int]:
    """Identifiant X11 d'une Gtk.Window réalisée, None hors X11."""
    surface = window.get_surface()
    if surface is None:
        return None
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
    except (ValueError, ImportError):
        return None
    if not isinstance(surface, GdkX11.X11Surface):
        return None
    return surface.get_xid()


def _state(dpy, wid, *names: bytes):
    ev = _XEvent()
    ev.xclient.type = CLIENT_MESSAGE
    ev.xclient.send_event = 1
    ev.xclient.window = wid
    ev.xclient.message_type = _lib.XInternAtom(dpy, b"_NET_WM_STATE", 0)
    ev.xclient.format = 32
    ev.xclient.l[0] = NET_WM_STATE_ADD
    ev.xclient.l[1] = _lib.XInternAtom(dpy, names[0], 0)
    ev.xclient.l[2] = _lib.XInternAtom(dpy, names[1], 0) if len(names) > 1 else 0
    ev.xclient.l[3] = 1                                   # source : une application
    _lib.XSendEvent(dpy, _lib.XDefaultRootWindow(dpy), 0, SUBSTRUCTURE_REDIRECT | SUBSTRUCTURE_NOTIFY,
                    ctypes.byref(ev))


def make_notification(window) -> bool:
    """Type « notification », sans clavier, hors de la barre des tâches. Avant l'affichage (« realize ») ET après
    (« map » : GTK réécrit WM_HINTS en affichant la fenêtre)."""
    dpy, wid = _display(), xid(window)
    if dpy is None or wid is None:
        return False
    kind = (ctypes.c_ulong * 1)(_lib.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE_NOTIFICATION", 0))
    _lib.XChangeProperty(dpy, wid, _lib.XInternAtom(dpy, b"_NET_WM_WINDOW_TYPE", 0), XA_ATOM, 32,
                         PROP_MODE_REPLACE, kind, 1)
    hints = _WMHints(flags=INPUT_HINT, input=0)
    _lib.XSetWMHints(dpy, wid, ctypes.byref(hints))
    try:
        surface = window.get_surface()
        surface.set_skip_taskbar_hint(True)
        surface.set_skip_pager_hint(True)
    except (AttributeError, TypeError):
        pass
    if window.get_mapped():
        _state(dpy, wid, b"_NET_WM_STATE_ABOVE", b"_NET_WM_STATE_SKIP_TASKBAR")
    _lib.XFlush(dpy)
    return True


def move(window, x: int, y: int) -> bool:
    """Placer la fenêtre (coordonnées X11, en pixels de l'écran) : _NET_MOVERESIZE_WINDOW (suivi par Mutter et
    openbox), XMoveWindow en plus pour un gestionnaire qui ne connaîtrait pas le message."""
    dpy, wid = _display(), xid(window)
    if dpy is None or wid is None:
        return False
    ev = _XEvent()
    ev.xclient.type = CLIENT_MESSAGE
    ev.xclient.send_event = 1
    ev.xclient.window = wid
    ev.xclient.message_type = _lib.XInternAtom(dpy, b"_NET_MOVERESIZE_WINDOW", 0)
    ev.xclient.format = 32
    ev.xclient.l[0] = 1 | (1 << 8) | (1 << 9) | (1 << 12)   # NorthWest, x et y fournis, source : application
    ev.xclient.l[1] = int(x)
    ev.xclient.l[2] = int(y)
    _lib.XSendEvent(dpy, _lib.XDefaultRootWindow(dpy), 0, SUBSTRUCTURE_REDIRECT | SUBSTRUCTURE_NOTIFY,
                    ctypes.byref(ev))
    _lib.XMoveWindow(dpy, wid, int(x), int(y))
    _lib.XFlush(dpy)
    return True


def position(window) -> Optional[tuple]:
    """Position de la fenêtre sur l'écran (x, y), en pixels X11 — pour les tests."""
    dpy, wid = _display(), xid(window)
    if dpy is None or wid is None:
        return None
    _lib.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                           ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong)]
    x, y, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
    _lib.XTranslateCoordinates(dpy, wid, _lib.XDefaultRootWindow(dpy), 0, 0, ctypes.byref(x), ctypes.byref(y),
                               ctypes.byref(child))
    return x.value, y.value


def workarea(window) -> Optional[tuple]:
    """Zone utile de l'écran (sans tableau de bord ni dock), en pixels X11 : celui de la fenêtre, sinon le premier."""
    display = window.get_display()
    if display is None:
        return None
    surface = window.get_surface()
    monitor = display.get_monitor_at_surface(surface) if surface is not None else None
    if monitor is None:
        monitors = display.get_monitors()
        monitor = monitors.get_item(0) if monitors.get_n_items() else None
    if monitor is None:
        return None
    rect = None
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
        if isinstance(monitor, GdkX11.X11Monitor):
            rect = GdkX11.X11Monitor.get_workarea(monitor)
    except (ValueError, ImportError, AttributeError, TypeError):
        rect = None
    if rect is None:
        rect = monitor.get_geometry()
    scale = monitor.get_scale_factor() or 1
    return rect.x * scale, rect.y * scale, rect.width * scale, rect.height * scale
