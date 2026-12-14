import math

import cv2
import numpy as np

__all__ = [
    "CurtainClothSolver",
    "deform_curtain_60fps",
    "MerleCollieActor",
    "render_smash_particles",
]

_TWO_PI = 2.0 * math.pi


def _clamp01(value: float) -> float:
    if value <= 0.0:
        return 0.0
    if value >= 1.0:
        return 1.0
    return float(value)


def _smoothstep(value: float) -> float:
    u = _clamp01(value)
    return u * u * (3.0 - 2.0 * u)


def _smootherstep(value: float) -> float:
    u = _clamp01(value)
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def _ease_out_back(value: float, s: float = 1.65) -> float:
    u = _clamp01(value)
    t = u - 1.0
    return 1.0 + (s + 1.0) * t * t * t + s * t * t


class CurtainClothSolver:
    _ROI_X_FRACTION = 0.46
    _IMPACT_CX = 0.54
    _IMPACT_CY = -0.02
    _BASE_RX = 0.25
    _BASE_RY = 0.27

    def __init__(self) -> None:
        self._grid_cache: dict[
            tuple[int, int],
            tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
        ] = {}
        self._aux_cache: dict[tuple[int, int], dict[str, object]] = {}

    def _shape_data(
        self, h: int, w: int
    ) -> tuple[
        tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
        dict[str, object],
    ]:
        key = (h, w)
        grid = self._grid_cache.get(key)

        if grid is None:
            xs = np.arange(w, dtype=np.float32)
            ys = np.arange(h, dtype=np.float32)
            gx, gy = np.meshgrid(xs, ys)

            half_w = float(max((w - 1) * 0.5, 1.0))
            half_h = float(max((h - 1) * 0.5, 1.0))
            xn = (
                (gx - np.float32((w - 1) * 0.5)) / np.float32(half_w)
            ).astype(np.float32, copy=False)
            yn = (
                (gy - np.float32((h - 1) * 0.5)) / np.float32(half_h)
            ).astype(np.float32, copy=False)

            grid = (
                gy.astype(np.float32, copy=False),
                gx.astype(np.float32, copy=False),
                yn,
                xn,
            )
            self._grid_cache[key] = grid

        aux = self._aux_cache.get(key)
        if aux is None:
            gy, gx, yn, xn = grid

            profile_1d = np.linspace(0.08, 1.0, num=h, dtype=np.float32)
            profile_1d = (profile_1d ** np.float32(1.35)).astype(
                np.float32, copy=False
            )
            sway_2d = np.broadcast_to(profile_1d[:, None], (h, w)).astype(
                np.float32, copy=True
            )

            map_x = np.empty((h, w), dtype=np.float32)
            map_y = np.empty((h, w), dtype=np.float32)

            x0 = int(math.floor(max(0.0, (w - 1) * self._ROI_X_FRACTION)))
            x0 = max(0, min(w - 1, x0))

            xr = xn[:, x0:]
            yr = yn[:, x0:]

            relx = (xr - np.float32(self._IMPACT_CX)).astype(
                np.float32, copy=False
            )
            rely = (yr - np.float32(self._IMPACT_CY)).astype(
                np.float32, copy=False
            )

            inv_rx = np.float32(1.0 / self._BASE_RX)
            inv_ry = np.float32(1.0 / self._BASE_RY)
            radial = np.sqrt(
                (relx * inv_rx) ** 2 + (rely * inv_ry) ** 2
            ).astype(np.float32, copy=False)

            panel_u = np.clip(
                (xr - np.float32(0.0)) * np.float32(1.0 / 0.32),
                np.float32(0.0),
                np.float32(1.0),
            )
            panel = (
                panel_u
                * panel_u
                * (np.float32(3.0) - np.float32(2.0) * panel_u)
            ).astype(np.float32, copy=False)

            phase_1 = radial * np.float32(25.0)
            phase_2 = (
                relx * np.float32(17.0)
                + rely * np.float32(11.0)
                + np.float32(0.45)
            )
            phase_3 = (
                relx * np.float32(31.0)
                - rely * np.float32(14.0)
                + np.float32(1.15)
            )

            sin_1 = np.sin(phase_1)
            cos_1 = np.cos(phase_1)
            sin_2 = np.sin(phase_2)
            cos_2 = np.cos(phase_2)
            sin_3 = np.sin(phase_3)
            cos_3 = np.cos(phase_3)

            sin_dx = (
                sin_1 + np.float32(0.55) * sin_2 + np.float32(0.30) * sin_3
            ).astype(np.float32, copy=False)
            cos_dx = (
                cos_1 + np.float32(0.55) * cos_2 + np.float32(0.30) * cos_3
            ).astype(np.float32, copy=False)
            sin_dy = (
                np.float32(0.65) * sin_1
                + np.float32(0.38) * sin_2
                - np.float32(0.42) * sin_3
            ).astype(np.float32, copy=False)
            cos_dy = (
                np.float32(0.65) * cos_1
                + np.float32(0.38) * cos_2
                - np.float32(0.42) * cos_3
            ).astype(np.float32, copy=False)

            aux = {
                "sway_2d": sway_2d,
                "map_x": map_x,
                "map_y": map_y,
                "x0": x0,
                "relx": relx,
                "rely": rely,
                "radial": radial,
                "panel": panel,
                "sin_dx": sin_dx,
                "cos_dx": cos_dx,
                "sin_dy": sin_dy,
                "cos_dy": cos_dy,
                "wave_x": np.empty_like(radial),
                "wave_y": np.empty_like(radial),
                "work": np.empty_like(radial),
                "hole": np.empty(radial.shape, dtype=np.bool_),
            }
            self._aux_cache[key] = aux

        return grid, aux

    def deform(
        self,
        curtain_rgba: np.ndarray,
        t_now: float,
        swing_vel: float,
        smash_age: float,
    ) -> np.ndarray:
        if not isinstance(curtain_rgba, np.ndarray):
            raise TypeError("curtain_rgba must be a numpy.ndarray")

        source = curtain_rgba
        if source.ndim != 3 or source.shape[0] <= 0 or source.shape[1] <= 0:
            return source.copy()

        if source.dtype != np.uint8:
            source = np.clip(source, 0, 255).astype(np.uint8)

        if source.shape[2] == 3:
            alpha = np.full(source.shape[:2], 255, dtype=np.uint8)
            source = np.dstack((source, alpha))
        elif source.shape[2] != 4:
            raise ValueError("curtain_rgba must have 3 or 4 channels")

        h, w = source.shape[:2]
        grid, aux = self._shape_data(h, w)
        gy, gx, _, _ = grid

        try:
            t = float(t_now)
        except (TypeError, ValueError):
            t = 0.0
        if not math.isfinite(t):
            t = 0.0

        try:
            velocity = float(swing_vel)
        except (TypeError, ValueError):
            velocity = 0.0
        if not math.isfinite(velocity):
            velocity = 0.0

        try:
            smash = float(smash_age)
        except (TypeError, ValueError):
            smash = -1.0
        if not math.isfinite(smash):
            smash = -1.0

        time_positive = max(t, 0.0)
        damping_env = 0.42 + 0.58 * math.exp(
            -0.24 * min(time_positive, 100.0)
        )
        velocity_norm = math.tanh(velocity / 420.0)

        sway_angle = (
            0.0120 * damping_env * math.sin(2.55 * t + 0.22)
            + 0.0035
            * (0.55 + 0.45 * damping_env)
            * math.sin(5.15 * t + 0.73)
        )

        # Cloth trails behind a moving curtain and overshoots smoothly.
        sway_angle -= (
            0.0160
            * velocity_norm
            * (0.78 + 0.22 * math.cos(6.30 * t))
        )
        sway_angle -= 0.0035 * velocity_norm * math.cos(9.80 * t + 0.70)

        sway_px = float(w) * sway_angle

        map_x = aux["map_x"]
        map_y = aux["map_y"]
        assert isinstance(map_x, np.ndarray)
        assert isinstance(map_y, np.ndarray)

        np.multiply(
            aux["sway_2d"],
            np.float32(sway_px),
            out=map_x,
        )
        np.add(map_x, gx, out=map_x)
        np.copyto(map_y, gy)

        if smash >= 0.0:
            a = max(0.0, smash)
            opening = 1.0 - math.exp(-7.0 * a)
            scale = 0.03 + 0.97 * opening
            wave_amp = (1.0 - math.exp(-24.0 * a)) * math.exp(-0.95 * a)

            wave_x = aux["wave_x"]
            wave_y = aux["wave_y"]
            work = aux["work"]
            hole = aux["hole"]
            relx = aux["relx"]
            rely = aux["rely"]
            radial = aux["radial"]
            panel = aux["panel"]
            assert isinstance(wave_x, np.ndarray)
            assert isinstance(wave_y, np.ndarray)
            assert isinstance(work, np.ndarray)
            assert isinstance(hole, np.ndarray)
            assert isinstance(relx, np.ndarray)
            assert isinstance(rely, np.ndarray)
            assert isinstance(radial, np.ndarray)
            assert isinstance(panel, np.ndarray)

            phase_x = 26.0 * a
            cos_x = math.cos(phase_x)
            sin_x = math.sin(phase_x)

            np.multiply(
                aux["sin_dx"], np.float32(cos_x), out=wave_x
            )
            np.multiply(
                aux["cos_dx"], np.float32(sin_x), out=work
            )
            np.subtract(wave_x, work, out=wave_x)

            phase_y = 32.0 * a + 0.90
            cos_y = math.cos(phase_y)
            sin_y = math.sin(phase_y)

            np.multiply(
                aux["sin_dy"], np.float32(cos_y), out=wave_y
            )
            np.multiply(
                aux["cos_dy"], np.float32(sin_y), out=work
            )
            np.subtract(wave_y, work, out=wave_y)

            # Wavy tear boundary, fading back to an ellipse as ripples settle.
            hole_wobble = 0.060 * wave_amp
            np.multiply(
                wave_x,
                np.float32(hole_wobble),
                out=work,
            )
            work += np.float32(1.0)
            work *= np.float32(scale)
            np.less(radial, work, out=hole)

            # Stretch the cloth away from the tear so the right panel parts.
            denom = scale + 0.52
            np.divide(
                radial,
                np.float32(denom),
                out=work,
            )
            np.subtract(np.float32(1.0), work, out=work)
            np.clip(
                work,
                np.float32(0.0),
                np.float32(1.0),
                out=work,
            )
            np.multiply(work, work, out=work)
            np.multiply(work, np.float32(scale), out=work)

            x0 = int(aux["x0"])
            roi_x = map_x[:, x0:]
            roi_y = map_y[:, x0:]

            # Horizontal multi-wave displacement.
            np.multiply(
                wave_x,
                np.float32(wave_amp * float(w) * 0.017),
                out=wave_x,
            )
            np.multiply(wave_x, panel, out=wave_x)
            np.add(roi_x, wave_x, out=roi_x)

            # Horizontal stretch away from the impact centre.
            np.multiply(relx, work, out=wave_x)
            np.multiply(wave_x, panel, out=wave_x)
            np.multiply(
                wave_x,
                np.float32(-float(w) * 0.5 * 0.085),
                out=wave_x,
            )
            np.add(roi_x, wave_x, out=roi_x)

            # Vertical multi-wave displacement.
            np.multiply(
                wave_y,
                np.float32(wave_amp * float(h) * 0.012),
                out=wave_y,
            )
            np.multiply(wave_y, panel, out=wave_y)
            np.add(roi_y, wave_y, out=roi_y)

            # Vertical stretch away from the impact centre.
            np.multiply(rely, work, out=wave_y)
            np.multiply(wave_y, panel, out=wave_y)
            np.multiply(
                wave_y,
                np.float32(-float(h) * 0.5 * 0.055),
                out=wave_y,
            )
            np.add(roi_y, wave_y, out=roi_y)

            roi_x[hole] = np.float32(-1.0)
            roi_y[hole] = np.float32(-1.0)

        return cv2.remap(
            source,
            map_x,
            map_y,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )


