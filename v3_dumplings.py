# -*- coding: utf-8 -*-
"""
Native High-DPI 128x128 Layered Red-Oil Dumpling (`红油饺子`) Windows Pool.
- Drops straight down from the top of the screen (zero swaying, zero desktop-icon collision)
  and perches directly on top of the bottom Windows Taskbar (`work_area.bottom`).
- Auto-disappears cleanly after 15.0 seconds (`LIFETIME = 15.0`).
- Smooth 8-bit anti-aliased premultiplied BGRA (zero 1-bit jagged edges, zero per-frame warpAffine blur).
- Dragging a dumpling onto Wang Tianxin feeds him and triggers the "特别好吃" meme animation!
"""
from __future__ import annotations

import ctypes as c
import math
import random
import time
from dataclasses import dataclass

import cv2
import numpy as np

import win32_highfps_engine as w
from desktop_icon_hitboxes import get_work_area

N = 128
HALF = N // 2
COUNT = 5
LIFETIME = 15.0
FADE_DUR = 0.40
REST_POSE = 4  # dumpling_05_perched_oil
DRAG_POSE = 5  # dumpling_06_drag_chopsticks


@dataclass(slots=True)
class Piece:
    hwnd: int
    state: str = "free"
    since: float = 0.0
    spawned_at: float = 0.0
    x: float = 0.0
    feet: float = 0.0
    start_y: float = 0.0
    start_x: float = 0.0
    target: float = 0.0
    left: int = 0
    top: int = 0
    pose: int = 0
    draws: int = 0
    alpha: int = 255


