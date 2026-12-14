# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import winsound
from ctypes import wintypes
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

from chroma_opaque_cutter import audit_sprite_solidity, extract_solid_sprite_rgba
from dog_and_cloth_physics import MerleCollieActor
from motion_stage import Motion, Cloth, Pose, IMPACT, launch, impact_lines
from shell_file_icon import file_icons
from idle_sly_animator import IdleSlyAnimator, synthesize_blink_variants
from win32_highfps_engine import HighFpsLayeredWindow, alpha_blit_rgba

try:
    from recycle_bin_ops import (
        restore_from_recycle_bin,
        send_to_recycle_bin,
    )

    _RECYCLE_OK = True
except Exception:
    _RECYCLE_OK = False

    def send_to_recycle_bin(*args, **kwargs):
        return []

    def restore_from_recycle_bin(*args, **kwargs):
        return 0

__all__ = [
    "WangTianxinSceneV2",
    "IdleSlyAnimator",
    "MerleCollieActor",
    "HighFpsLayeredWindow",
]

_ELLIPSE_3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
_ELLIPSE_5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))


def _solidify(rgba: np.ndarray) -> np.ndarray:
    """Guarantees 0 interior semi-transparent pixels while preserving 1px anti-aliased outer outline."""
    arr = np.asarray(rgba)
    if arr.ndim != 3 or arr.shape[2] < 4:
        return np.zeros((1, 1, 4), dtype=np.uint8)
    arr = np.ascontiguousarray(arr[..., :4]).copy()
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    a = arr[..., 3]
    fg = (a > 18).astype(np.uint8) * 255
    if np.any(fg):
        # Fill any pinholes enclosed inside the foreground silhouette
        h, w = fg.shape
        flood = np.zeros((h + 2, w + 2), dtype=np.uint8)
        inv = cv2.bitwise_not(fg)
        cv2.floodFill(inv, flood, (0, 0), 0)
        filled_fg = cv2.bitwise_or(fg, inv)
        core = cv2.erode(filled_fg, _ELLIPSE_5, iterations=1)
        a[core > 0] = 255
    a[a < 4] = 0
    arr[..., 3] = a
    return arr


def _resize_by_height(rgba: np.ndarray, target_h: int) -> np.ndarray:
    rgba = _solidify(rgba)
    h, w = rgba.shape[:2]
    if h <= 0 or w <= 0:
        return np.zeros((max(1, target_h), max(1, target_h), 4), dtype=np.uint8)
    if h == target_h:
        return rgba
    nw = max(8, int(round(w * (float(target_h) / float(h)))))
    interp = cv2.INTER_AREA if target_h < h else cv2.INTER_LINEAR
    a = rgba[..., 3].astype(np.float32) * (1.0 / 255.0)
    p = rgba[..., :3].astype(np.float32) * a[..., None]
    na = cv2.resize(a, (nw, target_h), interpolation=interp)
    npv = cv2.resize(p, (nw, target_h), interpolation=interp)
    rgb = np.zeros_like(npv)
    valid = na > 1e-4
    rgb[valid] = npv[valid] / na[valid, None]
    out = np.zeros((target_h, nw, 4), dtype=np.uint8)
    out[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(na * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return _solidify(out)


def _load_rgba(path: str | Path) -> np.ndarray | None:
    try:
        raw = np.fromfile(str(path), dtype=np.uint8)
        im = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
    except Exception:
        return None
    if im is None:
        return None
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGRA)
    if im.ndim != 3:
        return None
    if im.shape[2] == 3:
        return _solidify(extract_solid_sprite_rgba(np.ascontiguousarray(im), mode="auto"))
    if im.shape[2] != 4:
        return None
    b, g, r, a = cv2.split(im)
    if int(a.min()) >= 250:
        return _solidify(extract_solid_sprite_rgba(np.ascontiguousarray(im[..., :3]), mode="auto"))
    return _solidify(np.ascontiguousarray(np.dstack((r, g, b, a))))


def _make_dark_window_void(w: int = 182, h: int = 325) -> np.ndarray:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, w-1, h-1), fill=(22, 29, 57, 255), outline=(24, 19, 19, 255), width=5)
    for x,y in [(25,44),(85,18),(119,73),(48,116),(95,142),(27,190),(125,226),(74,90)]:
        d.line((x-2,y,x+2,y),fill=(255,245,211,255),width=2)
        d.line((x,y-3,x,y+3),fill=(255,245,211,255),width=2)
    d.ellipse((58,34,101,77),fill=(253,222,107,255))
    d.ellipse((71,28,108,68),fill=(22,29,57,255))
    return np.asarray(im).copy()