_DEFAULT_CURTAIN_SOLVER = CurtainClothSolver()


def deform_curtain_60fps(
    curtain_rgba: np.ndarray,
    t_now: float,
    swing_vel: float,
    smash_age: float,
) -> np.ndarray:
    return _DEFAULT_CURTAIN_SOLVER.deform(
        curtain_rgba,
        t_now,
        swing_vel,
        smash_age,
    )


class MerleCollieActor:
    T_START = 1.38
    T_ENTER_END = 2.08
    T_SMASH = 4.50
    T_JUMP_END = 4.88
    T_LOOK_END = 8.56
    T_END = 9.18

    def __init__(self, dog_sprites: dict[str, np.ndarray]) -> None:
        if not isinstance(dog_sprites, dict):
            raise TypeError("dog_sprites must be a dict")

        def pick(*names: str) -> np.ndarray | None:
            for name in names:
                value = dog_sprites.get(name)
                if isinstance(value, np.ndarray) and value.size > 0:
                    return value
            return None

        trot_a = pick("trot_a", "dog_trot_a")
        trot_b = pick("trot_b", "dog_trot_b")
        sit = pick("sit_calm", "dog_sit_calm")
        lookup = pick("lookup_curious", "dog_lookup_curious")

        fallback_calm = pick("dog_calm", "calm")
        fallback_lookup = pick("dog_lookup", "lookup")

        if sit is None:
            sit = fallback_calm
        if lookup is None:
            lookup = fallback_lookup

        if trot_a is None:
            if sit is not None:
                trot_a = sit
            elif fallback_calm is not None:
                trot_a = fallback_calm
            elif lookup is not None:
                trot_a = lookup

        if trot_b is None:
            trot_b = trot_a

        if sit is None:
            if fallback_calm is not None:
                sit = fallback_calm
            elif trot_a is not None:
                sit = trot_a
            elif lookup is not None:
                sit = lookup

        if lookup is None:
            if fallback_lookup is not None:
                lookup = fallback_lookup
            elif sit is not None:
                lookup = sit

        if (
            trot_a is None
            or trot_b is None
            or sit is None
            or lookup is None
        ):
            raise ValueError(
                "dog_sprites must provide trot/sit/lookup poses or "
                "dog_calm/dog_lookup fallback poses"
            )

        self.trot_a = trot_a
        self.trot_b = trot_b
        self.sit_calm = sit
        self.lookup_curious = lookup

    @staticmethod
    def _state(
        sprite: np.ndarray,
        cx: float,
        cy: float,
        scale_x: float,
        scale_y: float,
        angle_deg: float,
        opacity: float,
        bubble_opacity: float,
        bubble_scale: float,
        show_question_bubble: bool = False,
    ) -> dict:
        return {
            "sprite": sprite,
            "cx": float(cx),
            "cy": float(cy),
            "scale_x": float(scale_x),
            "scale_y": float(scale_y),
            "angle_deg": float(angle_deg),
            "opacity": float(opacity),
            "bubble_opacity": float(bubble_opacity),
            "bubble_scale": float(bubble_scale),
            "show_question_bubble": bool(show_question_bubble),
        }

    def _trot_sprite(self, stride_phase: float) -> np.ndarray:
        index = int(math.floor(stride_phase)) & 1
        return self.trot_b if index else self.trot_a

    def evaluate(
        self,
        mt: float,
        home_xy: tuple[float, float] = (478.0, 496.0),
    ) -> dict | None:
        try:
            moment = float(mt)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(moment):
            return None
        if moment < self.T_START or moment > self.T_END:
            return None

        home_x = float(home_xy[0])
        home_y = float(home_xy[1])

        # 1.38 .. 2.08: trot in from the right.
        if moment < self.T_ENTER_END:
            duration = self.T_ENTER_END - self.T_START
            u = _clamp01((moment - self.T_START) / duration)

            offset_x = 175.0 * (1.0 - _smootherstep(u))
            stride = (moment - self.T_START) * 9.5
            sprite = self._trot_sprite(stride)

            hop_wave = 0.5 - 0.5 * math.cos(_TWO_PI * stride)
            fade_in = _smoothstep(_clamp01(u / 0.10))
            fade_out = 1.0 - _smoothstep(
                _clamp01((u - 0.86) / 0.14)
            )
            trot_env = fade_in * fade_out

            hop = 4.8 * hop_wave * trot_env
            body_bob = math.sin(_TWO_PI * stride)
            angle = 2.4 * body_bob * trot_env
            scale_x = 1.0 - 0.012 * hop_wave * trot_env
            scale_y = 1.0 + 0.028 * hop_wave * trot_env

            return self._state(
                sprite=sprite,
                cx=home_x + offset_x,
                cy=home_y - hop,
                scale_x=scale_x,
                scale_y=scale_y,
                angle_deg=angle,
                opacity=1.0,
                bubble_opacity=0.0,
                bubble_scale=0.0,
                show_question_bubble=False,
            )

        # 2.08 .. 4.50: seated, breathing and tilting gently.
        if moment < self.T_SMASH:
            dt = moment - self.T_ENTER_END
            duration = self.T_SMASH - self.T_ENTER_END
            edge_in = _smoothstep(_clamp01(dt / 0.22))
            edge_out = 1.0 - _smoothstep(
                _clamp01((dt - (duration - 0.22)) / 0.22)
            )
            calm_env = edge_in * edge_out

            breath = math.sin(_TWO_PI * dt / 2.10)
            scale_x = 1.0 - 0.006 * breath * calm_env
            scale_y = 1.0 + 0.018 * breath * calm_env
            angle = (
                1.35
                * math.sin(_TWO_PI * dt / 3.25)
                * calm_env
            )
            cy = home_y + 0.25 * breath * calm_env

            return self._state(
                sprite=self.sit_calm,
                cx=home_x,
                cy=cy,
                scale_x=scale_x,
                scale_y=scale_y,
                angle_deg=angle,
                opacity=1.0,
                bubble_opacity=0.0,
                bubble_scale=0.0,
                show_question_bubble=False,
            )

        # 4.50 .. 4.88: startled jump with squash and stretch.
        if moment < self.T_JUMP_END:
            duration = self.T_JUMP_END - self.T_SMASH
            u = _clamp01((moment - self.T_SMASH) / duration)
            lift = math.sin(math.pi * u)

            squash = 0.0
            if u < 0.30:
                z = math.sin(math.pi * (u / 0.30))
                squash = z * z
            elif u > 0.70:
                z = math.sin(math.pi * ((1.0 - u) / 0.30))
                squash = z * z

            scale_y = 1.0 + 0.105 * lift - 0.060 * squash
            scale_x = 1.0 + 0.068 * squash - 0.078 * lift
            angle = -2.4 * lift

            return self._state(
                sprite=self.lookup_curious,
                cx=home_x,
                cy=home_y - 40.0 * lift,
                scale_x=scale_x,
                scale_y=scale_y,
                angle_deg=angle,
                opacity=1.0,
                bubble_opacity=0.0,
                bubble_scale=0.0,
                show_question_bubble=False,
            )

        # 4.88 .. 8.56: full-body upward stare and question bubble.
        if moment < self.T_LOOK_END:
            dt = moment - self.T_JUMP_END
            duration = self.T_LOOK_END - self.T_JUMP_END

            edge_in = _smoothstep(_clamp01(dt / 0.22))
            edge_out = 1.0 - _smoothstep(
                _clamp01((dt - (duration - 0.24)) / 0.24)
            )
            look_env = edge_in * edge_out

            breath = math.sin(_TWO_PI * dt / 2.35)
            scale_x = 1.0 - 0.0045 * breath * look_env
            scale_y = 1.0 + 0.011 * breath * look_env
            angle = (
                2.0
                * math.sin(_TWO_PI * dt / 2.85 + 0.35)
                * look_env
            )
            cy = home_y + 0.20 * breath * look_env

            bubble_delay = 0.12
            bubble_scale = 0.0
            bubble_opacity = 0.0
            if dt >= bubble_delay:
                bubble_u = _clamp01((dt - bubble_delay) / 0.34)
                bubble_scale = _ease_out_back(bubble_u, 1.65)
                bubble_in = _smoothstep(
                    _clamp01((dt - bubble_delay) / 0.13)
                )
                bubble_out = 1.0 - _smoothstep(
                    _clamp01((dt - (duration - 0.28)) / 0.24)
                )
                bubble_opacity = bubble_in * bubble_out

            return self._state(
                sprite=self.lookup_curious,
                cx=home_x,
                cy=cy,
                scale_x=scale_x,
                scale_y=scale_y,
                angle_deg=angle,
                opacity=1.0,
                bubble_opacity=bubble_opacity,
                bubble_scale=bubble_scale,
                show_question_bubble=True,
            )

        # 8.56 .. 9.18: trot out to the right.
        dt = moment - self.T_LOOK_END
        duration = self.T_END - self.T_LOOK_END
        u = _clamp01(dt / duration)

        offset_x = 175.0 * _smootherstep(u)
        stride = dt * 9.5
        sprite = self._trot_sprite(stride)

        hop_wave = 0.5 - 0.5 * math.cos(_TWO_PI * stride)
        fade_in = _smoothstep(_clamp01(u / 0.12))
        fade_out = 1.0 - _smoothstep(
            _clamp01((u - 0.80) / 0.20)
        )
        trot_env = fade_in * fade_out

        hop = 4.8 * hop_wave * trot_env
        body_bob = math.sin(_TWO_PI * stride)
        angle = 2.4 * body_bob * trot_env
        scale_x = 1.0 - 0.012 * hop_wave * trot_env
        scale_y = 1.0 + 0.028 * hop_wave * trot_env

        return self._state(
            sprite=sprite,
            cx=home_x + offset_x,
            cy=home_y - hop,
            scale_x=scale_x,
            scale_y=scale_y,
            angle_deg=angle,
            opacity=1.0,
            bubble_opacity=0.0,
            bubble_scale=0.0,
            show_question_bubble=False,
        )


