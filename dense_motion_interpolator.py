"""Dense motion interpolator for Wang Tianxin Desktop Pet Widget V2.

Implements bidirectional DIS optical-flow interpolation between RGBA pose
frames with alpha-aware RGB blending, occlusion confidence weighting, and
alpha-core re-solidification.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

__all__ = [
    "smoothstep",
    "smootherstep",
    "ease_out_back",
    "ease_in_back",
    "DensePoseInterpolator",
]

_KERNEL_3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))


def _clamp01(u: float) -> float:
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    return float(u)


def smoothstep(u: float) -> float:
    x = _clamp01(u)
    return x * x * (3.0 - 2.0 * x)


def smootherstep(u: float) -> float:
    x = _clamp01(u)
    x2 = x * x
    x3 = x2 * x
    return x3 * (x * (x * 6.0 - 15.0) + 10.0)


def ease_out_back(u: float, s: float = 1.65) -> float:
    x = _clamp01(u)
    c = s + 1.0
    xm1 = x - 1.0
    return 1.0 + c * xm1 * xm1 * xm1 + s * xm1 * xm1


def ease_in_back(u: float, s: float = 1.40) -> float:
    x = _clamp01(u)
    c = s + 1.0
    return c * x * x * x - s * x * x


def _as_rgba(frame: np.ndarray) -> np.ndarray:
    arr = np.asarray(frame)

    if arr.ndim == 2:
        if arr.dtype == np.uint8:
            rgb = cv2.cvtColor(np.ascontiguousarray(arr), cv2.COLOR_GRAY2RGB)
        else:
            rgb = np.repeat(arr[..., None], 3, axis=2)
        alpha = np.full(rgb.shape[:2] + (1,), 255, dtype=np.uint8)
        arr = np.concatenate((rgb, alpha), axis=2)
    elif arr.ndim == 3 and arr.shape[2] == 1:
        rgb = np.repeat(arr, 3, axis=2)
        alpha = np.full(arr.shape[:2] + (1,), 255, dtype=np.uint8)
        arr = np.concatenate((rgb, alpha), axis=2)
    elif arr.ndim == 3 and arr.shape[2] == 3:
        alpha = np.full(arr.shape[:2] + (1,), 255, dtype=np.uint8)
        arr = np.concatenate((arr, alpha), axis=2)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        pass
    else:
        raise ValueError("frame must be a 2D grayscale, RGB, or RGBA image")

    if arr.dtype != np.uint8:
        f = arr.astype(np.float32)
        f = np.nan_to_num(f, nan=0.0, posinf=255.0, neginf=0.0)
        if f.size and float(f.max()) <= 1.0:
            f *= 255.0
        arr = np.clip(np.rint(f), 0.0, 255.0).astype(np.uint8)

    return np.ascontiguousarray(arr)


def _remap_float(
    src: np.ndarray,
    map_x: np.ndarray,
    map_y: np.ndarray,
) -> np.ndarray:
    return cv2.remap(
        np.ascontiguousarray(src, dtype=np.float32),
        map_x,
        map_y,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )


def _warp_rgba_premultiplied(
    rgba: np.ndarray,
    map_x: np.ndarray,
    map_y: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    rgb = np.ascontiguousarray(rgba[..., :3], dtype=np.float32)
    alpha = np.ascontiguousarray(rgba[..., 3], dtype=np.float32)

    alpha01 = alpha / 255.0
    prem = rgb * alpha01[..., None]

    prem_w = cv2.remap(
        prem,
        map_x,
        map_y,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    alpha_w = cv2.remap(
        alpha,
        map_x,
        map_y,
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    alpha_w = np.clip(alpha_w, 0.0, 255.0)
    alpha01_w = alpha_w / 255.0

    rgb_w = np.zeros_like(prem_w, dtype=np.float32)
    valid = alpha01_w > 1e-6
    rgb_w[valid] = prem_w[valid] / alpha01_w[valid, None]
    np.clip(rgb_w, 0.0, 255.0, out=rgb_w)

    return rgb_w, alpha_w


def _flow_image(rgba: np.ndarray) -> np.ndarray:
    rgb = np.ascontiguousarray(rgba[..., :3])
    alpha = rgba[..., 3].astype(np.float32, copy=False)

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    weighted = gray * (alpha / 255.0)

    # Add a low-amplitude silhouette component so alpha contours guide the flow
    # even where the interior artwork is white or low contrast.
    silhouette = alpha * 0.10
    out = weighted + silhouette
    out[alpha <= 1.0] = 0.0

    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def _calc_flow(img0: np.ndarray, img1: np.ndarray) -> np.ndarray:
    if img0.shape != img1.shape:
        img1 = cv2.resize(
            img1,
            (img0.shape[1], img0.shape[0]),
            interpolation=cv2.INTER_LINEAR,
        )

    img0 = np.ascontiguousarray(img0, dtype=np.uint8)
    img1 = np.ascontiguousarray(img1, dtype=np.uint8)
    h, w = img0.shape[:2]

    for preset_name in (
        "DISOPTICAL_FLOW_PRESET_FAST",
        "DISOPTICAL_FLOW_PRESET_MEDIUM",
    ):
        preset = getattr(cv2, preset_name, None)
        if preset is None:
            continue

        try:
            dis = cv2.DISOpticalFlow_create(preset)
            flow = np.zeros((h, w, 2), dtype=np.float32)
            result = dis.calc(img0, img1, flow)
            if result is not None:
                flow = np.asarray(result, dtype=np.float32)
            if flow.shape != (h, w, 2):
                flow = np.asarray(flow, dtype=np.float32).reshape(h, w, 2)

            flow = np.nan_to_num(
                flow,
                nan=0.0,
                posinf=0.0,
                neginf=0.0,
            ).astype(np.float32, copy=False)

            flow[..., 0] = np.clip(flow[..., 0], -float(w), float(w))
            flow[..., 1] = np.clip(flow[..., 1], -float(h), float(h))
            return np.ascontiguousarray(flow, dtype=np.float32)
        except Exception:
            continue

    return np.zeros((h, w, 2), dtype=np.float32)


def _flow_confidence(
    flow_fwd: np.ndarray,
    flow_bwd: np.ndarray,
    grid_x: np.ndarray,
    grid_y: np.ndarray,
    source_is_a: bool,
) -> np.ndarray:
    if source_is_a:
        qx = grid_x + flow_fwd[..., 0]
        qy = grid_y + flow_fwd[..., 1]
        bx = _remap_float(flow_bwd[..., 0], qx, qy)
        by = _remap_float(flow_bwd[..., 1], qx, qy)
        err = np.hypot(flow_fwd[..., 0] + bx, flow_fwd[..., 1] + by)
    else:
        qx = grid_x + flow_bwd[..., 0]
        qy = grid_y + flow_bwd[..., 1]
        fx = _remap_float(flow_fwd[..., 0], qx, qy)
        fy = _remap_float(flow_fwd[..., 1], qx, qy)
        err = np.hypot(flow_bwd[..., 0] + fx, flow_bwd[..., 1] + fy)

    conf = np.exp(-err / 4.0)
    return np.clip(conf, 0.0, 1.0).astype(np.float32)


def _build_warp_maps(
    grid_x: np.ndarray,
    grid_y: np.ndarray,
    flow_ab: np.ndarray,
    flow_ba: np.ndarray,
    mask_a: np.ndarray,
    mask_b: np.ndarray,
    u: float,
    for_a: bool,
) -> tuple[np.ndarray, np.ndarray]:
    if for_a:
        # Destination lies in A's source support: sample A with inverse A->B flow.
        ax = grid_x - u * flow_ab[..., 0]
        ay = grid_y - u * flow_ab[..., 1]
        # Destination lies in B's target support: sample A using B->A flow.
        bx = grid_x + u * flow_ba[..., 0]
        by = grid_y + u * flow_ba[..., 1]
    else:
        t = 1.0 - u
        # Destination lies in A's support: sample B using A->B flow.
        ax = grid_x + t * flow_ab[..., 0]
        ay = grid_y + t * flow_ab[..., 1]
        # Destination lies in B's source support: sample B with inverse B->A flow.
        bx = grid_x - t * flow_ba[..., 0]
        by = grid_y - t * flow_ba[..., 1]

    both = mask_a & mask_b
    only_a = mask_a & ~mask_b
    only_b = mask_b & ~mask_a

    map_x = grid_x.copy()
    map_y = grid_y.copy()

    map_x[only_a] = ax[only_a]
    map_y[only_a] = ay[only_a]
    map_x[only_b] = bx[only_b]
    map_y[only_b] = by[only_b]
    map_x[both] = 0.5 * (ax[both] + bx[both])
    map_y[both] = 0.5 * (ay[both] + by[both])

    return (
        np.ascontiguousarray(map_x, dtype=np.float32),
        np.ascontiguousarray(map_y, dtype=np.float32),
    )


def _solidify_alpha(alpha_blend: np.ndarray) -> np.ndarray:
    ab = np.clip(alpha_blend, 0.0, 255.0).astype(np.float32, copy=False)

    seed = (ab > 16.0).astype(np.uint8) * 255
    eroded = cv2.erode(seed, _KERNEL_3, iterations=1)

    out = ab.copy()
    out[(eroded > 0) | (ab > 155.0)] = 255.0
    out[out < 3.0] = 0.0

    return np.clip(np.rint(out), 0.0, 255.0).astype(np.uint8)


def _blend_rgba_pair(
    frame0: np.ndarray,
    frame1: np.ndarray,
    t: float,
) -> np.ndarray:
    f0 = _as_rgba(frame0)
    f1 = _as_rgba(frame1)

    if f0.shape != f1.shape:
        f1 = _as_rgba(
            cv2.resize(
                f1,
                (f0.shape[1], f0.shape[0]),
                interpolation=cv2.INTER_LINEAR,
            )
        )

    t = _clamp01(t)
    if t <= 1e-7:
        return f0
    if t >= 1.0 - 1e-7:
        return f1

    a0 = f0[..., 3].astype(np.float32, copy=False)
    a1 = f1[..., 3].astype(np.float32, copy=False)
    w0 = 1.0 - t
    w1 = t

    alpha = w0 * a0 + w1 * a1
    num = (
        f0[..., :3].astype(np.float32, copy=False) * (a0[..., None] * w0)
        + f1[..., :3].astype(np.float32, copy=False) * (a1[..., None] * w1)
    )

    rgb = np.zeros_like(num, dtype=np.float32)
    valid = alpha > 1e-6
    rgb[valid] = num[valid] / alpha[valid, None]
    np.clip(rgb, 0.0, 255.0, out=rgb)

    rgb_u8 = np.clip(np.rint(rgb), 0.0, 255.0).astype(np.uint8)
    alpha_u8 = np.clip(np.rint(alpha), 0.0, 255.0).astype(np.uint8)
    rgb_u8[alpha_u8 == 0] = 0

    return np.ascontiguousarray(np.dstack((rgb_u8, alpha_u8)))


class DensePoseInterpolator:
    def __init__(self, steps: int = 10):
        self.steps = max(1, int(steps))
        self._cache: dict[tuple[str, str], list[np.ndarray]] = {}

    def _compute_pair(
        self,
        frame_a: np.ndarray,
        frame_b: np.ndarray,
    ) -> list[np.ndarray]:
        fa = _as_rgba(frame_a)
        fb = _as_rgba(frame_b)

        if fa.shape != fb.shape:
            fb = _as_rgba(
                cv2.resize(
                    fb,
                    (fa.shape[1], fa.shape[0]),
                    interpolation=cv2.INTER_LINEAR,
                )
            )

        h, w = fa.shape[:2]

        flow_ab = _calc_flow(_flow_image(fa), _flow_image(fb))
        flow_ba = _calc_flow(_flow_image(fb), _flow_image(fa))

        grid_x, grid_y = np.meshgrid(
            np.arange(w, dtype=np.float32),
            np.arange(h, dtype=np.float32),
        )

        mask_a = fa[..., 3] > 8
        mask_b = fb[..., 3] > 8

        conf_a = _flow_confidence(
            flow_ab,
            flow_ba,
            grid_x,
            grid_y,
            True,
        )
        conf_b = _flow_confidence(
            flow_ab,
            flow_ba,
            grid_x,
            grid_y,
            False,
        )

        sequence: list[np.ndarray] = [fa]

        for k in range(1, self.steps):
            u = k / float(self.steps)

            map_ax, map_ay = _build_warp_maps(
                grid_x,
                grid_y,
                flow_ab,
                flow_ba,
                mask_a,
                mask_b,
                u,
                True,
            )
            map_bx, map_by = _build_warp_maps(
                grid_x,
                grid_y,
                flow_ab,
                flow_ba,
                mask_a,
                mask_b,
                u,
                False,
            )

            wa_rgb, wa_alpha = _warp_rgba_premultiplied(fa, map_ax, map_ay)
            wb_rgb, wb_alpha = _warp_rgba_premultiplied(fb, map_bx, map_by)

            conf_a_w = np.clip(
                _remap_float(conf_a, map_ax, map_ay),
                0.0,
                1.0,
            )
            conf_b_w = np.clip(
                _remap_float(conf_b, map_bx, map_by),
                0.0,
                1.0,
            )

            s = smootherstep(u)
            base_a = 1.0 - s
            base_b = s

            alpha_a01 = np.clip(wa_alpha / 255.0, 0.0, 1.0)
            alpha_b01 = np.clip(wb_alpha / 255.0, 0.0, 1.0)

            # Alpha-aware bidirectional weights: background side contributes
            # nothing, so RGB never darkens from transparent black pixels.
            weight_a = base_a * alpha_a01 * (0.12 + 0.88 * conf_a_w)
            weight_b = base_b * alpha_b01 * (0.12 + 0.88 * conf_b_w)

            den = weight_a + weight_b
            rgb = np.zeros((h, w, 3), dtype=np.float32)
            valid = den > 1e-7
            rgb[valid] = (
                wa_rgb[valid] * weight_a[valid, None]
                + wb_rgb[valid] * weight_b[valid, None]
            ) / den[valid, None]
            np.clip(rgb, 0.0, 255.0, out=rgb)

            alpha_blend = (1.0 - u) * wa_alpha + u * wb_alpha
            alpha_out = _solidify_alpha(alpha_blend)

            rgb_out = np.clip(np.rint(rgb), 0.0, 255.0).astype(np.uint8)
            rgb_out[alpha_out == 0] = 0

            sequence.append(
                np.ascontiguousarray(np.dstack((rgb_out, alpha_out)))
            )

        sequence.append(fb)
        return sequence

    def precompute_pairs(
        self,
        frames: dict[str, np.ndarray],
        pairs: list[tuple[str, str]],
    ) -> None:
        for key_a, key_b in pairs:
            if key_a == key_b:
                continue
            if key_a not in frames:
                raise KeyError(f"frame not found: {key_a!r}")
            if key_b not in frames:
                raise KeyError(f"frame not found: {key_b!r}")

            self._cache[(key_a, key_b)] = self._compute_pair(
                frames[key_a],
                frames[key_b],
            )

    def _sample_sequence(
        self,
        sequence: list[np.ndarray],
        u: float,
    ) -> np.ndarray:
        n = len(sequence) - 1
        if n <= 0:
            return sequence[0]
        if u <= 0.0:
            return sequence[0]
        if u >= 1.0:
            return sequence[-1]

        pos = u * n
        idx = min(n, max(0, int(round(pos))))
        return sequence[idx]

    def sample(
        self,
        frames: dict[str, np.ndarray],
        key_a: str,
        key_b: str,
        u: float,
    ) -> np.ndarray:
        try:
            u = float(u)
        except (TypeError, ValueError):
            u = 0.0

        if not math.isfinite(u):
            u = 0.0 if (math.isnan(u) or u < 0.0) else 1.0
        u = _clamp01(u)

        if key_a == key_b:
            return _as_rgba(frames[key_a])

        if u <= 0.0:
            return _as_rgba(frames[key_a])
        if u >= 1.0:
            return _as_rgba(frames[key_b])

        sequence = self._cache.get((key_a, key_b))
        if sequence is None:
            reverse_sequence = self._cache.get((key_b, key_a))
            if reverse_sequence is not None:
                return self._sample_sequence(reverse_sequence, 1.0 - u)

            if key_a not in frames:
                raise KeyError(f"frame not found: {key_a!r}")
            if key_b not in frames:
                raise KeyError(f"frame not found: {key_b!r}")

            sequence = self._compute_pair(frames[key_a], frames[key_b])
            self._cache[(key_a, key_b)] = sequence

        return self._sample_sequence(sequence, u)