# -*- coding: utf-8 -*-
"""
Native Win32 Real System File / Folder High-DPI RGBA Icon Extractor (`SHGetFileInfoW` + `SHGetImageList` Jumbo/ExtraLarge).
Replaces the old preset doodle document card (`render_doodle_file_card`):
When the user drags ANY file/folder (.docx, .pdf, .zip, .exe, .lnk, .png, folder, etc.) onto Wang Tianxin,
this extracts the file's ACTUAL Windows icon as a crisp 32-bit RGBA `numpy.ndarray` (e.g. 88x88 or 96x96, zero text!)
so Wang Tianxin holds the real file icon in his hand and slaps/yeets it flying out when smashing the curtain!
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

import cv2
import numpy as np

shell32 = ctypes.windll.shell32
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

SHGFI_ICON = 0x000000100
SHGFI_LARGEICON = 0x000000000
SHGFI_SYSICONINDEX = 0x000004000
SHGFI_USEFILEATTRIBUTES = 0x000000010

FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_ATTRIBUTE_DIRECTORY = 0x00000010

SHIL_EXTRALARGE = 0x02  # 48x48
SHIL_JUMBO = 0x04       # 256x256
ILD_TRANSPARENT = 0x00000001
DI_NORMAL = 0x0003
DIB_RGB_COLORS = 0


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


IID_IImageList = GUID(
    0x46EB5926,
    0x582E,
    0x4017,
    (ctypes.c_ubyte * 8)(0x9F, 0xDF, 0xE8, 0x99, 0x8D, 0xAA, 0x09, 0x50),
)


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [
        ("hIcon", wintypes.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", wintypes.DWORD),
        ("szDisplayName", wintypes.WCHAR * 260),
        ("szTypeName", wintypes.WCHAR * 80),
    ]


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


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", wintypes.LPVOID),
    ]


shell32.SHGetFileInfoW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(SHFILEINFOW),
    wintypes.UINT,
    wintypes.UINT,
]
shell32.SHGetFileInfoW.restype = ctypes.c_size_t
shell32.SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
shell32.SHGetImageList.restype = ctypes.c_long

user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
user32.GetIconInfo.restype = wintypes.BOOL
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.DrawIconEx.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
    ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT,
]
user32.DrawIconEx.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID]
gdi32.GetObjectW.restype = ctypes.c_int


def _get_hicon_from_imagelist(sys_icon_index: int, shil_flag: int) -> int | None:
    img_list_ptr = ctypes.c_void_p()
    hr = shell32.SHGetImageList(shil_flag, ctypes.byref(IID_IImageList), ctypes.byref(img_list_ptr))
    if hr != 0 or not img_list_ptr.value:
        return None
    # IImageList vtable: 0 QueryInterface, 1 AddRef, 2 Release, ..., 10 GetIcon(this, int i, UINT flags, HICON* picon)
    vtable_ptr = ctypes.cast(img_list_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    get_icon_fn_type = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_void_p, ctypes.c_int, wintypes.UINT, ctypes.POINTER(wintypes.HICON)
    )
    release_fn_type = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    get_icon_fn = get_icon_fn_type(vtable_ptr[10])
    release_fn = release_fn_type(vtable_ptr[2])
    hicon = wintypes.HICON()
    try:
        hr2 = get_icon_fn(img_list_ptr.value, int(sys_icon_index), ILD_TRANSPARENT, ctypes.byref(hicon))
        if hr2 == 0 and hicon.value:
            return int(hicon.value)
        return None
    finally:
        release_fn(img_list_ptr.value)


def _hicon_to_rgba(hicon: int) -> np.ndarray | None:
    ii = ICONINFO()
    w, h = 256, 256
    if user32.GetIconInfo(wintypes.HICON(hicon), ctypes.byref(ii)):
        bmp = BITMAP()
        if ii.hbmColor and gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(BITMAP), ctypes.byref(bmp)):
            w = max(16, int(bmp.bmWidth))
            h = max(16, int(bmp.bmHeight))
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)

    hdc = gdi32.CreateCompatibleDC(None)
    if not hdc:
        return None
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0

    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not hbmp or not bits.value:
        gdi32.DeleteDC(hdc)
        return None

    old = gdi32.SelectObject(hdc, hbmp)
    try:
        total = w * h * 4
        ctypes.memset(bits.value, 0, total)
        ok = user32.DrawIconEx(hdc, 0, 0, wintypes.HICON(hicon), w, h, 0, None, DI_NORMAL)
        if not ok:
            return None
        buf = (ctypes.c_ubyte * total).from_address(int(bits.value))
        bgra = np.ctypeslib.as_array(buf).reshape((h, w, 4)).copy()
    finally:
        gdi32.SelectObject(hdc, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc)

    # Convert premultiplied/straight BGRA from DrawIconEx into clean RGBA
    rgba = np.empty_like(bgra)
    rgba[..., 0] = bgra[..., 2]
    rgba[..., 1] = bgra[..., 1]
    rgba[..., 2] = bgra[..., 0]
    rgba[..., 3] = bgra[..., 3]

    # Fallback if legacy 24-bit icon left alpha==0 where RGB!=0
    if int(rgba[..., 3].max()) == 0 and int(rgba[..., :3].max()) > 0:
        nz = np.any(rgba[..., :3] > 0, axis=2)
        rgba[nz, 3] = 255
    return rgba


def extract_real_file_icon_rgba(filepath: str | Path, target_size: int = 88) -> np.ndarray:
    """
    Extracts the real Windows desktop icon for `filepath` (existing file, folder, or extension fallback)
    as a crisp `(target_size, target_size, 4)` RGBA `uint8` array with zero text labels.
    """
    p_str = str(filepath)
    exists = os.path.exists(p_str)
    is_dir = os.path.isdir(p_str) if exists else p_str.endswith(("\\", "/"))

    sfi = SHFILEINFOW()
    flags = SHGFI_SYSICONINDEX
    attrs = FILE_ATTRIBUTE_DIRECTORY if is_dir else FILE_ATTRIBUTE_NORMAL
    if not exists:
        flags |= SHGFI_USEFILEATTRIBUTES

    rgba = None
    rc = shell32.SHGetFileInfoW(p_str, attrs, ctypes.byref(sfi), ctypes.sizeof(SHFILEINFOW), flags)
    if rc:
        for shil in (SHIL_JUMBO, SHIL_EXTRALARGE):
            hicon = _get_hicon_from_imagelist(int(sfi.iIcon), shil)
            if hicon:
                try:
                    cand = _hicon_to_rgba(hicon)
                    if cand is not None and int(cand[..., 3].max()) > 0:
                        rgba = cand
                        break
                finally:
                    user32.DestroyIcon(wintypes.HICON(hicon))

    if rgba is None:
        sfi2 = SHFILEINFOW()
        f2 = SHGFI_ICON | SHGFI_LARGEICON | (0 if exists else SHGFI_USEFILEATTRIBUTES)
        if shell32.SHGetFileInfoW(p_str, attrs, ctypes.byref(sfi2), ctypes.sizeof(SHFILEINFOW), f2) and sfi2.hIcon:
            try:
                rgba = _hicon_to_rgba(int(sfi2.hIcon))
            finally:
                user32.DestroyIcon(sfi2.hIcon)

    if rgba is None or int(rgba[..., 3].max()) == 0:
        rgba = np.zeros((target_size, target_size, 4), dtype=np.uint8)
        cv2.rectangle(rgba, (14, 10), (target_size - 14, target_size - 10), (245, 246, 250, 255), -1)
        cv2.rectangle(rgba, (14, 10), (target_size - 14, target_size - 10), (40, 44, 52, 255), 3)
        return rgba

    # Crop tight non-zero alpha bounding box (Jumbo 256x256 sometimes puts 48x48 in top-left if app lacks 256px icon)
    a = np.ascontiguousarray(rgba[..., 3])
    bx, by, bw, bh = cv2.boundingRect(a)
    if bw > 4 and bh > 4:
        rgba = rgba[by : by + bh, bx : bx + bw]

    h, w = rgba.shape[:2]
    sc = (target_size - 6) / float(max(w, h, 1))
    nw = max(8, int(round(w * sc)))
    nh = max(8, int(round(h * sc)))
    interp = cv2.INTER_AREA if sc < 1.0 else cv2.INTER_LINEAR

    af = rgba[..., 3].astype(np.float32) * (1.0 / 255.0)
    pm = rgba[..., :3].astype(np.float32) * af[..., None]
    na = cv2.resize(af, (nw, nh), interpolation=interp)
    npm = cv2.resize(pm, (nw, nh), interpolation=interp)
    rgb = np.zeros_like(npm)
    valid = na > 1e-4
    rgb[valid] = npm[valid] / na[valid, None]

    out = np.zeros((target_size, target_size, 4), dtype=np.uint8)
    ox = (target_size - nw) // 2
    oy = (target_size - nh) // 2
    out[oy : oy + nh, ox : ox + nw, :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    out[oy : oy + nh, ox : ox + nw, 3] = np.clip(na * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return out


if __name__ == "__main__":
    samples = [
        r"C:\Windows\explorer.exe",
        "demo.docx",
        "demo.zip",
        r"F:\1女装号\豆包拉新\09_王甜心名场面悬浮删文件互动桌宠",
    ]
    for s in samples:
        ic = extract_real_file_icon_rgba(s, 88)
        nz = int(np.count_nonzero(ic[..., 3] > 16))
        print(f"ICON_OK: {s} -> shape={ic.shape}, opaque_px={nz}")
        assert nz > 200, f"Empty icon for {s}"