def _make_drop_ring_sprite(rad_r: int = 154) -> np.ndarray:
    sz = rad_r * 2 + 24
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = sz // 2
    for a0 in range(0, 360, 24):
        d.arc(
            [c - rad_r, c - rad_r, c + rad_r, c + rad_r],
            start=a0,
            end=a0 + 14,
            fill=(251, 146, 60, 235),
            width=5,
        )
    return np.array(im, dtype=np.uint8)


def _scan_files() -> dict[str, Path]:
    base = Path(__file__).resolve().parent
    asset = base / "01_涂鸦卡通角色与小狗窗帘资产"
    dirs = [
        asset / "roto_frames_v2",
        asset / "sprites_v2",
        asset / "roto_frames",
        asset / "sprites",
        asset,
        base,
    ]
    out: dict[str, Path] = {}
    exts = {".png", ".webp", ".jpg", ".jpeg"}
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in exts:
                k = p.stem.lower()
                if k not in out:
                    out[k] = p
    return out


def _find_audio() -> Path | None:
    base = Path(__file__).resolve().parent
    direct = base / "00_原片拆解与原声提取" / "wang_meme_full_clean_9p2s.wav"
    if direct.is_file():
        return direct
    for pat in ("*wang_meme*.wav", "*9p2s*.wav", "orig_audio.*", "audio.*"):
        for p in sorted(base.rglob(pat)):
            if p.is_file():
                return p
    return None


def _make_backdrop(w: int = 620, h: int = 620) -> np.ndarray:
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    bg = np.zeros((h, w, 4), dtype=np.float32)
    top = np.array([28, 34, 48], dtype=np.float32)
    bot = np.array([48, 56, 74], dtype=np.float32)
    for c in range(3):
        bg[..., c] = top[c] + (bot[c] - top[c]) * ys
    xx = np.broadcast_to(xs, (h, w))
    yy = np.broadcast_to(ys, (h, w))
    glow = np.exp(-(((xx - 0.50) * 1.9) ** 2 + ((yy - 0.48) * 1.9) ** 2))
    bg[..., :3] += glow[..., None] * np.array([24, 26, 32], dtype=np.float32)
    bg[..., 3] = 255.0
    return np.clip(bg, 0, 255).astype(np.uint8)