def _composite_layer_on_canvas(
    canvas: np.ndarray,
    layer: np.ndarray,
    x0: int,
    y0: int,
) -> None:
    alpha = layer[:, :, 3]
    ys, xs = np.nonzero(alpha)
    if ys.size == 0:
        return

    dst = canvas[y0 : y0 + layer.shape[0], x0 : x0 + layer.shape[1]]

    src_pix = layer[ys, xs].astype(np.float32, copy=True)
    dst_pix = dst[ys, xs].astype(np.float32, copy=True)

    src_a = src_pix[:, 3] * (1.0 / 255.0)
    dst_a = dst_pix[:, 3] * (1.0 / 255.0)
    dst_factor = dst_a * (1.0 - src_a)
    out_a = src_a + dst_factor

    safe_a = np.maximum(out_a, 1e-6)
    out_rgb = (
        src_pix[:, :3] * src_a[:, None]
        + dst_pix[:, :3] * dst_factor[:, None]
    ) / safe_a[:, None]

    result = np.empty_like(src_pix)
    result[:, :3] = out_rgb
    result[:, 3] = out_a * 255.0

    dst[ys, xs] = np.clip(
        np.rint(result), 0.0, 255.0
    ).astype(np.uint8)


def render_smash_particles(
    canvas_rgba: np.ndarray,
    smash_age: float,
    origin_xy: tuple[float, float],
) -> None:
    if not isinstance(canvas_rgba, np.ndarray):
        raise TypeError("canvas_rgba must be a numpy.ndarray")
    if canvas_rgba.ndim != 3 or canvas_rgba.shape[2] != 4:
        raise ValueError("canvas_rgba must be an RGBA array")

    try:
        age = float(smash_age)
    except (TypeError, ValueError):
        return
    if not math.isfinite(age) or age < 0.0 or age > 0.75:
        return

    origin_x = float(origin_xy[0])
    origin_y = float(origin_xy[1])
    if not math.isfinite(origin_x) or not math.isfinite(origin_y):
        return

    canvas_h, canvas_w = canvas_rgba.shape[:2]
    if canvas_h <= 0 or canvas_w <= 0:
        return

    u = age / 0.75
    fade = 1.0 - u
    if fade <= 1e-6:
        return

    expand = 1.0 - (1.0 - u) ** 2.35

    reach = 108.0
    x0 = max(0, int(math.floor(origin_x - reach)))
    x1 = min(canvas_w, int(math.ceil(origin_x + reach)) + 1)
    y0 = max(0, int(math.floor(origin_y - reach)))
    y1 = min(canvas_h, int(math.ceil(origin_y + reach)) + 1)
    if x1 <= x0 or y1 <= y0:
        return

    layer = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    local_x = origin_x - x0
    local_y = origin_y - y0

    # Dust puffs expand first from behind the impact.
    puff_alpha = int(round(180.0 * (fade ** 1.30)))
    if puff_alpha >= 2:
        for i in range(14):
            angle = (
                i * _TWO_PI / 14.0
                + 0.21 * math.sin(i * 2.17 + 0.30)
            )
            radius = (
                13.0
                + (31.0 + 6.0 * ((i * 5) % 4)) * expand
                + 1.7 * ((i * 3) % 3)
            )
            drift = 4.0 * (u * u) * math.sin(i * 1.31 + 0.40)
            px = int(round(local_x + math.cos(angle) * radius))
            py = int(round(local_y + math.sin(angle) * radius + drift))
            dot_radius = max(
                1,
                int(
                    round(
                        (2.2 + 1.2 * ((i * 7) % 3))
                        * (1.0 - 0.28 * u)
                    )
                ),
            )
            dot_alpha = int(
                round(
                    puff_alpha
                    * (0.70 + 0.30 * (((i * 5) % 3) / 2.0))
                )
            )
            dot_alpha = max(0, min(255, dot_alpha))
            cv2.circle(
                layer,
                (px, py),
                dot_radius,
                (242, 238, 226, dot_alpha),
                -1,
                cv2.LINE_AA,
            )

    # Comic radial impact rays.
    line_alpha = int(round(238.0 * (fade ** 1.55)))
    edge_alpha = int(round(145.0 * (fade ** 1.45)))
    if line_alpha >= 2:
        for i in range(14):
            angle = (
                i * _TWO_PI / 14.0
                + 0.10 * math.sin(i * 2.31 + 0.65)
            )
            long_ray = (i % 2) == 0

            if long_ray:
                base_len = 48.0 + 7.0 * ((i * 5) % 3)
                start_r = (
                    6.0
                    + 16.0 * expand
                    + 1.2 * ((i * 3) % 3)
                )
            else:
                base_len = 26.0 + 5.0 * ((i * 7) % 2)
                start_r = (
                    5.0
                    + 9.0 * expand
                    + 0.8 * ((i * 3) % 3)
                )

            grow = 0.58 + 0.42 * expand
            end_r = start_r + base_len * grow

            ax = int(round(local_x + math.cos(angle) * start_r))
            ay = int(round(local_y + math.sin(angle) * start_r))
            bx = int(round(local_x + math.cos(angle) * end_r))
            by = int(round(local_y + math.sin(angle) * end_r))

            outline_thickness = max(
                2,
                int(
                    round(
                        (3.2 if not long_ray else 4.8)
                        * (0.82 + 0.25 * fade)
                    )
                ),
            )
            core_thickness = max(
                1,
                int(
                    round(
                        (1.8 if not long_ray else 2.7)
                        * (0.82 + 0.25 * fade)
                    )
                ),
            )

            cv2.line(
                layer,
                (ax, ay),
                (bx, by),
                (34, 29, 26, edge_alpha),
                outline_thickness,
                cv2.LINE_AA,
            )

            if i % 3 == 0:
                color = (255, 214, 112)
            elif i % 3 == 1:
                color = (255, 246, 198)
            else:
                color = (255, 232, 160)

            cv2.line(
                layer,
                (ax, ay),
                (bx, by),
                (color[0], color[1], color[2], line_alpha),
                core_thickness,
                cv2.LINE_AA,
            )

    # Mini four-point stars.
    star_alpha = int(round(232.0 * (fade ** 1.72)))
    if star_alpha >= 2:
        for i in range(8):
            angle = (
                0.37
                + i * _TWO_PI / 8.0
                + 0.22 * math.sin(i * 1.73 + 0.40)
            )
            radius = (
                19.0
                + (44.0 + 7.0 * ((i * 3) % 3)) * expand
            )
            cx = local_x + math.cos(angle) * radius
            cy = (
                local_y
                + math.sin(angle) * radius
                + 1.5 * (u * u) * math.sin(i * 1.2)
            )

            outer = (
                5.4 + 2.0 * (((i * 5) % 3) / 2.0)
            ) * (0.72 + 0.42 * math.sin(math.pi * u))
            inner = outer * 0.31
            rotation = angle + 0.33 + 0.85 * expand

            points = []
            for j in range(8):
                vertex_angle = rotation + j * math.pi / 4.0
                vertex_radius = outer if (j & 1) == 0 else inner
                px = int(
                    round(
                        cx + math.cos(vertex_angle) * vertex_radius
                    )
                )
                py = int(
                    round(
                        cy + math.sin(vertex_angle) * vertex_radius
                    )
                )
                points.append((px, py))

            polygon = np.asarray(points, dtype=np.int32)

            if i % 2 == 0:
                star_color = (255, 249, 211)
            else:
                star_color = (255, 222, 124)

            cv2.fillPoly(
                layer,
                [polygon],
                (
                    star_color[0],
                    star_color[1],
                    star_color[2],
                    star_alpha,
                ),
                cv2.LINE_AA,
            )
            cv2.polylines(
                layer,
                [polygon],
                True,
                (34, 29, 26, min(255, int(star_alpha * 0.62))),
                1,
                cv2.LINE_AA,
            )

    _composite_layer_on_canvas(canvas_rgba, layer, x0, y0)