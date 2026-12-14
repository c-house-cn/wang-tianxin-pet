# -*- coding: utf-8 -*-
"""
Safe Windows Recycle Bin Deletion + 1-Click Undo/Restore + Funny Doodle File Card Renderer.
Uses Win32 SHFileOperationW (FO_DELETE + FOF_ALLOWUNDO) so dropped files go safely into the
real Windows Recycle Bin and can be restored with 1 click from the right-click menu!
"""
import os
import time
import ctypes
from ctypes import wintypes
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

shell32 = ctypes.windll.shell32

FO_DELETE = 0x0003
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


EXT_COLORS = {
    ".pdf": ("#EF4444", "PDF"),
    ".doc": ("#2563EB", "DOC"),
    ".docx": ("#2563EB", "DOCX"),
    ".xls": ("#16A34A", "XLS"),
    ".xlsx": ("#16A34A", "XLSX"),
    ".csv": ("#16A34A", "CSV"),
    ".ppt": ("#EA580C", "PPT"),
    ".pptx": ("#EA580C", "PPTX"),
    ".txt": ("#D97706", "TXT"),
    ".md": ("#4F46E5", "MD"),
    ".zip": ("#92400E", "ZIP"),
    ".rar": ("#92400E", "RAR"),
    ".7z": ("#92400E", "7Z"),
    ".png": ("#9333EA", "PNG"),
    ".jpg": ("#9333EA", "JPG"),
    ".jpeg": ("#9333EA", "JPG"),
    ".gif": ("#9333EA", "GIF"),
    ".mp4": ("#E11D48", "MP4"),
    ".mov": ("#E11D48", "MOV"),
    ".mp3": ("#0891B2", "MP3"),
    ".wav": ("#0891B2", "WAV"),
}


def send_to_recycle_bin(paths: list[str]) -> list[str]:
    """Safely sends files/folders to the real Windows Recycle Bin (FOF_ALLOWUNDO). Returns succeeded paths."""
    valid = [os.path.abspath(p) for p in paths if os.path.exists(p)]
    if not valid:
        return []
    # SHFileOperationW requires double-null-terminated string list
    double_null_from = "\0".join(valid) + "\0\0"
    buf = ctypes.create_unicode_buffer(double_null_from, len(double_null_from))
    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = ctypes.cast(buf, wintypes.LPCWSTR)
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    rc = shell32.SHFileOperationW(ctypes.byref(op))
    if rc == 0 and not op.fAnyOperationsAborted:
        return valid
    return [p for p in valid if not os.path.exists(p)]


def restore_from_recycle_bin(original_paths: list[str]) -> int:
    """
    Pure-Python instant Windows $Recycle.Bin ($I/$R pair) restorer (< 5ms, zero PowerShell encoding issues!).
    Scans `<Drive>:\\$Recycle.Bin\\<SID>\\$I*` headers (Vista/Win10/Win11 Version 2 format) for exact original path match,
    moves the `$R*` payload back to `orig_p`, and deletes the `$I*` metadata file!
    """
    import struct
    import shutil
    restored = 0
    for orig in original_paths:
        orig_p = Path(os.path.abspath(orig))
        drive_root = Path(orig_p.drive + "\\") / "$Recycle.Bin"
        if not drive_root.exists():
            continue
        candidates = []
        target_norm = os.path.normcase(str(orig_p))
        for sid_dir in drive_root.iterdir():
            try:
                if not sid_dir.is_dir():
                    continue
                for meta_f in sid_dir.glob("$I*"):
                    raw = meta_f.read_bytes()
                    if len(raw) < 28:
                        continue
                    ver = struct.unpack_from("<Q", raw, 0)[0]
                    if ver == 2:
                        path_len = struct.unpack_from("<I", raw, 24)[0]
                        rec_path = raw[28:28 + path_len * 2].decode("utf-16le", errors="ignore").rstrip("\x00")
                    else:
                        rec_path = raw[24:544].decode("utf-16le", errors="ignore").rstrip("\x00")
                    if os.path.normcase(rec_path) == target_norm:
                        data_f = sid_dir / ("$R" + meta_f.name[2:])
                        if data_f.exists():
                            del_ts = struct.unpack_from("<Q", raw, 16)[0]
                            candidates.append((del_ts, meta_f, data_f))
            except PermissionError:
                continue
            except Exception:
                continue
        if candidates:
            candidates.sort(key=lambda x: x[0])
            _, meta_f, data_f = candidates[-1]
            orig_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(data_f), str(orig_p))
            try:
                meta_f.unlink()
            except Exception:
                pass
            if orig_p.exists():
                restored += 1
    return restored


def render_doodle_file_card(filepath: str, count: int = 1) -> Image.Image:
    """
    Draws a hilarious hand-drawn doodle crumpled document card (148x168 RGBA)
    with thick wobbly ink outline, folded corner, extension badge, and real filename!
    """
    p = Path(filepath)
    ext = p.suffix.lower()
    badge_hex, badge_txt = EXT_COLORS.get(ext, ("#475569", (ext[1:].upper()[:4] if ext else "FILE")))
    if p.is_dir():
        badge_hex, badge_txt = ("#F59E0B", "文件夹")

    w, h = 156, 172
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    # Hand-drawn slightly skewed paper polygon + folded dog-ear corner
    paper_pts = [(22, 14), (110, 11), (136, 37), (139, 152), (18, 156)]
    shadow_pts = [(x + 4, y + 5) for x, y in paper_pts]
    d.polygon(shadow_pts, fill=(0, 0, 0, 72))
    d.polygon(paper_pts, fill=(255, 252, 240, 255), outline=(24, 20, 18, 255), width=4)

    # Dog-ear fold triangle
    fold_pts = [(110, 11), (111, 38), (136, 37)]
    d.polygon(fold_pts, fill=(228, 220, 198, 255), outline=(24, 20, 18, 255), width=3)

    # Extension color badge pill
    d.rounded_rectangle([28, 26, 98, 56], radius=8, fill=badge_hex, outline=(24, 20, 18, 255), width=3)

    font_p = r"C:\Windows\Fonts\msyhbd.ttc"
    if not os.path.exists(font_p):
        font_p = r"C:\Windows\Fonts\msyh.ttc"
    f_ext = ImageFont.truetype(font_p, 17)
    f_name = ImageFont.truetype(font_p, 15)

    eb = d.textbbox((0, 0), badge_txt, font=f_ext)
    d.text((63 - (eb[2] - eb[0]) // 2, 30), badge_txt, font=f_ext, fill=(255, 255, 255, 255))

    # Doodle squiggle text lines
    d.line([(32, 68), (122, 66)], fill=(160, 150, 135, 255), width=3)
    d.line([(32, 80), (112, 81)], fill=(160, 150, 135, 255), width=3)

    # Real filename (2 lines max)
    disp = p.name
    line1 = disp[:7]
    line2 = (disp[7:13] + "…") if len(disp) > 14 else disp[7:14]
    d.text((28, 94), line1, font=f_name, fill=(25, 22, 20, 255))
    if line2:
        d.text((28, 114), line2, font=f_name, fill=(25, 22, 20, 255))

    if count > 1:
        tag = f"×{count}"
        d.ellipse([104, 2, 148, 42], fill="#EF4444", outline=(20, 20, 20, 255), width=3)
        tb = d.textbbox((0, 0), tag, font=f_ext)
        d.text((126 - (tb[2] - tb[0]) // 2, 11), tag, font=f_ext, fill=(255, 255, 255, 255))

    return im
