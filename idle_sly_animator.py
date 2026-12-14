from __future__ import annotations

import math
import random
from typing import Any

import cv2
import numpy as np

__all__ = ["synthesize_blink_variants", "IdleSlyAnimator"]

_TWO_PI = 2.0 * math.pi


def _clamp(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return value


def _smootherstep(u: float) -> float:
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return u * u * u * (u * (6.0 * u - 15.0) + 10.0)


def _as_uint8_rgba(image: np.ndarray) -> np.ndarray:
    if not isinstance(image, np.ndarray):
        image = np.asarray(image)

    if image.ndim != 3 or image.shape[2] < 4:
        raise ValueError("sly_open_rgba must be an HxWx4 RGBA array")

    rgba = image[..., :4]
    if rgba.dtype != np.uint8:
        if np.issubdtype(rgba.dtype, np.floating):
            finite = np.nanmax(rgba) if rgba.size else 0.0
            if finite <= 1.0 + 1e-6:
                rgba = rgba * 255.0
        rgba = np.clip(np.rint(rgba), 0.0, 255.0).astype(np.uint8)

    return np.ascontiguousarray(rgba).copy()


def _make_eye_box(
    cx: float,
    cy: float,
    comp_w: float,
    comp_h: float,
    bw: int,
    bh: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
) -> tuple[int, int, int, int] | None:
    half_w = max(4, int(round(max(comp_w * 0.95, bw * 0.044))))
    half_h = max(3, int(round(max(comp_h * 1.05, bh * 0.030))))
    y_limit = min(y1 + 1, y0 + int(round(0.62 * bh)) + 1)

    bx0 = max(x0, int(round(cx - half_w)))
    bx1 = min(x1 + 1, int(round(cx + half_w)) + 1)
    by0 = max(y0, int(round(cy - half_h)))
    by1 = min(y_limit, int(round(cy + half_h)) + 1)

    if bx1 - bx0 < 3 or by1 - by0 < 3:
        return None
    return bx0, by0, bx1, by1


def _locate_eye_boxes(rgba: np.ndarray) -> list[tuple[int, int, int, int]]:
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    foreground = alpha > 16

    ys, xs = np.nonzero(foreground)
    if xs.size == 0:
        return []

    x0 = int(xs.min())
    x1 = int(xs.max())
    y0 = int(ys.min())
    y1 = int(ys.max())
    bw = max(1, x1 - x0 + 1)
    bh = max(1, y1 - y0 + 1)

    if bw < 16 or bh < 16:
        return []

    rgb = rgba[..., :3].astype(np.int16)
    max_channel = rgb.max(axis=2)
    luminance = (rgb[..., 0] * 77 + rgb[..., 1] * 150 + rgb[..., 2] * 29) // 256

    dark = (
        foreground
        & (alpha > 32)
        & (max_channel < 128)
        & (luminance < 108)
    )

    rx0 = max(0, x0 + int(round(0.06 * bw)))
    rx1 = min(w, x1 + 1 - int(round(0.06 * bw)))
    ry0 = max(0, y0 + int(round(0.02 * bh)))
    ry1 = min(h, y0 + int(round(0.62 * bh)) + 1)

    if rx1 - rx0 < 4 or ry1 - ry0 < 4:
        return []

    roi = np.zeros((h, w), dtype=np.uint8)
    roi[ry0:ry1, rx0:rx1] = dark[ry0:ry1, rx0:rx1].astype(np.uint8)

    dark_total = int(roi.sum())
    if dark_total < 6:
        return []

    num, _, stats, centroids = cv2.connectedComponentsWithStats(roi, connectivity=8)
    bbox_area = float(bw * bh)
    candidates: list[tuple[float, float, int, int, int]] = []

    for label in range(1, num):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < 3:
            continue
        if area > max(60, int(0.020 * bbox_area)):
            continue

        comp_w = int(stats[label, cv2.CC_STAT_WIDTH])
        comp_h = int(stats[label, cv2.CC_STAT_HEIGHT])
        if comp_w < 1 or comp_h < 1:
            continue
        if comp_w > 0.24 * bw or comp_h > 0.22 * bh:
            continue
        if max(comp_w, comp_h) / max(1, min(comp_w, comp_h)) > 5.5:
            continue

        cx = float(centroids[label, 0])
        cy = float(centroids[label, 1])

        if cx < x0 + 0.14 * bw or cx > x0 + 0.86 * bw:
            continue
        if cy < y0 + 0.06 * bh or cy > y0 + 0.56 * bh:
            continue

        candidates.append((cx, cy, area, comp_w, comp_h))

    best_pair: tuple[
        tuple[float, float, int, int, int],
        tuple[float, float, int, int, int],
    ] | None = None
    best_score = -1e18

    target_area = max(8.0, 0.0009 * bbox_area)

    for i in range(len(candidates)):
        cx1, cy1, area1, cw1, ch1 = candidates[i]
        for j in range(i + 1, len(candidates)):
            cx2, cy2, area2, cw2, ch2 = candidates[j]

            if area1 > area2 * 4.5 or area2 > area1 * 4.5:
                continue

            sep = abs(cx1 - cx2)
            if sep < max(0.075 * bw, 0.55 * max(cw1, cw2)):
                continue
            if sep > 0.62 * bw:
                continue

            dy = abs(cy1 - cy2)
            if dy > max(0.075 * bh, 0.30 * sep):
                continue

            y_avg = 0.5 * (cy1 + cy2)
            area_avg = 0.5 * (area1 + area2)

            score = 0.0
            score -= 1.8 * abs(sep - 0.27 * bw) / max(1.0, float(bw))
            score -= 1.1 * dy / max(1.0, float(bh))
            score -= 0.8 * abs(y_avg - (y0 + 0.33 * bh)) / max(1.0, float(bh))
            score -= 0.35 * abs(math.log(max(1.0, area_avg) / target_area))
            score -= 0.50 * abs(math.log(max(1.0, area1) / max(1.0, area2)))

            if score > best_score:
                best_score = score
                best_pair = (candidates[i], candidates[j])

    boxes: list[tuple[int, int, int, int]] = []

    if best_pair is not None:
        for candidate in best_pair:
            cx, cy, _, comp_w, comp_h = candidate
            box = _make_eye_box(cx, cy, comp_w, comp_h, bw, bh, x0, y0, x1, y1)
            if box is not None:
                boxes.append(box)

    if len(boxes) != 2:
        if dark_total < 12:
            return []

        half_w = max(4, int(round(0.052 * bw)))
        half_h = max(3, int(round(0.036 * bh)))
        y_center = y0 + 0.335 * bh
        y_limit = min(y1 + 1, y0 + int(round(0.62 * bh)) + 1)
        boxes = []

        for cx in (x0 + 0.39 * bw, x0 + 0.61 * bw):
            bx0 = max(x0, int(round(cx - half_w)))
            bx1 = min(x1 + 1, int(round(cx + half_w)) + 1)
            by0 = max(y0, int(round(y_center - half_h)))
            by1 = min(y_limit, int(round(y_center + half_h)) + 1)
            if bx1 - bx0 >= 3 and by1 - by0 >= 3:
                boxes.append((bx0, by0, bx1, by1))

    if len(boxes) != 2:
        return []

    boxes.sort(key=lambda box: 0.5 * (box[0] + box[2]))
    return boxes


def _sample_eye_colors(
    rgba: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
) -> tuple[np.ndarray, np.ndarray]:
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    rgb = rgba[..., :3]
    max_channel = rgb.max(axis=2)
    valid = alpha > 128

    bx0 = min(box[0] for box in boxes)
    by0 = min(box[1] for box in boxes)
    bx1 = max(box[2] for box in boxes)
    by1 = max(box[3] for box in boxes)

    pad_x = max(4, int(round((bx1 - bx0) * 0.80)))
    pad_y = max(4, int(round((by1 - by0) * 0.80)))

    rx0 = max(0, bx0 - pad_x)
    ry0 = max(0, by0 - pad_y)
    rx1 = min(w, bx1 + pad_x)
    ry1 = min(h, by1 + pad_y)

    region = np.zeros((h, w), dtype=bool)
    region[ry0:ry1, rx0:rx1] = True

    ink_mask = valid & region & (max_channel < 130)
    if not ink_mask.any():
        ink_mask = valid & (max_channel < 120)

    if ink_mask.any():
        ink = np.median(rgb[ink_mask], axis=0)
    else:
        ink = np.array((24.0, 22.0, 20.0), dtype=np.float32)

    skin_mask = valid & region & (max_channel >= 135)
    if not skin_mask.any():
        skin_mask = valid & (max_channel >= 150)
    if not skin_mask.any():
        skin_mask = valid & (max_channel >= 80)

    if skin_mask.any():
        skin = np.median(rgb[skin_mask], axis=0)
    else:
        skin = np.array((245.0, 244.0, 240.0), dtype=np.float32)

    return skin.astype(np.float32), ink.astype(np.float32)


def _arc_points(
    cx: float,
    cy: float,
    radius_x: float,
    arc: float,
    count: int = 11,
) -> np.ndarray:
    points = []
    for i in range(count):
        u = -1.0 + 2.0 * i / float(count - 1)
        x = cx + radius_x * u
        y = cy + arc * (1.0 - u * u)
        points.append((int(round(x)), int(round(y))))
    return np.asarray(points, dtype=np.int32).reshape((-1, 1, 2))


def _render_eye_variant(
    base: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
    skin: np.ndarray,
    ink: np.ndarray,
    mode: str,
) -> np.ndarray:
    out = base.copy()
    h, w = base.shape[:2]
    alpha = base[..., 3]
    foreground_gate = (alpha > 16).astype(np.float32)
    rgb = base[..., :3].astype(np.float32)

    skin_color = skin.reshape((1, 1, 3))
    ink_color = ink.reshape((1, 1, 3))

    for bx0, by0, bx1, by1 in boxes:
        cx = 0.5 * (bx0 + bx1 - 1)
        cy = 0.5 * (by0 + by1 - 1)
        rx = max(2.0, 0.5 * (bx1 - bx0))
        ry = max(2.0, 0.5 * (by1 - by0))

        cover_mask = np.zeros((h, w), dtype=np.uint8)

        if mode == "blink":
            center = (int(round(cx)), int(round(cy)))
            axes = (
                max(2, int(round(rx * 1.10))),
                max(2, int(round(ry * 1.04))),
            )
        else:
            center = (int(round(cx)), int(round(cy)))
            axes = (
                max(2, int(round(rx * 1.08))),
                max(2, int(round(ry * 1.00))),
            )

        cv2.ellipse(
            cover_mask,
            center,
            axes,
            0,
            0,
            360,
            255,
            -1,
            cv2.LINE_AA,
        )
        cover_mask = cv2.GaussianBlur(cover_mask, (0, 0), 0.65)

        cover_alpha = (cover_mask.astype(np.float32) / 255.0) * foreground_gate
        rgb = (
            rgb * (1.0 - cover_alpha[..., None])
            + skin_color * cover_alpha[..., None]
        )

        line_mask = np.zeros((h, w), dtype=np.uint8)

        if mode == "blink":
            line_cy = cy + 0.08 * ry
            line_rx = rx * 0.90
            arc = 0.13 * ry
            thickness = max(1, min(4, int(round(ry * 0.30))))
        else:
            line_cy = cy
            line_rx = rx * 0.88
            arc = -0.07 * ry
            thickness = max(1, min(4, int(round(ry * 0.38))))

        points = _arc_points(cx, line_cy, line_rx, arc)
        cv2.polylines(
            line_mask,
            [points],
            False,
            255,
            thickness,
            cv2.LINE_AA,
        )

        line_alpha = (line_mask.astype(np.float32) / 255.0) * foreground_gate
        rgb = (
            rgb * (1.0 - line_alpha[..., None])
            + ink_color * line_alpha[..., None]
        )

    out[..., :3] = np.clip(rgb, 0.0, 255.0).astype(np.uint8)
    out[..., 3] = base[..., 3]
    return out


def synthesize_blink_variants(sly_open_rgba: np.ndarray) -> dict[str, np.ndarray]:
    base = _as_uint8_rgba(sly_open_rgba)
    boxes = _locate_eye_boxes(base)

    if not boxes:
        return {
            "sly_open": base.copy(),
            "sly_squint": base.copy(),
            "sly_blink": base.copy(),
        }

    skin, ink = _sample_eye_colors(base, boxes)
    squint = _render_eye_variant(base, boxes, skin, ink, "squint")
    blink = _render_eye_variant(base, boxes, skin, ink, "blink")

    return {
        "sly_open": base.copy(),
        "sly_squint": squint,
        "sly_blink": blink,
    }


class IdleSlyAnimator:
    BREATH_PERIOD = 3.8
    CURSOR_TAU = 0.16
    HOVER_TAU = 0.10

    def __init__(self, seed: int = 42) -> None:
        self.seed = int(seed)
        self._rng = random.Random(self.seed)

        self._blink_events: list[tuple[float, float, float]] = []
        self._squint_events: list[tuple[float, float, float]] = []

        self._next_blink_t = self._rng.uniform(2.6, 4.5)
        self._next_squint_t = self._rng.uniform(6.0, 10.0)

        self._last_t: float | None = None
        self._cursor_x = 0.0
        self._cursor_y = 0.0
        self._hover_smooth = 0.0
        self._schedule_far = 0.0

    def _push_blink(self, start: float) -> None:
        duration = self._rng.uniform(0.16, 0.21)
        amplitude = self._rng.uniform(0.94, 1.0)

        self._blink_events.append((float(start), float(duration), float(amplitude)))
        end_t = float(start) + duration

        if self._rng.random() < 0.12:
            second_duration = self._rng.uniform(0.13, 0.17)
            second_start = end_t + self._rng.uniform(0.08, 0.12)
            second_amplitude = self._rng.uniform(0.90, 0.98)
            self._blink_events.append(
                (float(second_start), float(second_duration), float(second_amplitude))
            )
            end_t = second_start + second_duration

        self._next_blink_t = end_t + self._rng.uniform(2.6, 4.5)

    def _push_squint(self, start: float) -> None:
        duration = 0.45
        s = float(start)

        for blink_start, blink_dur, _ in self._blink_events:
            blink_end = blink_start + blink_dur
            if s < blink_end + 0.28 and s + duration > blink_start - 0.20:
                s = blink_end + 0.32

        for old_start, old_dur, _ in self._squint_events:
            old_end = old_start + old_dur
            if s < old_end + 1.00 and s + duration > old_start - 0.40:
                s = old_end + 1.20

        amplitude = self._rng.uniform(0.80, 0.94)
        self._squint_events.append((float(s), float(duration), float(amplitude)))
        self._next_squint_t = (
            s + duration + self._rng.uniform(7.5, 14.5)
        )

    def _ensure_events(self, until: float) -> None:
        if not math.isfinite(until):
            return
        if until < 0.0:
            until = 0.0

        if until - self._schedule_far > 180.0:
            self._blink_events.clear()
            self._squint_events.clear()
            self._next_blink_t = until + self._rng.uniform(2.6, 4.5)
            self._next_squint_t = until + self._rng.uniform(7.0, 12.0)
            self._schedule_far = until
            return

        if until + 2.0 < self._schedule_far:
            self._blink_events.clear()
            self._squint_events.clear()
            self._next_blink_t = until + self._rng.uniform(2.6, 4.5)
            self._next_squint_t = until + self._rng.uniform(6.0, 10.0)
            self._schedule_far = until
            return

        guard = 0
        while self._next_blink_t <= until and guard < 2048:
            self._push_blink(self._next_blink_t)
            guard += 1

        while self._next_squint_t <= until and guard < 4096:
            self._push_squint(self._next_squint_t)
            guard += 1

        if until > self._schedule_far:
            self._schedule_far = until

        cutoff = until - 2.5
        if len(self._blink_events) > 40:
            self._blink_events = [
                event
                for event in self._blink_events
                if event[0] + event[1] >= cutoff
            ]
        if len(self._squint_events) > 24:
            self._squint_events = [
                event
                for event in self._squint_events
                if event[0] + event[1] >= cutoff
            ]

    @staticmethod
    def _blink_pulse(u: float) -> float:
        if u <= 0.0 or u >= 1.0:
            return 0.0

        close_end = 0.32
        open_start = 0.41

        if u < close_end:
            return _smootherstep(u / close_end)
        if u < open_start:
            return 1.0
        return 1.0 - _smootherstep((u - open_start) / (1.0 - open_start))

    @staticmethod
    def _squint_pulse(u: float) -> float:
        if u <= 0.0 or u >= 1.0:
            return 0.0

        rise_end = 0.30
        fall_start = 0.66

        if u < rise_end:
            return _smootherstep(u / rise_end)
        if u < fall_start:
            return 1.0
        return 1.0 - _smootherstep((u - fall_start) / (1.0 - fall_start))

    @classmethod
    def _blink_envelope(
        cls,
        t: float,
        events: list[tuple[float, float, float]],
    ) -> float:
        value = 0.0
        for start, duration, amplitude in events:
            u = (t - start) / duration
            if 0.0 < u < 1.0:
                current = amplitude * cls._blink_pulse(u)
                if current > value:
                    value = current
        return value

    @classmethod
    def _squint_envelope(
        cls,
        t: float,
        events: list[tuple[float, float, float]],
    ) -> float:
        value = 0.0
        for start, duration, amplitude in events:
            u = (t - start) / duration
            if 0.0 < u < 1.0:
                current = amplitude * cls._squint_pulse(u)
                if current > value:
                    value = current
        return value

    def compute_idle_pose(
        self,
        t_now: float,
        hover_anticipation: float,
        cursor_norm: tuple[float, float] = (0.0, 0.0),
    ) -> dict[str, Any]:
        try:
            t = float(t_now)
        except (TypeError, ValueError):
            t = 0.0
        if not math.isfinite(t):
            t = 0.0

        try:
            hover_raw = float(hover_anticipation)
        except (TypeError, ValueError):
            hover_raw = 0.0
        if not math.isfinite(hover_raw):
            hover_raw = 0.0

        hover_target = _clamp(hover_raw, 0.0, 1.0)

        try:
            nx = float(cursor_norm[0])
            ny = float(cursor_norm[1])
        except (TypeError, ValueError, IndexError):
            nx = 0.0
            ny = 0.0

        if not math.isfinite(nx):
            nx = 0.0
        if not math.isfinite(ny):
            ny = 0.0

        cursor_target_x = _clamp(nx, -1.0, 1.0)
        cursor_target_y = _clamp(ny, -1.0, 1.0)

        self._ensure_events(t + 0.30)

        if self._last_t is None:
            self._last_t = t
            self._cursor_x = cursor_target_x
            self._cursor_y = cursor_target_y
            self._hover_smooth = hover_target
        else:
            dt = t - self._last_t
            if dt > 0.0:
                cursor_alpha = 1.0 - math.exp(-dt / self.CURSOR_TAU)
                hover_alpha = 1.0 - math.exp(-dt / self.HOVER_TAU)

                self._cursor_x += (cursor_target_x - self._cursor_x) * cursor_alpha
                self._cursor_y += (cursor_target_y - self._cursor_y) * cursor_alpha
                self._hover_smooth += (hover_target - self._hover_smooth) * hover_alpha

                self._last_t = t
            elif dt < -1e-6:
                self._last_t = t

        blink_env = self._blink_envelope(t, self._blink_events)
        squint_env = self._squint_envelope(t, self._squint_events)
        closure = min(1.0, max(blink_env, squint_env))

        if hover_raw > 0.38:
            frame_key = "sly_anticipation"
        elif blink_env > 0.68:
            frame_key = "sly_blink"
        elif blink_env > 0.17 or squint_env > 0.17:
            frame_key = "sly_squint"
        else:
            frame_key = "sly_open"

        anticipation_u = _clamp((self._hover_smooth - 0.28) / 0.22, 0.0, 1.0)
        anticipation = _smootherstep(anticipation_u)

        phase = _TWO_PI * t / self.BREATH_PERIOD
        breath = math.sin(phase)
        breath_lagged = math.sin(phase - 0.62)
        slow_sway = math.sin(phase * 0.5 + 0.75)

        cursor_x = self._cursor_x
        cursor_y = self._cursor_y

        dx = 3.6 * cursor_x + 0.35 * slow_sway
        dy = (
            2.4 * cursor_y
            + 0.55 * breath_lagged
            + 0.30 * math.sin(phase * 0.5 + 0.20)
            - 2.20 * anticipation
        )
        angle_deg = (
            1.35 * cursor_x
            - 0.32 * cursor_y
            + 0.26 * breath_lagged
            - 1.15 * anticipation
        )

        scale_x = 1.0 - 0.0038 * breath + 0.0075 * anticipation
        scale_y = 1.0 + 0.0090 * breath + 0.0140 * anticipation

        ring_alpha = (
            0.06
            + 0.035 * (0.5 + 0.5 * math.sin(phase - 0.85))
            + 0.52 * anticipation
            + 0.035 * closure
        )

        return {
            "frame_key": str(frame_key),
            "dx": float(dx),
            "dy": float(dy),
            "scale_x": float(scale_x),
            "scale_y": float(scale_y),
            "angle_deg": float(angle_deg),
            "ring_alpha": float(ring_alpha),
        }