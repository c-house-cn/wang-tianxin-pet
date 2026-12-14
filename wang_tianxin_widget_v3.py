# -*- coding: utf-8 -*-
"""
Wang Tianxin Desktop Pet V3 (Retina HD 880x880 · Zero Sway · <5ms In-Memory Audio · Taskbar 15s Dumplings).
"""
from __future__ import annotations

import argparse
import ctypes as c
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import win32_highfps_engine as win
from idle_sly_animator import IdleSlyAnimator
from v3_dumplings import Dumplings
from v3_motion import (
    CLICK,
    HALF_STAGE,
    IDLE_KEYS,
    IMPACT,
    STAGE_H,
    STAGE_W,
    Assets,
    deletion,
    real_icons,
)
from wang_tianxin_widget_v2 import WangTianxinSceneV2

SECONDS_IDLE = 600.0

SND_SYNC = 0x0000
SND_ASYNC = 0x0001
SND_NODEFAULT = 0x0002
SND_MEMORY = 0x0004
SND_LOOP = 0x0008

_winmm = c.windll.winmm
_winmm.PlaySoundA.argtypes = [c.c_char_p, c.c_void_p, c.c_uint32]
_winmm.PlaySoundA.restype = c.c_int


class Voice:
    """
    Zero-latency (<3ms) WinMM In-Memory Audio Player (`SND_MEMORY | SND_ASYNC`).
    Plays directly from pinned RAM WAV byte buffers — zero disk open latency,
    and atomic stream replacement without a synchronous waveOut drain stall!
    """

    def __init__(self, mute: bool = False) -> None:
        self.mute = mute
        self.active: int | None = None
        self._pinned_buf: bytes | None = None
        self.on_change = None

    def change(self, group: int | None, wav_bytes: bytes | None = None) -> None:
        if group is None:
            if self.active is not None and not self.mute:
                _winmm.PlaySoundA(None, None, 0)
            self.active = None
            self._pinned_buf = None
        else:
            if group in (9, 3):
                raise ValueError("Idle states must remain 100% silent")
            if not self.mute and wav_bytes is not None:
                # Keep Python bytes pinned so GC never collects while WinMM plays asynchronously!
                self._pinned_buf = wav_bytes
                flags = SND_MEMORY | SND_ASYNC | SND_NODEFAULT
                if group == 6:
                    flags |= SND_LOOP
                _winmm.PlaySoundA(self._pinned_buf, None, flags)
            self.active = group

        if self.on_change:
            self.on_change(group, time.perf_counter())


