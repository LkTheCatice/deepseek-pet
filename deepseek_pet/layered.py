"""Per-pixel-alpha Windows layered window for the pet sprite.

Tk's ``-transparentcolor`` can only make one exact colour transparent.  That
forces a binary alpha edge and leaves dark/green matte pixels around the
character, which is invisible on a dark wallpaper but very visible on a light
one.  ``UpdateLayeredWindow`` accepts a 32-bit premultiplied DIB, so the original
soft alpha survives and edges blend correctly on any background.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PIL import Image, ImageChops

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
GA_ROOT = 2
DIB_RGB_COLORS = 0

# 64-bit safe signatures
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
    ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
    wintypes.COLORREF, ctypes.c_void_p, wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_longlong
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
user32.SetWindowLongPtrW.restype = ctypes.c_longlong

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [
        ("rgbBlue", ctypes.c_ubyte),
        ("rgbGreen", ctypes.c_ubyte),
        ("rgbRed", ctypes.c_ubyte),
        ("rgbReserved", ctypes.c_ubyte),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class LayeredWindow:
    def __init__(self, window) -> None:
        self.window = window
        window.update_idletasks()
        raw = window.winfo_id()
        root = user32.GetAncestor(raw, GA_ROOT)
        self.hwnd = root or raw
        style = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)

    def update(self, image: Image.Image, opacity: float = 1.0) -> bool:
        image = image.convert("RGBA")
        width, height = image.size
        alpha = image.getchannel("A")
        alpha_rgb = Image.merge("RGB", (alpha, alpha, alpha))
        premul = ImageChops.multiply(image.convert("RGB"), alpha_rgb)
        red, green, blue = premul.split()
        bgra = Image.merge("RGBA", (red, green, blue, alpha)).tobytes("raw", "BGRA")

        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bmi.bmiHeader.biSizeImage = width * height * 4
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(
            screen, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        old = gdi32.SelectObject(mem, hbmp)
        try:
            ctypes.memmove(bits, bgra, width * height * 4)
            dst = wintypes.POINT(self.window.winfo_rootx(), self.window.winfo_rooty())
            size = wintypes.SIZE(width, height)
            src = wintypes.POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, round(opacity * 255))), AC_SRC_ALPHA)
            ok = user32.UpdateLayeredWindow(
                self.hwnd, screen, ctypes.byref(dst), ctypes.byref(size),
                mem, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA,
            )
            return bool(ok)
        finally:
            gdi32.SelectObject(mem, old)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(None, screen)

    def close(self) -> None:
        """Kept for the pet window lifecycle; the per-frame surface is already freed."""
        return
