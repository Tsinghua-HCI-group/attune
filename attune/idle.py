"""Read idle duration without subscribing to keyboard or mouse events."""

import ctypes
import os


class ScreenSaverInfo(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("until", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("mask", ctypes.c_ulong),
    ]


class DesktopIdle:
    def __init__(self):
        self.display = None
        if not os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            return
        try:
            self.x11 = ctypes.CDLL("libX11.so.6")
            self.xss = ctypes.CDLL("libXss.so.1")
            self.x11.XOpenDisplay.restype = ctypes.c_void_p
            self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
            self.display = ctypes.c_void_p(self.x11.XOpenDisplay(None))
            if self.display:
                self.root = ctypes.c_ulong(self.x11.XDefaultRootWindow(self.display))
        except OSError:
            self.display = None

    def read(self, fallback):
        if self.display:
            info = ScreenSaverInfo()
            if self.xss.XScreenSaverQueryInfo(self.display, self.root, ctypes.byref(info)):
                return info.idle
        return fallback

    def close(self):
        if self.display:
            self.x11.XCloseDisplay(self.display)
            self.display = None