class Scene(WangTianxinSceneV2):
    STAGE_W = STAGE_W
    STAGE_H = STAGE_H
    ACTIVE_FPS = 83
    BINARY_ALPHA = False  # Preserve crisp 8-bit anti-aliased Retina HD edges!

    def __init__(self, mute: bool = False) -> None:
        self.voice = Voice(mute)
        self.pool = None
        self.idle_kind = 9
        self.next_index = 0
        self.side = 1
        self._group: int | None = None
        self._event_start = 0.0
        self._icons = ()
        self._icon_box = None
        self._actor_mask = None
        self._suppress_hover = False
        self.clock = time.perf_counter
        super().__init__()
        self._idle_start = self.clock()
        self._last_action = self._idle_start

    def load_sprites(self) -> None:
        self.assets = Assets()
        if self.pool:
            self.pool.prepare()

    def _reset_idle(self, now: float) -> None:
        self._mode = "idle"
        self._group = None
        self._icons = ()
        self._icon_box = None
        self.pending_delete_paths = []
        self._idle_start = self._last_action = now
        self.idle_anim = IdleSlyAnimator(int(now * 1000) & 0xFFFFFFFF)

    def switch_idle(self) -> None:
        self.voice.change(None)
        self.idle_kind = 3 if self.idle_kind == 9 else 9
        self._reset_idle(self.clock())

    def play(self, group: int, paths=(), real: bool = False, sound: bool = True) -> None:
        if group not in (0, 1, 2, 4, 5, 6, 7):
            raise ValueError(group)
        self._icons = ()
        self._icon_box = None
        self.pending_delete_paths = list(paths) if (group == 0 and real) else []
        self.delete_dispatched = False

        if group == 0 and paths:
            box = []
            self._icon_box = box

            def capture():
                box.append(real_icons(paths))

            threading.Thread(target=capture, daemon=True).start()

        self._group = group
        self._mode = "meme" if group == 0 else "action"
        self._event_start = self._last_action = self.clock()
        self._meme_start = self._event_start

        if sound:
            # Atomic <3ms RAM audio start (no blocking PlaySound(None,0) stall before starting!)
            self.voice.change(group, self.assets.audio_bytes[group])
        else:
            self.voice.change(None)

    def trigger_meme(self, paths=None, real_delete: bool = False, play_sound: bool = True) -> None:
        clean_paths = tuple(str(x) for x in (paths or []) if x)
        if not clean_paths:
            clean_paths = (str(self.assets.audio[0]),)
        self.play(0, clean_paths, real_delete, play_sound)

    def click(self) -> int:
        action = CLICK[self.next_index]
        self.next_index = (self.next_index + 1) % len(CLICK)
        self.play(action)
        if self.pool:
            self.pool.spawn()
        return action

    def end_walk(self) -> None:
        if self._group == 6:
            self.voice.change(None)
            self._reset_idle(self.clock())

    def idle(self, dst: np.ndarray, t: float, hover: float) -> None:
        """100% Rock-Steady Retina HD Idle (zero swaying, zero rocking, natural blinking only!)."""
        if self.idle_kind == 3:
            self.assets.perform(dst, 3, t)
            return
        # Use IdleSlyAnimator purely for natural randomized blink/squint timing — zero dx/dy/angle sway!
        p = self.idle_anim.compute_idle_pose(t, hover, (0.0, 0.0))
        k = IDLE_KEYS[p["frame_key"]]
        if self.idle_anim._hover_smooth > 0.5:
            k = 3
        np.copyto(dst, self.assets.groups[9][k])

    def render_frame_at(self, t_now: float | None = None) -> np.ndarray:
        live = t_now is None
        now = self.clock() if live else float(t_now)
        g = self._group
        t = now - self._event_start

        if g is not None and g != 6 and t >= self.assets.duration[g]:
            self.voice.change(None)
            self._reset_idle(now)
            g = None

        hover = 0.0
        if g is None:
            if live and self._window_ref and not self._suppress_hover:
                _cursor, hover = self._cursor_state()
                if self._window_ref.down is not None or (self.pool and self.pool.held):
                    hover = 0.0
                elif hover:
                    self._last_action = now
            if now - self._last_action >= SECONDS_IDLE:
                self.idle_kind = 3 if self.idle_kind == 9 else 9
                self._reset_idle(now)

        dst = np.zeros((STAGE_H, STAGE_W, 4), dtype=np.uint8)
        if g is None:
            self.idle(dst, max(0.0, now - self._idle_start), hover)
        else:
            t = max(0.0, t)
            if g == 0:
                if self._icon_box and t < IMPACT:
                    self._icons = self._icon_box[0]
                    self._icon_box = None
                if live and t >= IMPACT and self.pending_delete_paths and not self.delete_dispatched:
                    self._dispatch_recycle_now()
                deletion(self.assets, dst, t, self._icons)
            else:
                self.assets.perform(dst, g, t, self.side if g == 6 else 1)

        if live:
            self._actor_mask = cv2.extractChannel(dst, 3)
        return dst


