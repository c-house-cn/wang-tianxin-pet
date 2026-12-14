from __future__ import annotations

import collections
import ctypes
import math
import os
import sys
import time
import threading
import traceback
from ctypes import wintypes
from typing import Any, Callable

import cv2
import numpy as np


def _enable_per_monitor_v2_dpi() -> None:
    """Unlocks 1:1 native physical Retina pixels on 125%/150%/200% High-DPI Windows monitors (zero DWM bitmap upscale blur!)."""
    if os.name != "nt":
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


_enable_per_monitor_v2_dpi()

__all__ = ["alpha_blit_rgba", "HighFpsLayeredWindow"]

try:
    _WINFUNCTYPE = ctypes.WINFUNCTYPE
except AttributeError:
    _WINFUNCTYPE = ctypes.CFUNCTYPE

LRESULT = ctypes.c_ssize_t
HANDLE = wintypes.HANDLE
HWND = getattr(wintypes, "HWND", HANDLE)
HDC = getattr(wintypes, "HDC", HANDLE)
HINSTANCE = getattr(wintypes, "HINSTANCE", HANDLE)
HMENU = getattr(wintypes, "HMENU", HANDLE)
HBITMAP = getattr(wintypes, "HBITMAP", HANDLE)
HBITMAP = getattr(wintypes, "HBITMAP", HANDLE)
HCURSOR = getattr(wintypes, "HCURSOR", HANDLE)
UINT = wintypes.UINT
DWORD = wintypes.DWORD
BOOL = wintypes.BOOL
LONG = wintypes.LONG
BYTE = wintypes.BYTE
WPARAM = wintypes.WPARAM
LPARAM = wintypes.LPARAM
LPCWSTR = wintypes.LPCWSTR
LPWSTR = wintypes.LPWSTR
POINT = wintypes.POINT
SIZE = wintypes.SIZE
RECT = wintypes.RECT
MSG = wintypes.MSG