def _rgba_to_premult_bgra_canvas(rgba: np.ndarray, canvas_sz: int = N) -> tuple[np.ndarray, int]:
    """Places a crisp RGBA dumpling sprite centered horizontally and bottom-aligned in `canvas_sz x canvas_sz` premultiplied BGRA."""
    a = np.ascontiguousarray(rgba[..., 3])
    bx, by, bw, bh = cv2.boundingRect(a)
    if bw <= 0 or bh <= 0:
        return np.zeros((canvas_sz, canvas_sz, 4), dtype=np.uint8), canvas_sz // 2
    crop = rgba[by : by + bh, bx : bx + bw]
    ch, cw = crop.shape[:2]

    max_dim = canvas_sz - 10
    if ch > max_dim or cw > max_dim:
        sc = max_dim / float(max(ch, cw))
        nw = max(8, int(round(cw * sc)))
        nh = max(8, int(round(ch * sc)))
        af = crop[..., 3].astype(np.float32) * (1.0 / 255.0)
        pm = crop[..., :3].astype(np.float32) * af[..., None]
        na = cv2.resize(af, (nw, nh), interpolation=cv2.INTER_AREA)
        npm = cv2.resize(pm, (nw, nh), interpolation=cv2.INTER_AREA)
        rgb = np.zeros_like(npm)
        valid = na > 1e-4
        rgb[valid] = npm[valid] / na[valid, None]
        crop = np.zeros((nh, nw, 4), dtype=np.uint8)
        crop[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
        crop[..., 3] = np.clip(na * 255.0 + 0.5, 0, 255).astype(np.uint8)
        ch, cw = nh, nw

    # Convert straight RGBA -> premultiplied BGRA for crisp UpdateLayeredWindow anti-aliased edges
    alpha_u16 = crop[..., 3].astype(np.uint16)
    pm_bgra = np.zeros((ch, cw, 4), dtype=np.uint8)
    pm_bgra[..., 0] = ((crop[..., 2].astype(np.uint16) * alpha_u16 + 127) // 255).astype(np.uint8)
    pm_bgra[..., 1] = ((crop[..., 1].astype(np.uint16) * alpha_u16 + 127) // 255).astype(np.uint8)
    pm_bgra[..., 2] = ((crop[..., 0].astype(np.uint16) * alpha_u16 + 127) // 255).astype(np.uint8)
    pm_bgra[..., 3] = crop[..., 3]

    out = np.zeros((canvas_sz, canvas_sz, 4), dtype=np.uint8)
    ox = (canvas_sz - cw) // 2
    # Bottom of dumpling sits right at `canvas_sz - 2` so `top = round(feet - (canvas_sz - 2))` flush-mounts on Taskbar!
    foot_row = canvas_sz - 2
    oy = max(0, foot_row - ch)
    out[oy : oy + ch, ox : ox + cw] = pm_bgra
    return out, foot_row


class Dumplings:
    def __init__(self, window, seed=None):
        self.window = window
        self.scene = window.scene
        self.u, self.g, self.k = window._user32, window._gdi32, window._kernel32
        self.rng = random.Random(seed)
        self.slots: dict[int, Piece] = {}
        self.held: Piece | None = None
        self.wake = math.inf
        self.callback = w.WNDPROC(self._proc)
        self.name = f"WTX_DumplingsHD_{id(self):x}"
        self.hinst = window._hinst

        wc = w.WNDCLASSW()
        wc.hInstance = self.hinst
        wc.lpfnWndProc = self.callback
        wc.hCursor = self.u.LoadCursorW(None, c.c_void_p(w.IDC_ARROW))
        wc.lpszClassName = self.name
        if not self.u.RegisterClassW(c.byref(wc)):
            raise c.WinError()

        self.dc = self.g.CreateCompatibleDC(None)
        self.old = self.bitmap = None
        self.on_paint = None
        self.frames: list[np.ndarray] = []
        self.foot_row = N - 2
        self.pixel_bytes = 0

        try:
            info = w.BITMAPINFO()
            hdr = info.bmiHeader
            hdr.biSize = c.sizeof(w.BITMAPINFOHEADER)
            hdr.biWidth, hdr.biHeight = N, -N
            hdr.biPlanes, hdr.biBitCount = 1, 32
            bits = c.c_void_p()
            self.bitmap = self.g.CreateDIBSection(self.dc, c.byref(info), 0, c.byref(bits), None, 0)
            if not self.bitmap or not bits.value:
                raise c.WinError()
            self.old = self.g.SelectObject(self.dc, self.bitmap)
            self.surface = np.ctypeslib.as_array((c.c_ubyte * (N * N * 4)).from_address(bits.value)).reshape(N, N, 4)
            self.prepare()
            style = w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | 0x08000000
            for _ in range(COUNT):
                hwnd = self.u.CreateWindowExW(style, self.name, "", w.WS_POPUP, 0, 0, N, N, None, None, self.hinst, None)
                if not hwnd:
                    raise c.WinError()
                self.slots[int(hwnd)] = Piece(int(hwnd))
        except Exception:
            self.close()
            raise

    def prepare(self):
        self.frames = []
        for im in self.scene.assets.groups[8]:
            # Convert RGBA -> crisp 128x128 premultiplied BGRA (zero per-frame warpAffine needed!)
            if im.shape[2] == 4:
                pm_tile, f_row = _rgba_to_premult_bgra_canvas(im, N)
                self.frames.append(pm_tile)
                self.foot_row = f_row
        self.pixel_bytes = self.surface.nbytes + sum(im.nbytes for im in self.frames)

    def _proc(self, h, msg, wp, lp):
        p = self.slots.get(int(h))
        if p is not None:
            if msg in (w.WM_LBUTTONDOWN, w.WM_MOUSEMOVE, w.WM_LBUTTONUP):
                pt = w.POINT()
                if not self.u.GetCursorPos(c.byref(pt)):
                    return 0
                if msg == w.WM_LBUTTONDOWN:
                    self.u.SetCapture(h)
                    self.pick(p, pt.x, pt.y)
                elif self.held is p and msg == w.WM_MOUSEMOVE:
                    self.move(p, pt.x, pt.y)
                elif self.held is p and msg == w.WM_LBUTTONUP:
                    self.release(p, pt.x, pt.y)
                    self.u.ReleaseCapture()
                return 0
            if msg == w.WM_CAPTURECHANGED and self.held is p:
                self.held = None
                self.fall(p, p.x, p.feet, time.perf_counter())
                return 0
            if msg == w.WM_CLOSE:
                self.hide(p)
                return 0
        return self.u.DefWindowProcW(h, msg, wp, lp)

    def show(self, p: Piece, index: int, alpha: int = 255):
        alpha = max(0, min(255, int(alpha)))
        tile = self.frames[index]
        self.g.GdiFlush()
        np.copyto(self.surface, tile)
        p.left = int(round(p.x - HALF))
        p.top = int(round(p.feet - self.foot_row))
        p.pose = index
        p.alpha = alpha

        blend = w.BLENDFUNCTION(0, 0, alpha, 1)
        pt = w.POINT(p.left, p.top)
        sz = w.SIZE(N, N)
        src_pt = w.POINT(0, 0)
        if not self.u.UpdateLayeredWindow(
            p.hwnd, None, c.byref(pt), c.byref(sz),
            self.dc, c.byref(src_pt), 0, c.byref(blend), w.ULW_ALPHA
        ):
            raise c.WinError()
        if not self.u.IsWindowVisible(p.hwnd):
            self.u.ShowWindow(p.hwnd, w.SW_SHOWNOACTIVATE)
        p.draws += 1
        if self.on_paint:
            self.on_paint(p, self.surface)

    def hide(self, p: Piece):
        self.u.ShowWindow(p.hwnd, 0)
        p.state = "free"
        if self.held is p:
            self.held = None
        if self.on_paint:
            self.on_paint(p, None)

    def available(self) -> Piece:
        eligible = [p for p in self.slots.values() if p is not self.held]
        return min(eligible, key=lambda p: (p.state != "free", p.since))

    def spawn(self, now: float | None = None, count: int | None = None):
        now = time.perf_counter() if now is None else now
        left, top, right, bottom = get_work_area()
        # Spawn 1 crisp red-oil dumpling dropping straight down to the Windows Taskbar top edge
        n_spawn = count if count is not None else 1
        for _ in range(n_spawn):
            p = self.available()
            # Choose a clean X spread across the desktop (avoiding stacking directly on top of another resting dumpling)
            x = self.rng.uniform(left + 90, right - 90)
            for _try in range(12):
                cand = self.rng.uniform(left + 90, right - 90)
                if all(q is p or q.state == "free" or abs(q.x - cand) > 120 for q in self.slots.values()):
                    x = cand
                    break
            p.spawned_at = now
            self.fall(p, x, float(top - 4), now, target_bottom=float(bottom))

    def fall(self, p: Piece, x: float, y: float, now: float, target_bottom: float | None = None):
        left, _top, right, bottom = get_work_area()
        t_bot = float(bottom) if target_bottom is None else float(target_bottom)
        x = max(float(left + HALF + 4), min(float(x), float(right - HALF - 4)))
        p.start_x = p.x = x
        p.start_y = p.feet = min(t_bot, float(y))
        p.target = t_bot
        p.since = now
        if p.spawned_at <= 0.0:
            p.spawned_at = now
        p.state = "fall"
        self.wake = 0.0
        self.show(p, 0)

    @staticmethod
    def travel(delta: float) -> float:
        # Clean accelerated gravity drop straight down to Taskbar (~1.2-1.6s across full screen height)
        return (math.sqrt(180.0 * 180.0 + 2.0 * 920.0 * max(0.0, delta)) - 180.0) / 920.0

    def tick(self, now: float):
        if now < self.wake:
            return
        self.wake = math.inf
        for p in self.slots.values():
            if p.state in ("free", "drag"):
                continue
            age = max(0.0, now - p.since)
            if p.state == "fall":
                hit = self.travel(p.target - p.start_y)
                f = min(age, hit)
                p.x = p.start_x  # Straight vertical drop — zero side-to-side swaying!
                p.feet = min(p.target, p.start_y + 180.0 * f + 460.0 * f * f)
                if age < hit:
                    self.show(p, 0)
                    self.wake = 0.0
                    continue
                p.state = "settle"
                p.since += hit
                age -= hit

            if p.state == "settle":
                if age < 0.10:
                    p.feet = p.target
                    self.show(p, 3)  # Brief 100ms soft landing cushion on Taskbar top edge
                    self.wake = 0.0
                    continue
                p.feet = p.target
                p.state = "rest"
                p.since += 0.10
                self.show(p, REST_POSE)

            # Resting right on top of Windows Taskbar — auto-disappears after 15.0 seconds (`LIFETIME = 15.0`)!
            rest_elapsed = now - p.since
            fade = rest_elapsed - LIFETIME
            if fade < 0.0:
                self.wake = min(self.wake, p.since + LIFETIME)
            elif fade < FADE_DUR:
                self.show(p, REST_POSE, alpha=int(round(255.0 * (1.0 - fade / FADE_DUR))))
                self.wake = 0.0
            else:
                self.hide(p)

    def pick(self, p: Piece, x: int, y: int):
        self.held = p
        p.state = "drag"
        self.u.SetWindowPos(p.hwnd, -1, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)
        self.move(p, x, y)

    def move(self, p: Piece, x: int, y: int):
        p.x = float(x)
        p.feet = float(y + 34)
        self.show(p, DRAG_POSE)

    def release(self, p: Piece, x: int, y: int) -> bool:
        self.held = None
        if self.window.hit_actor(x, y):
            self.hide(p)
            self.window.cancel_click()
            self.scene.play(7)
            return True
        # Dropped outside Wang Tianxin -> drops straight back down onto Taskbar with fresh 15s timer
        now = time.perf_counter()
        p.spawned_at = now
        self.fall(p, float(x), float(y + 30), now)
        return False

    def close(self):
        self.held = None
        for h in list(self.slots):
            try:
                self.u.DestroyWindow(h)
            except Exception:
                pass
        self.slots.clear()
        if self.old:
            self.g.SelectObject(self.dc, self.old)
            self.old = None
        if self.bitmap:
            self.g.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.dc:
            self.g.DeleteDC(self.dc)
            self.dc = None
        try:
            self.u.UnregisterClassW(self.name, self.hinst)
        except Exception:
            pass
