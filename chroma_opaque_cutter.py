"""Opaque sprite extraction and solidity auditing utilities."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

__all__ = [
    "extract_solid_sprite_rgba",
    "slice_sheet_grid",
    "audit_sprite_solidity",
]

_WHITE_TOL = 30
_MIN_SPECK_AREA = 65
_CROP_ALPHA_THRESHOLD = 12
_CROP_MARGIN = 6

_ELLIPSE_3 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
_ELLIPSE_5 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
_ELLIPSE_7 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
_ELLIPSE_9 = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))


def _normalize_out_size(out_size: tuple[int, int] | None) -> tuple[int, int] | None:
    if out_size is None:
        return None
    if not isinstance(out_size, (tuple, list)) or len(out_size) != 2:
        raise ValueError("out_size must be a (width, height) pair")
    ow, oh = int(out_size[0]), int(out_size[1])
    if ow <= 0 or oh <= 0:
        raise ValueError("out_size dimensions must be positive")
    return ow, oh


def _detect_background_mode(bgr: np.ndarray) -> str:
    h, w = bgr.shape[:2]
    patch = min(8, h, w)
    corners = [
        bgr[:patch, :patch],
        bgr[:patch, w - patch : w],
        bgr[h - patch : h, :patch],
        bgr[h - patch : h, w - patch : w],
    ]
    samples = np.concatenate([p.reshape(-1, 3) for p in corners], axis=0)
    med = np.median(samples, axis=0)
    b_med, g_med, r_med = float(med[0]), float(med[1]), float(med[2])
    if g_med > r_med + 40.0 and g_med > b_med + 40.0:
        return "green"
    return "white"


def _border_connected(mask: np.ndarray, connectivity: int = 4) -> np.ndarray:
    m = (mask > 0).astype(np.uint8)
    if m.size == 0:
        return np.zeros(mask.shape, dtype=bool)

    num, labels, _, _ = cv2.connectedComponentsWithStats(
        m, connectivity=connectivity, ltype=cv2.CV_32S
    )
    if num <= 1:
        return np.zeros(mask.shape, dtype=bool)

    border = np.concatenate(
        (labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1])
    )
    border_labels = np.unique(border)
    border_labels = border_labels[border_labels > 0]
    if border_labels.size == 0:
        return np.zeros(mask.shape, dtype=bool)

    keep = np.zeros(num, dtype=bool)
    keep[border_labels] = True
    return keep[labels]


def _remove_small_specks(fg: np.ndarray, min_area: int) -> np.ndarray:
    if not np.any(fg):
        return fg.copy()

    num, labels, stats, _ = cv2.connectedComponentsWithStats(
        (fg > 0).astype(np.uint8), connectivity=8, ltype=cv2.CV_32S
    )
    keep = stats[:, cv2.CC_STAT_AREA] >= min_area
    if keep.size:
        keep[0] = False
    return np.where(keep[labels], 255, 0).astype(np.uint8)


def _enclosed_zero_mask(fg: np.ndarray) -> np.ndarray:
    zero = fg == 0
    return zero & ~_border_connected(zero, connectivity=4)


def _fill_enclosed_holes(fg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    holes = _enclosed_zero_mask(fg)
    out = fg.copy()
    out[holes] = 255
    return out, holes


def _seal_bottom_chest(
    fg: np.ndarray, dark_ink: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    empty_added = np.zeros(fg.shape, dtype=bool)
    ys, xs = np.nonzero(fg)
    if ys.size == 0:
        return fg, empty_added

    y0, y1 = int(ys.min()), int(ys.max())
    x0, x1 = int(xs.min()), int(xs.max())
    bh = y1 - y0 + 1
    bw = x1 - x0 + 1
    if bh < 12 or bw < 8:
        return fg, empty_added

    zone_h = max(1, int(np.ceil(bh * 0.12)))
    zy0 = max(y0, y1 - zone_h + 1)

    # Bottom dark-ink contacts are used so a missing black bottom stroke is
    # still detected even when a white chest fill remains foreground.
    contact_mask = (fg > 0) & (dark_ink > 0)
    sub = contact_mask[zy0 : y1 + 1, x0 : x1 + 1]
    col_has = sub.any(axis=0)
    idx = np.flatnonzero(col_has)
    if idx.size < 2:
        return fg, empty_added

    cuts = np.flatnonzero(np.diff(idx) > 1)
    if cuts.size == 0:
        return fg, empty_added

    first_run = idx[: int(cuts[0]) + 1]
    last_run = idx[int(cuts[-1]) + 1 :]

    def bottom_contact(cols_rel: np.ndarray) -> tuple[int, np.ndarray] | None:
        abs_cols = x0 + cols_rel
        region = contact_mask[zy0 : y1 + 1][:, abs_cols]
        rr, cc = np.nonzero(region)
        if rr.size == 0:
            return None
        rmax = int(rr.max())
        return zy0 + rmax, abs_cols[cc[rr == rmax]]

    left = bottom_contact(first_run)
    right = bottom_contact(last_run)
    if left is None or right is None:
        return fg, empty_added

    y_left, xs_left = left
    y_right, xs_right = right
    x_left = int(xs_left.max())
    x_right = int(xs_right.min())
    if x_left >= x_right:
        return fg, empty_added

    span = x_right - x_left - 1
    if span < 1 or span > 16:
        return fg, empty_added

    y_above = min(y_left, y_right) - 1
    if y_above <= y0:
        return fg, empty_added

    dark_above = dark_ink[y0 : y_above + 1, x_left : x_right + 1] > 0
    dark_cols = dark_above.any(axis=0)
    core = dark_cols[1:-1] if dark_cols.size > 2 else dark_cols
    if core.size == 0:
        return fg, empty_added
    if float(np.count_nonzero(core)) / float(core.size) < 0.25:
        return fg, empty_added

    cand = fg.copy()
    cv2.line(
        cand,
        (x_left, y_left),
        (x_right, y_right),
        255,
        thickness=3,
        lineType=cv2.LINE_8,
    )
    added = (cand > 0) & (fg == 0)
    if not np.any(added):
        return fg, empty_added
    return cand, added


def _propagate_foreground_colors(
    bgr: np.ndarray, fg_mask: np.ndarray, steps: int = 2
) -> np.ndarray:
    out = bgr.copy()
    known = fg_mask.astype(bool)
    if not known.any():
        return out

    h, w = known.shape
    offsets = (
        (-1, 0),
        (1, 0),
        (0, -1),
        (0, 1),
        (-1, -1),
        (-1, 1),
        (1, -1),
        (1, 1),
    )

    for _ in range(steps):
        if known.all():
            break
        prev = known
        updated = prev.copy()

        for dy, dx in offsets:
            y_start = max(0, -dy)
            y_end = min(h, h - dy)
            x_start = max(0, -dx)
            x_end = min(w, w - dx)
            if y_start >= y_end or x_start >= x_end:
                continue

            dst_slice = (slice(y_start, y_end), slice(x_start, x_end))
            src_slice = (
                slice(y_start + dy, y_end + dy),
                slice(x_start + dx, x_end + dx),
            )

            need = (~updated[dst_slice]) & prev[src_slice]
            if not np.any(need):
                continue

            dst_view = out[dst_slice]
            src_view = out[src_slice]
            dst_view[need] = src_view[need]
            out[dst_slice] = dst_view

            upd_view = updated[dst_slice]
            upd_view[need] = True
            updated[dst_slice] = upd_view

        if np.array_equal(updated, known):
            break
        known = updated

    return out


def _resize_rgba_clean(rgba: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    h, w = rgba.shape[:2]
    if w == new_w and h == new_h:
        return rgba.copy()

    alpha = rgba[..., 3].astype(np.float32) / 255.0
    rgb = rgba[..., :3].astype(np.float32)
    premult = rgb * alpha[..., None]

    interpolation = (
        cv2.INTER_AREA if (new_w < w or new_h < h) else cv2.INTER_LINEAR
    )
    resized_alpha = cv2.resize(alpha, (new_w, new_h), interpolation=interpolation)
    resized_premult = cv2.resize(
        premult, (new_w, new_h), interpolation=interpolation
    )

    resized_alpha = np.clip(resized_alpha, 0.0, 1.0)
    resized_rgb = np.zeros_like(resized_premult)
    valid = resized_alpha > 1e-6
    if np.any(valid):
        resized_rgb[valid] = resized_premult[valid] / resized_alpha[valid, None]
    resized_rgb = np.clip(resized_rgb, 0.0, 255.0)

    out = np.empty((new_h, new_w, 4), dtype=np.uint8)
    out[..., :3] = np.rint(resized_rgb).astype(np.uint8)
    out[..., 3] = np.clip(
        np.rint(resized_alpha * 255.0), 0, 255
    ).astype(np.uint8)
    return out


def _crop_rgba_with_margin(
    rgba: np.ndarray, margin: int = 6, threshold: int = 12
) -> np.ndarray:
    alpha = rgba[..., 3]
    ys, xs = np.nonzero(alpha > threshold)
    if ys.size == 0:
        return np.zeros((1, 1, 4), dtype=np.uint8)

    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    core = rgba[y0:y1, x0:x1]

    ch, cw = core.shape[:2]
    out = np.zeros((ch + 2 * margin, cw + 2 * margin, 4), dtype=np.uint8)
    out[margin : margin + ch, margin : margin + cw] = core
    return out


def _fit_rgba_to_size(rgba: np.ndarray, out_size: tuple[int, int]) -> np.ndarray:
    ow, oh = out_size
    h, w = rgba.shape[:2]
    if h <= 0 or w <= 0:
        return np.zeros((oh, ow, 4), dtype=np.uint8)

    scale = min(ow / float(w), oh / float(h))
    new_w = max(1, min(ow, int(round(w * scale))))
    new_h = max(1, min(oh, int(round(h * scale))))

    resized = _resize_rgba_clean(rgba, new_w, new_h)
    canvas = np.zeros((oh, ow, 4), dtype=np.uint8)
    x = (ow - new_w) // 2
    y = (oh - new_h) // 2
    canvas[y : y + new_h, x : x + new_w] = resized
    return canvas


def _save_rgba_png(path: Path, rgba: np.ndarray) -> None:
    # OpenCV expects BGRA channel order for 4-channel PNG encoding.
    bgra = np.ascontiguousarray(rgba[..., [2, 1, 0, 3]])
    ok, encoded = cv2.imencode(".png", bgra)
    if not ok:
        raise OSError(f"Failed to encode PNG: {path}")
    encoded.tofile(str(path))


def extract_solid_sprite_rgba(
    bgr_cell: np.ndarray,
    mode: str = "auto",
    trim: bool = True,
    out_size: tuple[int, int] | None = None,
) -> np.ndarray:
    if not isinstance(bgr_cell, np.ndarray):
        raise TypeError("bgr_cell must be a numpy.ndarray")
    if bgr_cell.dtype != np.uint8:
        raise TypeError("bgr_cell must have dtype uint8")
    if bgr_cell.ndim != 3 or bgr_cell.shape[2] != 3:
        raise ValueError("bgr_cell must have shape (H, W, 3)")
    if bgr_cell.size == 0:
        raise ValueError("bgr_cell must not be empty")
    if not isinstance(mode, str):
        raise ValueError("mode must be 'auto', 'white', or 'green'")

    out_wh = _normalize_out_size(out_size)
    work = np.ascontiguousarray(bgr_cell)

    if out_wh is not None and not trim:
        work = cv2.resize(work, out_wh, interpolation=cv2.INTER_AREA)

    h, w = work.shape[:2]
    mode_l = mode.strip().lower()
    if mode_l == "auto":
        mode_l = _detect_background_mode(work)
    elif mode_l not in ("white", "green"):
        raise ValueError("mode must be 'auto', 'white', or 'green'")

    blue = work[..., 0]
    green = work[..., 1]
    red = work[..., 2]

    protect_olive = np.zeros((h, w), dtype=bool)

    if mode_l == "white":
        white_candidate = (
            (blue >= 255 - _WHITE_TOL)
            & (green >= 255 - _WHITE_TOL)
            & (red >= 255 - _WHITE_TOL)
        )
        bg_mask = _border_connected(white_candidate, connectivity=4)
    else:
        g_excess = green.astype(np.float32) - np.maximum(red, blue).astype(
            np.float32
        )
        hsv = cv2.cvtColor(work, cv2.COLOR_BGR2HSV)
        hsv_green = (
            (hsv[..., 0] >= 34)
            & (hsv[..., 0] <= 92)
            & (hsv[..., 1] >= 55)
            & (hsv[..., 2] >= 55)
        )
        protect_olive = (red.astype(np.int16) > 65) & (
            (green.astype(np.int16) - red.astype(np.int16)) < 48
        )
        green_candidate = (
            (g_excess > 28.0) & hsv_green & (~protect_olive)
        )
        bg_mask = _border_connected(green_candidate, connectivity=4)

    fg = np.where(bg_mask, 0, 255).astype(np.uint8)
    fg = _remove_small_specks(fg, _MIN_SPECK_AREA)

    max_channel = np.maximum(np.maximum(blue, green), red)
    dark_ink = ((max_channel < 105).astype(np.uint8) * 255)

    bridge_mask = np.zeros((h, w), dtype=bool)
    filled_holes = np.zeros((h, w), dtype=bool)

    if np.any(fg):
        closed = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, _ELLIPSE_9)
        near_ink = cv2.dilate(dark_ink, _ELLIPSE_9) > 0
        bridge_mask = (closed > 0) & (fg == 0) & near_ink
        if np.any(bridge_mask):
            fg[bridge_mask] = 255

        fg, bottom_added = _seal_bottom_chest(fg, dark_ink)
        bridge_mask |= bottom_added
        fg, filled_holes = _fill_enclosed_holes(fg)

    out_bgr = work.copy()

    if np.any(bridge_mask):
        dark_pixels = work[dark_ink > 0]
        if dark_pixels.size > 0:
            ink_color = np.rint(np.median(dark_pixels, axis=0)).astype(
                np.uint8
            )
        else:
            ink_color = np.array([28, 28, 28], dtype=np.uint8)
        out_bgr[bridge_mask] = ink_color

    if mode_l == "green" and np.any(filled_holes):
        inpaint_mask = (filled_holes & ~bridge_mask).astype(np.uint8) * 255
        if np.any(inpaint_mask):
            out_bgr = cv2.inpaint(
                out_bgr, inpaint_mask, 3, cv2.INPAINT_TELEA
            )

    if mode_l == "green" and np.any(fg):
        fg_dilated = cv2.dilate(fg, _ELLIPSE_7) > 0
        fg_eroded = cv2.erode(fg, _ELLIPSE_7) > 0
        edge_band = fg_dilated & (~fg_eroded)

        current_g = out_bgr[..., 1].astype(np.float32)
        current_r = out_bgr[..., 2].astype(np.float32)
        current_b = out_bgr[..., 0].astype(np.float32)
        current_excess = current_g - np.maximum(current_r, current_b)

        clamp_mask = (
            edge_band
            & (current_excess > 8.0)
            & (~protect_olive)
        )
        if np.any(clamp_mask):
            g16 = out_bgr[..., 1].astype(np.int16)
            r16 = out_bgr[..., 2].astype(np.int16)
            b16 = out_bgr[..., 0].astype(np.int16)
            limit = (r16 + b16) // 2 + 6
            new_g = np.minimum(g16, limit)

            green_channel = out_bgr[..., 1].copy()
            green_channel[clamp_mask] = np.clip(
                new_g[clamp_mask], 0, 255
            ).astype(np.uint8)
            out_bgr[..., 1] = green_channel

    # Copy foreground edge color into the short transparent fringe so later
    # resampling cannot pull white/green background RGB into the silhouette.
    out_bgr = _propagate_foreground_colors(out_bgr, fg > 0, steps=2)

    alpha = cv2.GaussianBlur(
        fg,
        (5, 5),
        0.9,
        sigmaY=0.9,
        borderType=cv2.BORDER_CONSTANT,
    )
    interior = cv2.erode(fg, _ELLIPSE_3, iterations=1)
    alpha[interior > 0] = 255

    rgba = np.empty((h, w, 4), dtype=np.uint8)
    rgba[..., 0] = out_bgr[..., 2]
    rgba[..., 1] = out_bgr[..., 1]
    rgba[..., 2] = out_bgr[..., 0]
    rgba[..., 3] = alpha

    if trim:
        rgba = _crop_rgba_with_margin(
            rgba, _CROP_MARGIN, _CROP_ALPHA_THRESHOLD
        )

    if trim and out_wh is not None:
        rgba = _fit_rgba_to_size(rgba, out_wh)

    return rgba


def slice_sheet_grid(
    sheet_path: str | Path,
    cols: int,
    rows: int,
    names: list[str],
    out_dir: str | Path,
    trim: bool = True,
    out_size: tuple[int, int] | None = None,
    mode: str = "auto",
) -> dict[str, Path]:
    cols = int(cols)
    rows = int(rows)
    if cols <= 0 or rows <= 0:
        raise ValueError("cols and rows must be positive")

    cell_count = cols * rows
    if len(names) < cell_count:
        raise ValueError("names contains fewer entries than rows * cols")

    sheet_file = Path(sheet_path)
    raw = np.fromfile(str(sheet_file), dtype=np.uint8)
    if raw.size == 0:
        raise ValueError(f"Empty or unreadable image: {sheet_file}")

    image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Failed to decode image: {sheet_file}")

    h, w = image.shape[:2]
    if rows > h or cols > w:
        raise ValueError("rows/cols exceed sheet dimensions")

    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Path] = {}
    name_index = 0
    trim_px = 4

    for r in range(rows):
        y0 = (r * h) // rows
        y1 = ((r + 1) * h) // rows
        for c in range(cols):
            x0 = (c * w) // cols
            x1 = ((c + 1) * w) // cols
            if y1 <= y0 or x1 <= x0:
                raise ValueError("Invalid sheet cell dimensions")

            cell = image[y0:y1, x0:x1]
            ch, cw = cell.shape[:2]
            if ch > 2 * trim_px and cw > 2 * trim_px:
                cell = cell[trim_px : ch - trim_px, trim_px : cw - trim_px]

            rgba = extract_solid_sprite_rgba(
                cell, mode=mode, trim=trim, out_size=out_size
            )

            name = names[name_index]
            name_index += 1
            saved_path = output_dir / f"{name}.png"
            _save_rgba_png(saved_path, rgba)
            result[name] = saved_path

    return result


def audit_sprite_solidity(rgba: np.ndarray) -> dict:
    if not isinstance(rgba, np.ndarray):
        raise TypeError("rgba must be a numpy.ndarray")
    if rgba.ndim != 3 or rgba.shape[2] < 4:
        raise ValueError("rgba must have shape (H, W, 4)")
    if rgba.dtype != np.uint8:
        raise TypeError("rgba must have dtype uint8")

    alpha = rgba[..., 3]

    core_input = (alpha > 16).astype(np.uint8) * 255
    core_mask = cv2.erode(core_input, _ELLIPSE_5, iterations=1)

    solid_input = (alpha > 128).astype(np.uint8) * 255
    eroded_4px = cv2.erode(solid_input, _ELLIPSE_9, iterations=1)

    hull_core = np.zeros_like(eroded_4px)
    contours, _ = cv2.findContours(
        eroded_4px, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )
    if contours:
        cv2.drawContours(
            hull_core, contours, -1, 255, thickness=cv2.FILLED
        )

    interior_semi_transparent = int(
        np.count_nonzero((hull_core > 0) & (alpha < 250))
    )
    opaque_px = int(np.count_nonzero(alpha >= 250))
    core_px = int(np.count_nonzero(core_mask > 0))
    checked_px = int(np.count_nonzero(hull_core > 0))

    if checked_px > 0:
        solid_ratio = 1.0 - (
            float(interior_semi_transparent) / float(checked_px)
        )
        solid_ratio = max(0.0, min(1.0, solid_ratio))
    else:
        solid_ratio = 1.0 if opaque_px > 0 else 0.0

    return {
        "opaque_px": opaque_px,
        "core_px": core_px,
        "interior_semi_transparent": interior_semi_transparent,
        "solid_ratio": float(solid_ratio),
    }