class PetWindow(win.HighFpsLayeredWindow):
    # Instant 4-physical-pixel drag threshold (`4^2 = 16`) for imperceptible drag-audio latency!
    DRAG_THRESHOLD_SQ = 16

    def __init__(self, scene: Scene, *, seed=None, **kwargs) -> None:
        self.down: tuple[int, int] | None = None
        self.click_at: float | None = None
        self.edge_x = 0
        self.pool: Dumplings | None = None
        self.on_frame = None
        self.clock = time.perf_counter
        self._last_turn = -1e9
        super().__init__(
            scene,
            title="王甜心名场面悬浮删文件桌宠 V3 HD",
            on_undo_callback=scene.restore_last_deleted,
            **kwargs,
        )
        scene.attach_window(self)
        self.pool = Dumplings(self, seed)
        scene.pool = self.pool

    def rect(self):
        rc = win.RECT()
        self._user32.GetWindowRect(self.hwnd, c.byref(rc))
        return rc

    def hit_actor(self, x: int, y: int) -> bool:
        rc = self.rect()
        mask = self.scene._actor_mask
        if mask is None or not (rc.left <= x < rc.right and rc.top <= y < rc.bottom):
            return False
        a = int((x - rc.left) * STAGE_W / max(1, self.ww))
        b = int((y - rc.top) * STAGE_H / max(1, self.wh))
        if self.scene._group == 0:
            return 230 <= a <= 630 and 120 <= b <= 810
        return bool(mask[max(0, b - 14) : b + 15, max(0, a - 14) : a + 15].any())

    def cancel_click(self) -> None:
        self.click_at = None

    def flush_click(self) -> None:
        if self.click_at is not None:
            self.cancel_click()
            self.scene.click()

    def press(self, x: int, y: int) -> None:
        self.flush_click()
        rc = self.rect()
        self.down = (x, y)
        self._drag_offset_x = x - rc.left
        self._drag_offset_y = y - rc.top
        self.scene._last_action = self.clock()

    def motion(self, x: int, y: int) -> None:
        if self.down is None:
            return
        dx, dy = x - self.down[0], y - self.down[1]
        now = self.clock()
        if not self._dragging:
            if dx * dx + dy * dy < self.DRAG_THRESHOLD_SQ:
                return
            self._dragging = True
            self.scene.side = -1 if dx < 0 else 1
            self.edge_x = x
            self._last_turn = now
            self.scene.play(6)
            # Render the first walking frame immediately so visuals & sound respond on the exact same millisecond!
            self._render_frame()

        side = self.scene.side
        if side * (x - self.edge_x) > 0:
            self.edge_x = x
        elif side * (x - self.edge_x) <= -12 and (now - self._last_turn) >= 0.07:
            self.scene.side = -side
            self._last_turn = now
            self.edge_x = x

        self._user32.SetWindowPos(
            self.hwnd,
            None,
            x - self._drag_offset_x,
            y - self._drag_offset_y,
            0,
            0,
            win.SWP_NOSIZE | win.SWP_NOZORDER | win.SWP_NOACTIVATE,
        )

    def release(self, x: int, y: int, cancel: bool = False) -> None:
        if self.down is None:
            return
        if not cancel:
            self.motion(x, y)
        self.down = None
        if self._dragging:
            self._dragging = False
            self.scene.end_walk()
            self._render_frame()
        elif not cancel:
            # Short 190ms double-click disambiguation window (snappier than Windows default 500ms!)
            self.click_at = self.clock() + 0.19

    def pointer(self) -> tuple[int, int]:
        pt = win.POINT()
        self._user32.GetCursorPos(c.byref(pt))
        return int(pt.x), int(pt.y)

    def _on_lbutton_down(self) -> None:
        self.press(*self.pointer())
        self._user32.SetCapture(self.hwnd)

    def _on_mouse_move(self) -> None:
        if self.down is not None:
            self.motion(*self.pointer())

    def _on_lbutton_up(self) -> None:
        if self.down is not None:
            self.release(*self.pointer())
            self._user32.ReleaseCapture()

    def _on_double_click(self) -> None:
        self.cancel_click()
        self.release(0, 0, True)
        self._request_try_play()

    def _window_proc(self, hwnd, msg, wp, lp):
        if msg == win.WM_CAPTURECHANGED and self.down is not None:
            self.release(0, 0, True)
        if msg in (win.WM_DROPFILES, win.WM_RBUTTONUP):
            self.cancel_click()
        return super()._window_proc(hwnd, msg, wp, lp)

    def _on_timer(self) -> None:
        now = self.clock()
        if self.click_at is not None and now >= self.click_at:
            self.flush_click()
        if self.pool:
            self.pool.tick(now)
        super()._on_timer()
        if self.on_frame:
            self.on_frame(now)

    def _cleanup_resources(self) -> None:
        if self.pool:
            self.pool.close()
            self.pool = None
            self.scene.pool = None
        self.scene.voice.change(None)
        super()._cleanup_resources()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--position", nargs=2, type=int)
    parser.add_argument("--scale", type=int, choices=(80, 100, 125), default=100)
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--export-qa-board")
    parser.add_argument("--export-preview")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()

    if args.self_check or args.export_qa_board or args.export_preview:
        import v3_qa

        if args.self_check:
            v3_qa.check()
        if args.export_qa_board:
            v3_qa.board(Path(args.export_qa_board))
        if args.export_preview:
            v3_qa.record(Path(args.export_preview))
        return

    scene = Scene()
    window = PetWindow(scene, initial_xy=args.position, scale_percent=args.scale)
    if args.demo:
        window.trigger_demo()
    window.run()


if __name__ == "__main__":
    main()