class WangTianxinSceneV2:
    """Original ink cels, independently articulated sleeve and Shell icons."""
    ACTIVE_FPS = 96
    STAGE_W = 620
    STAGE_H = 620
    MEME_DUR = 9.25
    CELL_CX = 295.0
    CELL_CY = 340.0

    def __init__(self) -> None:
        self._mode = "idle"
        self._idle_start = time.perf_counter()
        self._meme_start = 0.0
        self._window_ref: Any = None
        self._hwnd: int | None = None

        self.pending_delete_paths: list[str] = []
        self.delete_dispatched = False
        self.last_deleted_paths: list[str] = []
        self._icons = ()
        self._icon_request = None
        self.frames: dict[str, np.ndarray] = {}
        self.idle_frames: dict[str, np.ndarray] = {}
        self.dog_sprites: dict[str, np.ndarray] = {}
        self._audit_sprites: dict[str, np.ndarray] = {}
        self.dark_window_sprite = _make_dark_window_void()
        self.drop_ring_sprite = _make_drop_ring_sprite(154)
        self.audio_wav = _find_audio()

        self.idle_anim = IdleSlyAnimator(42)
        self.dog: MerleCollieActor | None = None
        self.load_sprites()

    def attach_window(self, window: Any) -> None:
        self._window_ref = window
        self._hwnd = getattr(window, "hwnd", None)

    def load_sprites(self) -> None:
        files = _scan_files()
        cache: dict[Path, np.ndarray | None] = {}

        def pick(*names: str) -> np.ndarray | None:
            for name in names:
                p = files.get(name.lower())
                if p is None:
                    continue
                if p not in cache:
                    cache[p] = _load_rgba(p)
                img = cache[p]
                if img is not None and img.size > 0:
                    return img
            return None

        def ensure_480(rgba: np.ndarray) -> np.ndarray:
            arr = _solidify(rgba)
            if arr.shape[0] == 480 and arr.shape[1] == 480:
                return arr
            h, w = arr.shape[:2]
            sc = min(480.0 / max(1.0, float(w)), 480.0 / max(1.0, float(h)))
            nh = max(8, min(480, int(round(h * sc))))
            resized = _resize_by_height(arr, nh)
            nw = min(480, resized.shape[1])
            canvas = np.zeros((480, 480, 4), dtype=np.uint8)
            x0 = (480 - nw) // 2
            y0 = (480 - nh) // 2
            canvas[y0 : y0 + nh, x0 : x0 + nw] = resized[:nh, :nw]
            return _solidify(canvas)

        self._audit_sprites = {}

        # 1. Load 4-frame Fig.1 Sly Upward-Glancing Smirk Idle Set (v1 flat MS-Paint style)
        open_img = pick("idle_sly_open", "sly_open", "rk_00_idle_calm")
        if open_img is None:
            raise FileNotFoundError("Missing idle_sly_open.png in roto_frames_v2")
        open_480 = ensure_480(open_img)
        synth = synthesize_blink_variants(open_480)

        sq = pick("idle_sly_squint", "sly_squint")
        squint_480 = ensure_480(sq) if sq is not None else ensure_480(synth["sly_squint"])

        bl = pick("idle_sly_blink", "sly_blink")
        blink_480 = ensure_480(bl) if bl is not None else ensure_480(synth["sly_blink"])

        an = pick("idle_sly_anticipation", "sly_anticipation", "rk_01")
        antic_480 = ensure_480(an) if an is not None else open_480

        self.idle_frames = {
            "sly_open": open_480,
            "sly_squint": squint_480,
            "sly_blink": blink_480,
            "sly_anticipation": antic_480,
        }
        for k, fr in self.idle_frames.items():
            self._audit_sprites[f"idle_{k}"] = fr

        # 2. Load 12 Rotoscope Poses + 8 Same-Style Breakdown Poses (all locked in 480x480 camera space)
        self.frames = {}
        for i in range(1, 13):
            ii = f"{i:02d}"
            img = pick(f"rk_{ii}", f"k{ii}", f"k_{ii}")
            fr = ensure_480(img) if img is not None else open_480
            self.frames[f"k{ii}"] = fr
            self._audit_sprites[f"k{ii}"] = fr

        for i in range(1, 9):
            ii = f"{i:02d}"
            img = pick(f"bd_{ii}", f"bd{ii}")
            if img is not None:
                fr = ensure_480(img)
                self.frames[f"bd{ii}"] = fr
                self._audit_sprites[f"bd{ii}"] = fr

        # 3. Load 4-Pose Closed-Outline 100%-Opaque Merle Border Collie (陨石边牧)
        dog_specs = [
            ("trot_a", ("dog_trot_a", "trot_a"), 116),
            ("trot_b", ("dog_trot_b", "trot_b"), 116),
            ("sit_calm", ("dog_sit_calm", "sit_calm", "dog_01_calm"), 142),
            ("lookup_curious", ("dog_lookup_curious", "lookup_curious", "dog_02_lookup"), 150),
        ]
        self.dog_sprites = {}
        for key, names, target_h in dog_specs:
            img = pick(*names)
            if img is None:
                raise FileNotFoundError(f"Missing Merle Border Collie sprite: {names}")
            fr = _resize_by_height(img, target_h)
            self.dog_sprites[key] = fr
            self._audit_sprites[f"dog_{key}"] = fr
        self.dog = MerleCollieActor(self.dog_sprites)

        # 4. Load Wooden Livestream Desk & Two-Tone Pleated Curtain
        curtain_raw = pick("prop_curtain_full", "curtain")
        if curtain_raw is None:
            raise FileNotFoundError("Missing prop_curtain_full.png")
        self.curtain_sprite = _resize_by_height(curtain_raw, 385)
        self._audit_sprites["prop_curtain_full"] = self.curtain_sprite

        # 5. Comic Speech Bubbles
        self.idle_anim = IdleSlyAnimator(42)
        self.motion = Motion(self.frames,self.audio_wav)
        self.cloth = Cloth(self.curtain_sprite)
        self._audit_sprites.update({f"bow_{i}": cel for i,cel in enumerate(self.motion.bowed)})
        self._audit_sprites.update(rig_front=self.motion.front, rig_back=self.motion.rear,
                                   rig_turn=self.motion.turn,rig_return=self.motion.return_top,
                                   rig_trousers=self.motion.return_legs)

    def _cursor_state(self) -> tuple[tuple[float, float], float]:
        if os.name != "nt":
            return (0.0, 0.0), 0.0
        try:
            u32 = ctypes.windll.user32
            pt = wintypes.POINT()
            if not u32.GetCursorPos(ctypes.byref(pt)):
                return (0.0, 0.0), 0.0

            hwnd = self._hwnd or getattr(self._window_ref, "hwnd", None)
            dragging_self = bool(getattr(self._window_ref, "_dragging", False))
            lbutton_down = (int(u32.GetAsyncKeyState(0x01)) & 0x8000) != 0

            if hwnd:
                rc = wintypes.RECT()
                if u32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    ww = max(1.0, float(rc.right - rc.left))
                    wh = max(1.0, float(rc.bottom - rc.top))
                    cx_win = rc.left + ww * 0.48
                    cy_win = rc.top + wh * 0.62
                    nx = max(-1.0, min(1.0, (pt.x - cx_win) / (ww * 0.65)))
                    ny = max(-1.0, min(1.0, (pt.y - cy_win) / (wh * 0.65)))
                    dist = math.hypot((pt.x - cx_win) / ww, (pt.y - cy_win) / wh)
                    if lbutton_down and not dragging_self and dist < 0.82:
                        return (nx, ny), 1.0
                    return (nx, ny), 0.0

            sw = max(1, int(u32.GetSystemMetrics(0)))
            sh = max(1, int(u32.GetSystemMetrics(1)))
            nx = max(-1.0, min(1.0, (pt.x - sw * 0.5) / (sw * 0.5)))
            ny = max(-1.0, min(1.0, (pt.y - sh * 0.5) / (sh * 0.5)))
            return (nx, ny), 0.0
        except Exception:
            return (0.0, 0.0), 0.0

    def _render_idle(
        self,
        t: float,
        use_cursor: bool = False,
        hover_override: float | None = None,
    ) -> np.ndarray:
        t = float(t)
        if use_cursor:
            cur, hover = self._cursor_state()
        else:
            cur = (0.28 * math.sin(t * 0.85), 0.18 * math.sin(t * 0.62 + 0.4))
            hover = 0.0
        if hover_override is not None:
            hover = float(hover_override)

        pose = self.idle_anim.compute_idle_pose(t, hover, cur)
        hv = self.idle_anim._hover_smooth
        canvas = np.zeros((self.STAGE_H, self.STAGE_W, 4), dtype=np.uint8)

        if hv > 0.05:
            pulse = (.80 + .2*hv) * (1.0 + 0.035*math.sin(t*7.5))
            Pose(295,415,pulse,pulse,t*58,166,166).paint(canvas,self.drop_ring_sprite)
        sp_idle = self.idle_frames.get(pose["frame_key"], self.idle_frames["sly_open"])
        sx = 0.88 * pose["scale_x"] * (1.0 + 0.025 * hv)
        sy = 0.88 * pose["scale_y"] * (1.0 + 0.025 * hv)
        Pose(self.CELL_CX+pose["dx"], self.CELL_CY+36+pose["dy"]-hv*6,
             sx,sy,pose["angle_deg"]+math.sin(t*6.5)*2.2*hv).paint(canvas,sp_idle)
        return canvas

    def _render_meme(self, mt: float, live_dispatch: bool = False) -> np.ndarray:
        mt = min(self.MEME_DUR,max(0.,float(mt)))
        if live_dispatch and self._icon_request:
            if mt < IMPACT:
                self._icons = self._icon_request[0]
            self._icon_request = None
        if live_dispatch and mt >= IMPACT and not self.delete_dispatched:
            self._dispatch_recycle_now()
        if mt >= 9.02:
            u=mt-9.02
            bounce=math.sin(u*27)*math.exp(-u*14)
            canvas=np.zeros((self.STAGE_H,self.STAGE_W,4),np.uint8)
            Pose(295.,376+9*bounce,.88+.044*bounce,.88-.047*bounce,0).paint(
                canvas,self.idle_frames["sly_squint" if u<.065 else "sly_open"])
            return canvas
        canvas = np.zeros((self.STAGE_H,self.STAGE_W,4),np.uint8)
        age = max(0.,mt-IMPACT)
        force = 11*math.exp(-age*8)
        shake = (force*math.sin(age*64),force*.7*math.sin(age*53))
        self.cloth.paint(canvas,mt,self.dark_window_sprite,shake)
        self.motion.actor(canvas,mt,self._icons,shake)
        impact_lines(canvas,mt,shake)
        launch(canvas,mt,self._icons,shake)
        if self.dog is not None:
            st = self.dog.evaluate(mt,(502.,523.))
            if st is not None:
                img = st["sprite"]
                sx = abs(st["scale_x"])*(-.93 if mt>=self.dog.T_LOOK_END else .93)
                Pose(st["cx"]+shake[0]*.3,st["cy"]+shake[1]*.3,sx,
                     st["scale_y"]*.93,st["angle_deg"],img.shape[1]/2,
                     img.shape[0]*.95).paint(canvas,img)
        return canvas

    def render_frame_at(self, t_now: float | None = None) -> np.ndarray:
        if t_now is None:
            now = time.perf_counter()
            if self._mode == "meme":
                mt = now - self._meme_start
                if mt >= self.MEME_DUR:
                    self._mode = "idle"
                    self.idle_anim = IdleSlyAnimator(int(now*1000))
                    self._idle_start = now - .23
                    self._icon_request = None
                    self._icons = ()
                    self.pending_delete_paths = []
                    return self._render_idle(.23, use_cursor=True)
                return self._render_meme(mt, live_dispatch=True)
            return self._render_idle(now - self._idle_start, use_cursor=True)

        now = float(t_now)
        if self._mode == "meme":
            mt = max(0.0, min(self.MEME_DUR, now - self._meme_start))
            return self._render_meme(mt, live_dispatch=False)
        return self._render_idle(now - self._idle_start, use_cursor=False)

    def _dispatch_recycle_now(self) -> None:
        if self.delete_dispatched or not self.pending_delete_paths:
            return
        self.delete_dispatched = True
        paths_to_del = list(self.pending_delete_paths)

        def _worker() -> None:
            if not _RECYCLE_OK:
                self.show_toast("【提示】回收站模块不可用")
                return
            deleted = send_to_recycle_bin(paths_to_del)
            if deleted:
                self.last_deleted_paths = [str(x) for x in deleted]
        threading.Thread(target=_worker, daemon=True).start()

    def trigger_meme(
        self,
        paths: list[str] | None = None,
        real_delete: bool = False,
        play_sound: bool = True,
    ) -> None:
        plist = [str(p) for p in (paths or []) if str(p)]
        if self._mode == "meme" and self.pending_delete_paths and not self.delete_dispatched:
            return
        self._icons = ()
        # Assign a per-play mailbox. Late results cannot affect another drop.
        self._icon_request = [] if plist else None
        def capture(mailbox):
            mailbox.append(file_icons(plist))
        self.pending_delete_paths = plist if (real_delete and plist) else []
        self.delete_dispatched = False
        self._meme_start = time.perf_counter()
        self._mode = "meme"

        if plist:
            threading.Thread(target=capture,args=(self._icon_request,),daemon=True).start()
        if play_sound and self.audio_wav is not None and self.audio_wav.is_file():
            try:
                winsound.PlaySound(
                    str(self.audio_wav),
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except Exception:
                pass

    def show_toast(self, msg: str, dur: float = 2.6) -> None:
        # Keep the engine callback available without overlaying any text.
        return None

    def restore_last_deleted(self) -> bool:
        paths = list(self.last_deleted_paths or [])
        if not paths:
            self.show_toast("【提示】还没有刚丢掉的文件可捡回")
            return False
        if not _RECYCLE_OK:
            self.show_toast("【提示】回收站恢复模块不可用")
            return False
        try:
            restored_cnt = restore_from_recycle_bin(paths)
        except Exception:
            self.show_toast("【提示】回收站恢复失败")
            return False
        if restored_cnt:
            first_name = Path(paths[0]).name
            self.last_deleted_paths = []
            self.show_toast(f"【已从回收站捡回】{first_name}", dur=3.0)
            return True
        self.show_toast("【提示】未在回收站找到该文件，请打开回收站查看")
        return False

    restore_last = restore_last_deleted
    undo_last_delete = restore_last_deleted


def _self_check(scene: WangTianxinSceneV2) -> int:
    audits = {}
    total_semi = 0
    min_ratio = 1.0
    for name, img in sorted(scene._audit_sprites.items()):
        a = audit_sprite_solidity(img)
        audits[name] = {
            "shape": [int(img.shape[1]), int(img.shape[0])],
            "interior_semi_transparent": int(a["interior_semi_transparent"]),
            "solid_ratio": round(float(a["solid_ratio"]), 4),
        }
        total_semi += int(a["interior_semi_transparent"])
        min_ratio = min(min_ratio, float(a["solid_ratio"]))

    scene.trigger_meme([], real_delete=False, play_sound=False)
    scene._meme_start = 0.0
    scene._icons = file_icons([scene.audio_wav]) if scene.audio_wav else ()
    t0 = time.perf_counter()
    frames = round(scene.MEME_DUR*60)
    for i in range(frames):
        frame = scene.render_frame_at(i/60.)
        alpha = cv2.extractChannel(frame,3)
        if cv2.countNonZero(cv2.inRange(alpha,1,254)):
            raise AssertionError(f"non-solid coverage at frame {i}")
    elapsed = max(1e-9, time.perf_counter() - t0)
    fps = frames / elapsed

    summary = {
        "stage": [scene.STAGE_W, scene.STAGE_H],
        "meme_dur": scene.MEME_DUR,
        "audio_found": bool(scene.audio_wav and scene.audio_wav.is_file()),
        "sprites": len(audits),
        "idle_poses": len(scene.idle_frames),
        "dog_poses": len(scene.dog_sprites),
        "character_poses": len(scene.frames),
        "interior_semi_transparent": total_semi,
        "min_solid_ratio": round(float(min_ratio), 4),
        "all_solid": total_semi == 0,
        "benchmark_frames": frames,
        "partially_transparent_frame_pixels": 0,
        "render_fps": round(float(fps), 2),
        "ok": total_semi == 0 and fps >= 60.0,
        "dog_audit": {k: v for k, v in audits.items() if k.startswith("dog_")},
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else 1


def _export_preview(scene: WangTianxinSceneV2, out_path: str) -> int:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fps = 60
    idle_lead = 2.25
    total = idle_lead + scene.MEME_DUR
    nframes = int(round(total * fps))
    bg = _make_backdrop(scene.STAGE_W, scene.STAGE_H)
    audio = scene.audio_wav
    use_mux = audio is not None and audio.is_file() and shutil.which("ffmpeg") is not None
    video_path = out.with_name(out.stem + "_silent.mp4") if use_mux else out

    scene._icons = file_icons([scene.audio_wav]) if scene.audio_wav else ()
    scene.idle_anim = IdleSlyAnimator(7)

    writer = cv2.VideoWriter(
        str(video_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (scene.STAGE_W, scene.STAGE_H),
    )
    if not writer.isOpened():
        raise RuntimeError(f"Unable to open video writer: {video_path}")

    try:
        for i in range(nframes):
            t = i / float(fps)
            if t < idle_lead:
                # 0.00..1.55s: Fig.1 sly憋笑常态 + natural blink; 1.55..2.25s: file drag-hover anticipation!
                hv = 1.0 if t >= 1.55 else 0.0
                layer = scene._render_idle(t, use_cursor=False, hover_override=hv)
            else:
                layer = scene._render_meme(t - idle_lead, live_dispatch=False)
            frame = bg.copy()
            alpha_blit_rgba(frame, layer, scene.STAGE_W * 0.5, scene.STAGE_H * 0.5)
            writer.write(cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR))
    finally:
        writer.release()

    if use_mux:
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-itsoffset",
            f"{idle_lead:.2f}",
            "-i",
            str(audio),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(out),
        ]
        res = subprocess.run(cmd, check=False)
        if res.returncode == 0 and out.exists():
            try:
                video_path.unlink()
            except Exception:
                pass
        elif video_path.exists():
            video_path.replace(out)
    return 0


def _export_qa_board(scene: WangTianxinSceneV2, out_jpg: str) -> int:
    out = Path(out_jpg)
    out.parent.mkdir(parents=True, exist_ok=True)
    scene._icons = file_icons([scene.audio_wav]) if scene.audio_wav else ()
    bg = _make_backdrop(scene.STAGE_W, scene.STAGE_H)

    # Pre-warm idle animator to render open, blink, and hover-anticipation moments cleanly
    scene.idle_anim = IdleSlyAnimator(42)
    idle_open_layer = scene._render_idle(0.20, use_cursor=False, hover_override=0.0)
    idle_hover_layer = scene._render_idle(.65,use_cursor=False,hover_override=1.)
    moments = [idle_open_layer,idle_hover_layer,scene._render_meme(.76),
               scene._render_meme(1.64),scene._render_meme(2.75),scene._render_meme(4.12),
               scene._render_meme(4.50),scene._render_meme(4.66),scene._render_meme(4.97),
               scene._render_meme(6.20),scene._render_meme(7.97),scene._render_meme(9.12)]
    board = Image.new("RGB", (4*388,3*388), (18,22,30))
    for idx,layer in enumerate(moments):
        comp=bg.copy()
        cv2.copyTo(layer,cv2.extractChannel(layer,3),comp)
        cell=Image.fromarray(comp[:,:,:3]).resize((380,380),Image.Resampling.LANCZOS)
        board.paste(cell,((idx%4)*388+4,(idx//4)*388+4))
    board.save(str(out), quality=93)
    print(f"SAVED_QA_BOARD: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wang Tianxin Desktop Pet V2 (paced)")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--export-preview", metavar="OUT_MP4")
    parser.add_argument("--export-qa-board", metavar="OUT_JPG")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--position", nargs=2, type=int, metavar=("X","Y"))
    parser.add_argument("--scale", type=int, choices=(80,100,125),default=100)
    args = parser.parse_args(argv)

    scene = WangTianxinSceneV2()

    if args.self_check:
        return _self_check(scene)

    if args.export_qa_board:
        _export_qa_board(scene, args.export_qa_board)
        if not args.export_preview:
            return 0

    if args.export_preview:
        return _export_preview(scene, args.export_preview)

    window = HighFpsLayeredWindow(
        scene,
        title="王甜心名场面悬浮删文件桌宠 V2",
        initial_xy=tuple(args.position) if args.position else None,
        scale_percent=args.scale,
        on_undo_callback=scene.restore_last_deleted,
    )
    scene.attach_window(window)
    if args.demo:
        window.trigger_demo()
    window.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