WNDPROC = _WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HANDLE),
        ("hCursor", HANDLE),
        ("hbrBackground", HANDLE),
        ("lpszMenuName", LPCWSTR),
        ("lpszClassName", LPCWSTR),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [
        ("rgbBlue", BYTE),
        ("rgbGreen", BYTE),
        ("rgbRed", BYTE),
        ("rgbReserved", BYTE),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", DWORD),
        ("biWidth", LONG),
        ("biHeight", LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", DWORD),
        ("biSizeImage", DWORD),
        ("biXPelsPerMeter", LONG),
        ("biYPelsPerMeter", LONG),
        ("biClrUsed", DWORD),
        ("biClrImportant", DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", RGBQUAD * 1),
    ]


WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_ACCEPTFILES = 0x00000010

CS_DBLCLKS = 0x0008
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0

SW_SHOWNOACTIVATE = 4

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

WM_NULL = 0x0000
WM_CREATE = 0x0001
WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_CLOSE = 0x0010
WM_ERASEBKGND = 0x0014
WM_NCCREATE = 0x0081
WM_NCDESTROY = 0x0082
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CAPTURECHANGED = 0x0215
WM_DROPFILES = 0x0233

MF_STRING = 0x0000
MF_GRAYED = 0x0001
MF_CHECKED = 0x0008
MF_SEPARATOR = 0x0800

TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

SPI_GETWORKAREA = 0x0030
SM_CXSCREEN = 0
SM_CYSCREEN = 1
IDC_ARROW = 32512

TIMER_ID = 1
TIMER_INTERVAL_MS = 12
WM_PACED_FRAME = 0x8000 + 103

MENU_TRYPLAY = 1001
MENU_UNDO = 1002
MENU_OPEN_RECYCLE = 1003
MENU_RELOAD = 1004
MENU_SIZE_80 = 1005
MENU_SIZE_100 = 1006
MENU_SIZE_125 = 1007
MENU_EXIT = 1008
MENU_IDLE = 1009


_WIN32_MODULES: tuple[Any, Any, Any, Any, Any] | None = None


def _configure_win32(user32: Any, gdi32: Any, kernel32: Any, winmm: Any, shell32: Any) -> None:
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = ctypes.c_ushort
    user32.UnregisterClassW.argtypes = [LPCWSTR, HINSTANCE]
    user32.UnregisterClassW.restype = BOOL
    user32.CreateWindowExW.argtypes = [
        DWORD, LPCWSTR, LPCWSTR, DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        HWND, HMENU, HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = HWND
    user32.DestroyWindow.argtypes = [HWND]
    user32.DestroyWindow.restype = BOOL
    user32.DefWindowProcW.argtypes = [HWND, UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), HWND, UINT, UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.SetTimer.argtypes = [HWND, ctypes.c_size_t, UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [HWND, ctypes.c_size_t]
    user32.KillTimer.restype = BOOL
    user32.GetDC.argtypes = [HWND]
    user32.GetDC.restype = HDC
    user32.ReleaseDC.argtypes = [HWND, HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.UpdateLayeredWindow.argtypes = [
        HWND, HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
        HDC, ctypes.POINTER(POINT), DWORD, ctypes.POINTER(BLENDFUNCTION), DWORD,
    ]
    user32.UpdateLayeredWindow.restype = BOOL
    user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = BOOL
    user32.SetWindowPos.argtypes = [
        HWND, HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, UINT,
    ]
    user32.SetWindowPos.restype = BOOL
    user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
    user32.ShowWindow.restype = BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetCursorPos.restype = BOOL
    user32.SetCapture.argtypes = [HWND]
    user32.SetCapture.restype = HWND
    user32.ReleaseCapture.argtypes = []
    user32.ReleaseCapture.restype = BOOL
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = HMENU
    user32.AppendMenuW.argtypes = [HMENU, UINT, ctypes.c_size_t, LPCWSTR]
    user32.AppendMenuW.restype = BOOL
    user32.TrackPopupMenu.argtypes = [
        HMENU, UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [HMENU]
    user32.DestroyMenu.restype = BOOL
    user32.SetForegroundWindow.argtypes = [HWND]
    user32.SetForegroundWindow.restype = BOOL
    user32.PostMessageW.argtypes = [HWND, UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = BOOL
    user32.ValidateRect.argtypes = [HWND, ctypes.POINTER(RECT)]
    user32.ValidateRect.restype = BOOL
    user32.LoadCursorW.argtypes = [HINSTANCE, ctypes.c_void_p]
    user32.LoadCursorW.restype = HANDLE
    user32.SystemParametersInfoW.argtypes = [UINT, UINT, ctypes.c_void_p, UINT]
    user32.SystemParametersInfoW.restype = BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int

    gdi32.CreateCompatibleDC.argtypes = [HDC]
    gdi32.CreateCompatibleDC.restype = HDC
    gdi32.CreateDIBSection.argtypes = [
        HDC, ctypes.POINTER(BITMAPINFO), UINT,
        ctypes.POINTER(ctypes.c_void_p), HANDLE, DWORD,
    ]
    gdi32.CreateDIBSection.restype = HANDLE
    gdi32.SelectObject.argtypes = [HDC, HANDLE]
    gdi32.SelectObject.restype = HANDLE
    gdi32.DeleteObject.argtypes = [HANDLE]
    gdi32.DeleteObject.restype = BOOL
    gdi32.DeleteDC.argtypes = [HDC]
    gdi32.DeleteDC.restype = BOOL
    gdi32.GdiFlush.argtypes = []
    gdi32.GdiFlush.restype = BOOL

    kernel32.GetModuleHandleW.argtypes = [LPCWSTR]
    kernel32.GetModuleHandleW.restype = HANDLE
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = DWORD

    winmm.timeBeginPeriod.argtypes = [UINT]
    winmm.timeBeginPeriod.restype = UINT
    winmm.timeEndPeriod.argtypes = [UINT]
    winmm.timeEndPeriod.restype = UINT

    shell32.DragAcceptFiles.argtypes = [HWND, BOOL]
    shell32.DragAcceptFiles.restype = None
    shell32.DragQueryFileW.argtypes = [HANDLE, UINT, LPWSTR, UINT]
    shell32.DragQueryFileW.restype = UINT
    shell32.DragFinish.argtypes = [HANDLE]
    shell32.DragFinish.restype = None
    shell32.ShellExecuteW.argtypes = [
        HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, ctypes.c_int,
    ]
    shell32.ShellExecuteW.restype = HANDLE


def _get_win32() -> tuple[Any, Any, Any, Any, Any]:
    global _WIN32_MODULES
    if _WIN32_MODULES is not None:
        return _WIN32_MODULES
    if os.name != "nt":
        raise RuntimeError("HighFpsLayeredWindow 仅支持 Windows")
    windll = ctypes.windll
    user32 = windll.user32
    gdi32 = ctypes.WinDLL("gdi32")  # isolate BITMAPINFO prototypes from the Shell extractor
    kernel32 = windll.kernel32
    winmm = windll.winmm
    shell32 = windll.shell32
    _configure_win32(user32, gdi32, kernel32, winmm, shell32)
    _WIN32_MODULES = (user32, gdi32, kernel32, winmm, shell32)
    return _WIN32_MODULES


def _normalize_scene_frame(result: Any) -> np.ndarray | None:
    if isinstance(result, tuple):
        found = None
        for item in result:
            if isinstance(item, np.ndarray) and item.ndim == 3 and item.shape[2] in (3, 4):
                found = item
                break
        if found is None:
            return None
        result = found

    if not isinstance(result, np.ndarray) or result.size == 0:
        return None

    arr = result
    if arr.dtype != np.uint8:
        f = arr.astype(np.float32)
        if np.issubdtype(arr.dtype, np.floating):
            try:
                if float(np.nanmax(f)) <= 1.0:
                    f *= 255.0
            except ValueError:
                pass
        arr = np.clip(f, 0.0, 255.0).astype(np.uint8)

    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGBA)
    elif arr.ndim == 3 and arr.shape[2] == 3:
        rgba = np.empty((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
        rgba[..., :3] = arr
        rgba[..., 3] = 255
        arr = rgba
    elif arr.ndim == 3 and arr.shape[2] == 4:
        pass
    else:
        return None

    if not arr.flags["C_CONTIGUOUS"]:
        arr = np.ascontiguousarray(arr)
    return arr


def alpha_blit_rgba(
    canvas: np.ndarray,
    sprite: np.ndarray,
    cx: float,
    cy: float,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    angle_deg: float = 0.0,
    opacity: float = 1.0,
    anchor: tuple[float, float] = (0.5, 0.5),
) -> None:
    if not isinstance(canvas, np.ndarray) or not isinstance(sprite, np.ndarray):
        return
    if canvas.dtype != np.uint8 or canvas.ndim != 3 or canvas.shape[2] != 4:
        return
    if sprite.size == 0 or sprite.ndim not in (2, 3):
        return

    if sprite.dtype != np.uint8:
        sprite = np.clip(sprite.astype(np.float32), 0.0, 255.0).astype(np.uint8)

    if sprite.ndim == 2:
        sprite = cv2.cvtColor(sprite, cv2.COLOR_GRAY2RGBA)
    elif sprite.shape[2] == 3:
        sprite = cv2.cvtColor(sprite, cv2.COLOR_RGB2RGBA)
    elif sprite.shape[2] != 4:
        return

    sh, sw = int(sprite.shape[0]), int(sprite.shape[1])
    if sh <= 0 or sw <= 0:
        return

    op = float(opacity)
    if op <= 0.0 or not math.isfinite(op):
        return
    if op > 1.0:
        op = 1.0

    sx = float(scale_x)
    sy = float(scale_y)
    if abs(sx) < 1.0e-9 or abs(sy) < 1.0e-9:
        return

    try:
        ax = float(anchor[0])
        ay = float(anchor[1])
    except Exception:
        ax = 0.5
        ay = 0.5

    anchor_px = ax * sw
    anchor_py = ay * sh

    rad = math.radians(float(angle_deg))
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)

    a = cos_a * sx
    b = -sin_a * sy
    d = sin_a * sx
    e = cos_a * sy
    tx = float(cx) - (a * anchor_px + b * anchor_py)
    ty = float(cy) - (d * anchor_px + e * anchor_py)

    # Fast OpenCV C++ tight-bbox crop on non-zero alpha (0.1ms)
    sp_alpha = np.ascontiguousarray(sprite[..., 3])
    bx, by, bw, bh = cv2.boundingRect(sp_alpha)
    if bw <= 0 or bh <= 0:
        return
    sx0 = max(0, bx - 1)
    sy0 = max(0, by - 1)
    sx1 = min(sw, bx + bw + 1)
    sy1 = min(sh, by + bh + 1)

    crop = sprite[sy0:sy1, sx0:sx1]
    csh, csw = int(crop.shape[0]), int(crop.shape[1])

    # Adjust tx, ty for cropped sub-origin (sx0, sy0)
    tx_c = tx + a * float(sx0) + b * float(sy0)
    ty_c = ty + d * float(sx0) + e * float(sy0)

    corners_c = ((0.0, 0.0), (float(csw), 0.0), (0.0, float(csh)), (float(csw), float(csh)))
    cxs = [a * px + b * py + tx_c for px, py in corners_c]
    cys = [d * px + e * py + ty_c for px, py in corners_c]

    ch, cw = int(canvas.shape[0]), int(canvas.shape[1])
    x0 = max(0, int(math.floor(min(cxs))) - 1)
    y0 = max(0, int(math.floor(min(cys))) - 1)
    x1 = min(cw, int(math.ceil(max(cxs))) + 1)
    y1 = min(ch, int(math.ceil(max(cys))) + 1)
    if x1 <= x0 or y1 <= y0:
        return

    rw = x1 - x0
    rh = y1 - y0

    ca = crop[..., 3]
    if op < 0.999:
        ca = cv2.convertScaleAbs(ca, alpha=op)
    ca3 = cv2.merge((ca, ca, ca))
    premult = cv2.merge((cv2.multiply(crop[..., :3], ca3, scale=1.0 / 255.0), ca))

    matrix = np.array(
        [[a, b, tx_c - float(x0)], [d, e, ty_c - float(y0)]],
        dtype=np.float64,
    )

    warped = cv2.warpAffine(
        premult,
        matrix,
        (rw, rh),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )
    if warped is None:
        return

    wa = warped[..., 3]
    roi = canvas[y0:y1, x0:x1]
    da = roi[..., 3]
    if cv2.countNonZero(np.ascontiguousarray(da)) == 0:
        wa3 = cv2.merge((wa, wa, wa))
        roi[..., :3] = cv2.divide(warped[..., :3], wa3, scale=255.0)
        roi[..., 3] = wa
        return
    da3 = cv2.merge((da, da, da))
    dst_pm_rgb = cv2.multiply(roi[..., :3], da3, scale=1.0 / 255.0)
    inv_a = cv2.bitwise_not(wa)
    inv3 = cv2.merge((inv_a, inv_a, inv_a))
    out_pm_rgb = cv2.add(warped[..., :3], cv2.multiply(dst_pm_rgb, inv3, scale=1.0 / 255.0))
    out_a = cv2.add(wa, cv2.multiply(da, inv_a, scale=1.0 / 255.0))
    oa3 = cv2.merge((out_a, out_a, out_a))
    roi[..., :3] = cv2.divide(out_pm_rgb, oa3, scale=255.0)
    roi[..., 3] = out_a


class HighFpsLayeredWindow:
    def __init__(
        self,
        scene: Any,
        width: int | None = None,
        height: int | None = None,
        x: int | None = None,
        y: int | None = None,
        title: str = "王甜心桌宠 V2",
        on_undo_callback: Callable[[], Any] | None = None,
        on_exit_callback: Callable[[], Any] | None = None,
        scale_percent: int = 100,
        auto_create: bool = True,
        initial_xy: tuple[int, int] | None = None,
    ) -> None:
        self.scene = scene
        self._user32, self._gdi32, self._kernel32, self._winmm, self._shell32 = _get_win32()

        if width is None:
            width = int(getattr(scene, "STAGE_W", 880))
        if height is None:
            height = int(getattr(scene, "STAGE_H", 880))
        if initial_xy is not None:
            x, y = int(initial_xy[0]), int(initial_xy[1])

        self.base_w = max(1, int(width))
        self.base_h = max(1, int(height))
        self.scale_percent = max(1, int(scale_percent))
        self.scale = self.scale_percent / 100.0
        self.ww = max(1, int(round(self.base_w * self.scale)))
        self.wh = max(1, int(round(self.base_h * self.scale)))
        self.width = self.ww
        self.height = self.wh

        self._title = str(title)
        self.on_undo_callback = on_undo_callback
        self.on_exit_callback = on_exit_callback

        self._initial_x = x
        self._initial_y = y

        self.hwnd: int | None = None
        self._hinst: int | None = None
        self._class_name = f"WangTianxinHighFpsEngine_{os.getpid()}_{id(self):x}"
        self._class_atom = 0
        self._class_registered = False
        self._wndproc_cb = WNDPROC(self._window_proc)

        self._timer_period_started = False
        self._timer_id = 0
        self._destroyed = False

        self._screen_dc = None
        self.hdc_mem = None
        self.hbmp = None
        self.old_bmp = None
        self.ppv_bits = None
        self.cached_wh: tuple[int, int] | None = None
        self._dib_ctypes = None
        self._dib_view: np.ndarray | None = None
        self._upload_mul: np.ndarray | None = None
        self._upload_rgb: np.ndarray | None = None

        self._frame_intervals: collections.deque[float] = collections.deque(maxlen=30)
        self._last_tick_time: float | None = None
        self.measured_fps = 0.0

        self._clock_stop = threading.Event()
        self._tick_pending = threading.Event()
        self._dragging = False
        self._drag_offset_x = 0
        self._drag_offset_y = 0

        self._render_error_reported = False
        self._update_error_reported = False

        self._time_begin()

        if auto_create:
            try:
                self.create()
            except Exception:
                try:
                    self._shutdown()
                except Exception:
                    pass
                raise

    def _time_begin(self) -> None:
        if not self._timer_period_started:
            self._winmm.timeBeginPeriod(1)
            self._timer_period_started = True

    def _time_end(self) -> None:
        if self._timer_period_started:
            self._winmm.timeEndPeriod(1)
            self._timer_period_started = False

    def _compute_initial_position(self) -> None:
        if self._initial_x is not None and self._initial_y is not None:
            return

        work = RECT()
        ok = self._user32.SystemParametersInfoW(
            SPI_GETWORKAREA,
            0,
            ctypes.cast(ctypes.byref(work), ctypes.c_void_p),
            0,
        )
        if ok:
            left, top, right, bottom = int(work.left), int(work.top), int(work.right), int(work.bottom)
        else:
            left = top = 0
            right = int(self._user32.GetSystemMetrics(SM_CXSCREEN))
            bottom = int(self._user32.GetSystemMetrics(SM_CYSCREEN))

        if self._initial_x is None:
            x = right - self.ww - 12
        else:
            x = int(self._initial_x)

        if self._initial_y is None:
            y = bottom - self.wh - 12
        else:
            y = int(self._initial_y)

        max_x = max(left, right - self.ww)
        max_y = max(top, bottom - self.wh)
        self._initial_x = max(left, min(x, max_x))
        self._initial_y = max(top, min(y, max_y))

    def _register_class(self) -> None:
        if self._class_registered:
            return

        self._hinst = self._kernel32.GetModuleHandleW(None)
        if not self._hinst:
            raise OSError(f"GetModuleHandleW failed: {int(self._kernel32.GetLastError())}")

        wc = WNDCLASSW()
        wc.style = CS_DBLCLKS
        wc.lpfnWndProc = self._wndproc_cb
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = self._hinst
        wc.hIcon = None
        wc.hCursor = self._user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = self._class_name

        atom = self._user32.RegisterClassW(ctypes.byref(wc))
        if not atom:
            raise OSError(f"RegisterClassW failed: {int(self._kernel32.GetLastError())}")
        self._class_atom = int(atom)
        self._class_registered = True

    def _unregister_class(self) -> None:
        if self._class_registered:
            try:
                self._user32.UnregisterClassW(self._class_name, self._hinst)
            except Exception:
                pass
            self._class_registered = False
            self._class_atom = 0

    def _ensure_screen_dc(self) -> int:
        if self._screen_dc:
            return self._screen_dc
        hdc = self._user32.GetDC(None)
        if not hdc:
            raise OSError(f"GetDC failed: {int(self._kernel32.GetLastError())}")
        self._screen_dc = hdc
        return hdc

    def _destroy_surface(self) -> None:
        self._dib_view = None
        self._dib_ctypes = None
        self._upload_mul = None
        self._upload_rgb = None
        self.cached_wh = None

        if self.hdc_mem:
            if self.old_bmp:
                try:
                    self._gdi32.SelectObject(self.hdc_mem, self.old_bmp)
                except Exception:
                    pass
            if self.hbmp:
                try:
                    self._gdi32.DeleteObject(self.hbmp)
                except Exception:
                    pass
            try:
                self._gdi32.DeleteDC(self.hdc_mem)
            except Exception:
                pass

        self.hdc_mem = None
        self.hbmp = None
        self.old_bmp = None
        self.ppv_bits = None

    def _ensure_surface(self) -> None:
        if (
            self.cached_wh == (self.ww, self.wh)
            and self.hdc_mem
            and self.hbmp
            and self._dib_view is not None
            and self.ppv_bits is not None
        ):
            return

        self._destroy_surface()
        screen_dc = self._ensure_screen_dc()
        hdc_mem = self._gdi32.CreateCompatibleDC(screen_dc)
        if not hdc_mem:
            raise OSError(f"CreateCompatibleDC failed: {int(self._kernel32.GetLastError())}")

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = int(self.ww)
        bmi.bmiHeader.biHeight = -int(self.wh)
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bmi.bmiHeader.biSizeImage = int(self.ww) * int(self.wh) * 4
        bmi.bmiHeader.biXPelsPerMeter = 0
        bmi.bmiHeader.biYPelsPerMeter = 0
        bmi.bmiHeader.biClrUsed = 0
        bmi.bmiHeader.biClrImportant = 0

        ppv_bits = ctypes.c_void_p()
        hbmp = self._gdi32.CreateDIBSection(
            hdc_mem,
            ctypes.byref(bmi),
            DIB_RGB_COLORS,
            ctypes.byref(ppv_bits),
            None,
            0,
        )
        if not hbmp or not ppv_bits.value:
            self._gdi32.DeleteDC(hdc_mem)
            raise OSError(f"CreateDIBSection failed: {int(self._kernel32.GetLastError())}")

        old_bmp = self._gdi32.SelectObject(hdc_mem, hbmp)
        hgdi_error = ctypes.c_void_p(-1).value
        if not old_bmp or int(old_bmp) == hgdi_error:
            self._gdi32.DeleteObject(hbmp)
            self._gdi32.DeleteDC(hdc_mem)
            raise OSError(f"SelectObject failed: {int(self._kernel32.GetLastError())}")

        total = int(self.ww) * int(self.wh) * 4
        dib_ctypes = (ctypes.c_ubyte * total).from_address(int(ppv_bits.value))
        dib_view = np.ctypeslib.as_array(dib_ctypes).reshape((int(self.wh), int(self.ww), 4))

        self.hdc_mem = hdc_mem
        self.hbmp = hbmp
        self.old_bmp = old_bmp
        self.ppv_bits = ppv_bits
        self.cached_wh = (int(self.ww), int(self.wh))
        self._dib_ctypes = dib_ctypes
        self._dib_view = dib_view
        self._upload_mul = np.empty_like(dib_view)

    def _upload_frame(self, frame: np.ndarray) -> bool:
        if self._dib_view is None or self._upload_mul is None:
            return False

        if not frame.flags["C_CONTIGUOUS"]:
            frame = np.ascontiguousarray(frame)

        if frame.ndim != 3 or frame.shape[2] != 4:
            return False

        # Premultiply BEFORE resizing (when scale != 100%) so anti-aliased outlines never bleed dark fringes!
        if frame.shape[0] != self.wh or frame.shape[1] != self.ww:
            pm_src = cv2.cvtColor(frame, cv2.COLOR_RGBA2mRGBA)
            interp = cv2.INTER_AREA if (self.ww < frame.shape[1] or self.wh < frame.shape[0]) else cv2.INTER_LANCZOS4
            cv2.resize(pm_src, (int(self.ww), int(self.wh)), dst=self._upload_mul, interpolation=interp)
        else:
            cv2.cvtColor(frame, cv2.COLOR_RGBA2mRGBA, dst=self._upload_mul)

        cv2.cvtColor(self._upload_mul, cv2.COLOR_RGBA2BGRA, dst=self._dib_view)
        return True

    def _update_layered(self) -> bool:
        if not self.hwnd or not self.hdc_mem:
            return False

        rect = RECT()
        if not self._user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return False

        pt_dst = POINT(int(rect.left), int(rect.top))
        pt_src = POINT(0, 0)
        size = SIZE(int(self.ww), int(self.wh))
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)

        try:
            self._gdi32.GdiFlush()
        except Exception:
            pass

        ok = self._user32.UpdateLayeredWindow(
            self.hwnd,
            self._ensure_screen_dc(),
            ctypes.byref(pt_dst),
            ctypes.byref(size),
            self.hdc_mem,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        if not ok:
            if not self._update_error_reported:
                traceback.print_exc()
                print(
                    f"UpdateLayeredWindow failed: {int(self._kernel32.GetLastError())}",
                    file=sys.stderr,
                )
                self._update_error_reported = True
            return False

        self._update_error_reported = False
        return True

    def _render_frame(self) -> bool:
        if not self.hwnd:
            return False

        try:
            result = self.scene.render_frame_at(None)
        except Exception:
            if not self._render_error_reported:
                traceback.print_exc()
                self._render_error_reported = True
            return False

        frame = _normalize_scene_frame(result)
        if frame is None:
            return False

        try:
            self._ensure_surface()
            if not self._upload_frame(frame):
                return False
            self._render_error_reported = False
            return self._update_layered()
        except Exception:
            if not self._render_error_reported:
                traceback.print_exc()
                self._render_error_reported = True
            return False

    def create(self) -> int:
        if self.hwnd:
            return int(self.hwnd)
        if self._destroyed:
            raise RuntimeError("窗口已销毁")

        self._register_class()
        if self._initial_x is None or self._initial_y is None:
            self._compute_initial_position()

        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_ACCEPTFILES
        style = WS_POPUP
        hwnd = self._user32.CreateWindowExW(
            ex_style,
            self._class_name,
            self._title,
            style,
            int(self._initial_x if self._initial_x is not None else 0),
            int(self._initial_y if self._initial_y is not None else 0),
            int(self.ww),
            int(self.wh),
            None,
            None,
            self._hinst,
            None,
        )
        if not hwnd:
            raise OSError(f"CreateWindowExW failed: {int(self._kernel32.GetLastError())}")

        self.hwnd = int(hwnd)
        try:
            self._shell32.DragAcceptFiles(self.hwnd, True)

            if getattr(self.scene, 'ACTIVE_FPS', None):
                # A Windows WM_TIMER is a low-priority message with coarse wakeups.
                # Keep painting on the owner thread and never queue stale frames.
                threading.Thread(target=self._pace, args=(self.hwnd,), daemon=True).start()
            else:
                timer_id = self._user32.SetTimer(self.hwnd,TIMER_ID,TIMER_INTERVAL_MS,None)
                if not timer_id:
                    raise OSError("SetTimer failed")
                self._timer_id = int(timer_id)

            self._ensure_surface()
            self._render_frame()
            self._user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            return self.hwnd
        except Exception:
            try:
                self._user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = None
            raise

    def _pace(self, hwnd):
        due = time.perf_counter()
        while not self._clock_stop.is_set():
            active = getattr(self.scene, "_mode", None) != "idle"
            stride = 1.0/(self.scene.ACTIVE_FPS if active else 65)
            due += stride
            now = time.perf_counter()
            if due < now:
                due = now
            time.sleep(max(0.,due-now))
            if self._clock_stop.is_set():
                return
            if not self._tick_pending.is_set():
                self._tick_pending.set()
                if not self._user32.PostMessageW(hwnd, WM_PACED_FRAME, 0, 0):
                    self._tick_pending.clear()

    def _on_timer(self) -> None:
        now = time.perf_counter()
        if self._last_tick_time is not None:
            dt = now - self._last_tick_time
            if dt > 0.0:
                self._frame_intervals.append(dt)
                if self._frame_intervals:
                    total = sum(self._frame_intervals)
                    if total > 0.0:
                        self.measured_fps = len(self._frame_intervals) / total
        self._last_tick_time = now

        try:
            self._render_frame()
        except Exception:
            if not self._render_error_reported:
                traceback.print_exc()
                self._render_error_reported = True

    def _toast(self, msg: str) -> None:
        fn = getattr(self.scene, "show_toast", None)
        if callable(fn):
            try:
                fn(str(msg))
                return
            except Exception:
                traceback.print_exc()
                return
        print(msg, file=sys.stderr)

    def _trigger_meme(self, paths: list[str], real_delete: bool) -> None:
        try:
            self.scene.trigger_meme(paths, real_delete)
        except Exception:
            traceback.print_exc()

    def _request_try_play(self) -> None:
        self._trigger_meme([], False)

    def _request_undo(self) -> None:
        if callable(self.on_undo_callback):
            try:
                self.on_undo_callback()
            except Exception:
                traceback.print_exc()
                self._toast("回收站恢复失败")
            return

        for name in ("restore_last_deleted", "undo_last_delete", "restore_last"):
            fn = getattr(self.scene, name, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    traceback.print_exc()
                    self._toast("回收站恢复失败")
                return

        paths = getattr(self.scene, "last_deleted_paths", None)
        if not paths:
            self._toast("没有可捡回的文件")
        else:
            self._toast("未配置回收站恢复回调")

    def _request_open_recycle(self) -> None:
        try:
            res = self._shell32.ShellExecuteW(
                None,
                "open",
                "shell:RecycleBinFolder",
                None,
                None,
                1,
            )
            if not res or int(res) <= 32:
                self._toast("无法打开系统回收站")
        except Exception:
            traceback.print_exc()
            self._toast("无法打开系统回收站")

    def _request_reload(self) -> None:
        try:
            self.scene.load_sprites()
            self._toast("已热重载最新贴图")
        except Exception:
            traceback.print_exc()
            self._toast("热重载贴图失败")

    def _request_exit(self) -> None:
        if self.hwnd:
            self._user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        else:
            self.close()

    def set_scale_percent(self, percent: int) -> None:
        percent = int(percent)
        if percent <= 0:
            return

        if not self.hwnd:
            self.scale_percent = percent
            self.scale = percent / 100.0
            self.ww = max(1, int(round(self.base_w * self.scale)))
            self.wh = max(1, int(round(self.base_h * self.scale)))
            self.width = self.ww
            self.height = self.wh
            return

        rect = RECT()
        if not self._user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return
        old_right = int(rect.right)
        old_bottom = int(rect.bottom)

        self.scale_percent = percent
        self.scale = percent / 100.0
        self.ww = max(1, int(round(self.base_w * self.scale)))
        self.wh = max(1, int(round(self.base_h * self.scale)))
        self.width = self.ww
        self.height = self.wh

        new_x = old_right - self.ww
        new_y = old_bottom - self.wh

        self._ensure_surface()
        self._user32.SetWindowPos(
            self.hwnd,
            None,
            int(new_x),
            int(new_y),
            int(self.ww),
            int(self.wh),
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        self._render_frame()

    def _on_menu_command(self, cmd: int) -> None:
        if cmd == MENU_IDLE and hasattr(self.scene, "switch_idle"):
            self.scene.switch_idle()
        elif cmd == MENU_TRYPLAY:
            self._request_try_play()
        elif cmd == MENU_UNDO:
            self._request_undo()
        elif cmd == MENU_OPEN_RECYCLE:
            self._request_open_recycle()
        elif cmd == MENU_RELOAD:
            self._request_reload()
        elif cmd == MENU_SIZE_80:
            self.set_scale_percent(80)
        elif cmd == MENU_SIZE_100:
            self.set_scale_percent(100)
        elif cmd == MENU_SIZE_125:
            self.set_scale_percent(125)
        elif cmd == MENU_EXIT:
            self._request_exit()

    def _show_context_menu(self) -> None:
        if not self.hwnd:
            return
        menu = self._user32.CreatePopupMenu()
        if not menu:
            return

        try:
            fps_text = f"⚡ 当前实时帧率: {self.measured_fps:.1f} FPS"
            self._user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, fps_text)
            self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            if hasattr(self.scene, "switch_idle"):
                self._user32.AppendMenuW(menu, MF_STRING, MENU_IDLE, "手动切换当前常态")
            self._user32.AppendMenuW(menu, MF_STRING, MENU_TRYPLAY, "🎬 试播名场面动作 (不删文件)")
            self._user32.AppendMenuW(menu, MF_STRING, MENU_UNDO, "↩️ 从回收站捡回")
            self._user32.AppendMenuW(menu, MF_STRING, MENU_OPEN_RECYCLE, "🗑️ 打开系统回收站")
            self._user32.AppendMenuW(menu, MF_STRING, MENU_RELOAD, "🔄 热重载最新贴图")
            self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            size_flags_80 = MF_STRING | (MF_CHECKED if self.scale_percent == 80 else 0)
            size_flags_100 = MF_STRING | (MF_CHECKED if self.scale_percent == 100 else 0)
            size_flags_125 = MF_STRING | (MF_CHECKED if self.scale_percent == 125 else 0)
            self._user32.AppendMenuW(menu, size_flags_80, MENU_SIZE_80, "📏 尺寸 80%")
            self._user32.AppendMenuW(menu, size_flags_100, MENU_SIZE_100, "📏 尺寸 100%")
            self._user32.AppendMenuW(menu, size_flags_125, MENU_SIZE_125, "📏 尺寸 125%")
            self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            self._user32.AppendMenuW(menu, MF_STRING, MENU_EXIT, "❌ 退出王甜心桌宠")

            pt = POINT()
            self._user32.GetCursorPos(ctypes.byref(pt))
            self._user32.SetForegroundWindow(self.hwnd)

            cmd = self._user32.TrackPopupMenu(
                menu,
                TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY,
                int(pt.x),
                int(pt.y),
                0,
                self.hwnd,
                None,
            )
            self._user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
            if cmd:
                self._on_menu_command(int(cmd))
        finally:
            self._user32.DestroyMenu(menu)

    def _on_drop_files(self, wparam: int) -> None:
        hdrop = ctypes.c_void_p(int(wparam))
        paths: list[str] = []
        try:
            count = int(self._shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0))
            for i in range(count):
                length = int(self._shell32.DragQueryFileW(hdrop, i, None, 0))
                if length <= 0:
                    continue
                buf = ctypes.create_unicode_buffer(length + 1)
                self._shell32.DragQueryFileW(hdrop, i, buf, length + 1)
                if buf.value:
                    paths.append(buf.value)
        finally:
            try:
                self._shell32.DragFinish(hdrop)
            except Exception:
                pass

        if paths:
            self._trigger_meme(paths, True)

    def _on_lbutton_down(self) -> None:
        if not self.hwnd:
            return
        rect = RECT()
        if not self._user32.GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return
        pt = POINT()
        if not self._user32.GetCursorPos(ctypes.byref(pt)):
            return
        self._drag_offset_x = int(pt.x) - int(rect.left)
        self._drag_offset_y = int(pt.y) - int(rect.top)
        self._dragging = True
        self._user32.SetCapture(self.hwnd)

    def _on_mouse_move(self) -> None:
        if not self._dragging or not self.hwnd:
            return
        pt = POINT()
        if not self._user32.GetCursorPos(ctypes.byref(pt)):
            return
        new_x = int(pt.x) - self._drag_offset_x
        new_y = int(pt.y) - self._drag_offset_y
        self._user32.SetWindowPos(
            self.hwnd,
            None,
            new_x,
            new_y,
            0,
            0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        )

    def _on_lbutton_up(self) -> None:
        if self._dragging:
            self._dragging = False
            try:
                self._user32.ReleaseCapture()
            except Exception:
                pass

    def _on_double_click(self) -> None:
        self._dragging = False
        try:
            self._user32.ReleaseCapture()
        except Exception:
            pass
        self._request_try_play()

    def _window_proc(
        self,
        hwnd: int,
        msg: int,
        wparam: int,
        lparam: int,
    ) -> int:
        try:
            if msg == WM_NCCREATE:
                if self.hwnd is None:
                    self.hwnd = int(hwnd) if hwnd else None
                return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))

            if msg == WM_CREATE:
                return 0

            if msg == WM_PACED_FRAME:
                self._tick_pending.clear()
                self._on_timer()
                return 0

            if msg == WM_TIMER:
                if int(wparam) == TIMER_ID:
                    self._on_timer()
                    return 0
                return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))

            if msg == WM_PAINT:
                self._user32.ValidateRect(hwnd, None)
                return 0

            if msg == WM_ERASEBKGND:
                return 1

            if msg == WM_DROPFILES:
                self._on_drop_files(int(wparam))
                return 0

            if msg == WM_LBUTTONDOWN:
                self._on_lbutton_down()
                return 0

            if msg == WM_MOUSEMOVE:
                self._on_mouse_move()
                return 0

            if msg == WM_LBUTTONUP:
                self._on_lbutton_up()
                return 0

            if msg == WM_LBUTTONDBLCLK:
                self._on_double_click()
                return 0

            if msg == WM_CAPTURECHANGED:
                self._dragging = False
                return 0

            if msg == WM_RBUTTONUP:
                self._show_context_menu()
                return 0

            if msg == WM_COMMAND:
                self._on_menu_command(int(wparam) & 0xFFFF)
                return 0

            if msg == WM_CLOSE:
                self._user32.DestroyWindow(hwnd)
                return 0

            if msg == WM_DESTROY:
                self._on_wm_destroy()
                return 0

            if msg == WM_NCDESTROY:
                self.hwnd = None
                return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))

            return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))
        except Exception:
            traceback.print_exc()
            try:
                return int(self._user32.DefWindowProcW(hwnd, msg, wparam, lparam))
            except Exception:
                return 0

    def _cleanup_resources(self) -> None:
        self._clock_stop.set()
        if self.hwnd:
            try:
                self._user32.KillTimer(self.hwnd, TIMER_ID)
            except Exception:
                pass
            try:
                self._shell32.DragAcceptFiles(self.hwnd, False)
            except Exception:
                pass
        self._timer_id = 0

        self._destroy_surface()

        if self._screen_dc:
            try:
                self._user32.ReleaseDC(None, self._screen_dc)
            except Exception:
                pass
            self._screen_dc = None

        self._time_end()

    def _on_wm_destroy(self) -> None:
        if self._destroyed:
            return
        self._destroyed = True
        self._cleanup_resources()
        if callable(self.on_exit_callback):
            try:
                self.on_exit_callback()
            except Exception:
                traceback.print_exc()
        self._user32.PostQuitMessage(0)

    def _shutdown(self) -> None:
        if self.hwnd:
            try:
                self._user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
        self._cleanup_resources()
        self._unregister_class()

    def close(self) -> None:
        self._shutdown()

    destroy = close

    def trigger_demo(self) -> None:
        self._request_try_play()

    def trigger_meme(self, paths: list[str] | None = None, real_delete: bool = False) -> None:
        self._trigger_meme(list(paths or []), bool(real_delete))

    def run(self) -> None:
        if not self.hwnd:
            self.create()
        msg = MSG()
        try:
            while True:
                ret = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == -1:
                    raise OSError(f"GetMessageW failed: {int(self._kernel32.GetLastError())}")
                if ret == 0:
                    break
                self._user32.TranslateMessage(ctypes.byref(msg))
                self._user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._shutdown()

    create_window = create
    show = create
    start = run
    message_loop = run
    run_loop = run