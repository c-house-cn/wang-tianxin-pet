"""Capture the actual Windows Shell icon before the item enters the recycle bin."""
import ctypes as ct
from ctypes import wintypes as w
import os
import numpy as np
import cv2


class Info(ct.Structure):
    _fields_ = [('icon', w.HICON), ('index', ct.c_int), ('attributes', w.DWORD),
                ('display', w.WCHAR * 260), ('type', w.WCHAR * 80)]


class Header(ct.Structure):
    _fields_ = [('size', w.DWORD), ('width', w.LONG), ('height', w.LONG),
                ('planes', w.WORD), ('bits', w.WORD), ('compression', w.DWORD),
                ('image_size', w.DWORD), ('x', w.LONG), ('y', w.LONG),
                ('used', w.DWORD), ('important', w.DWORD)]


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, args
    return fn


# Private bindings avoid modifying the engine's ctypes prototypes.
gdi = ct.WinDLL('gdi32')
user = ct.WinDLL('user32')
shell = ct.WinDLL('shell32')
ole = ct.WinDLL('ole32')
get_info = api(shell, 'SHGetFileInfoW', ct.c_size_t, w.LPCWSTR, w.DWORD,
               ct.POINTER(Info), w.UINT, w.UINT)
new_dc = api(gdi, 'CreateCompatibleDC', w.HDC, w.HDC)
new_bitmap = api(gdi, 'CreateDIBSection', w.HBITMAP, w.HDC, ct.POINTER(Header), w.UINT,
                 ct.POINTER(ct.c_void_p), w.HANDLE, w.DWORD)
select = api(gdi, 'SelectObject', w.HANDLE, w.HDC, w.HANDLE)
draw = api(user, 'DrawIconEx', w.BOOL, w.HDC, ct.c_int, ct.c_int, w.HICON,
           ct.c_int, ct.c_int, w.UINT, w.HBRUSH, w.UINT)
dispose_icon = api(user, 'DestroyIcon', w.BOOL, w.HICON)
dispose_bitmap = api(gdi, 'DeleteObject', w.BOOL, w.HANDLE)
dispose_dc = api(gdi, 'DeleteDC', w.BOOL, w.HDC)


def shell_icon(path, size=64):
    """Use the item's full path, including custom folder and shortcut icons."""
    info, bits = Info(), ct.c_void_p()
    dc = bitmap = old = None
    init = ole.CoInitialize(None)
    try:
        if not get_info(os.path.abspath(path), 0, ct.byref(info), ct.sizeof(info), 0x100 | 0x20):
            return None
        dc = new_dc(None)
        if not dc:
            return None
        header = Header(ct.sizeof(Header), size, -size, 1, 32)
        bitmap = new_bitmap(dc, ct.byref(header), 0, ct.byref(bits), None, 0)
        if not bitmap or not bits.value:
            return None
        old = select(dc, bitmap)
        if not old:
            return None
        data = (ct.c_ubyte * (size * size * 4)).from_address(bits.value)
        pixels = np.ctypeslib.as_array(data).reshape(size, size, 4)
        layers = []
        # Black/white passes also support legacy masked icons with no alpha.
        for bg in (0, 255):
            pixels[:] = bg
            if not draw(dc, 0, 0, info.icon, size, size, 0, None, 3):
                return None
            gdi.GdiFlush()
            layers.append(pixels[:, :, 2::-1].astype(np.int16))
        black, white = layers
        alpha = np.clip(255 - (white - black).max(2), 0, 255)
        rgba = np.zeros_like(pixels)
        rgba[:, :, :3] = np.clip(black.astype(np.float32) * 255 / np.maximum(1, alpha[:, :, None]), 0, 255)
        rgba[:, :, 3] = np.where(alpha >= 80, 255, 0)
        x, y, width, height = cv2.boundingRect(cv2.extractChannel(rgba, 3))
        if width and height:
            return rgba[y:y+height, x:x+width].copy()
    finally:
        if old:
            select(dc, old)
        if bitmap:
            dispose_bitmap(bitmap)
        if dc:
            dispose_dc(dc)
        if info.icon:
            dispose_icon(info.icon)
        if init in (0, 1):
            ole.CoUninitialize()


def file_icons(paths):
    icons = []
    for path in paths[:3]:
        try:
            icon = shell_icon(path)
        except (OSError, ValueError):
            continue
        if icon is not None:
            icons.append(icon)
    return tuple(icons)
