"""Holographic particle silhouette widget (HoloFigureWidget)."""

from __future__ import annotations

import math
import time
from collections import deque
from pathlib import Path

import numpy as np
from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from core.state_machine import AssistantState
from core.strings_en import tr_key
from theme.theme import Colors, Metrics, hud_font, qcolor


class HoloFigureWidget(QWidget):
    """Renders an animated ~5,000-particle head-and-shoulders hologram."""

    DEFAULT_PARTICLES = 5000
    MIN_PARTICLES = 2500
    TRANSITION_SEC = 0.40

    def __init__(
        self,
        silhouette_path: Path | None = None,
        particle_count: int = DEFAULT_PARTICLES,
        compact: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._compact = compact
        self._target_count = max(self.MIN_PARTICLES, min(6000, particle_count))
        self._active_count = self._target_count
        self._silhouette_path = silhouette_path
        self._figure_aspect = 1.0  # width / height of sampled figure

        # State machine & smooth 400ms transition weights
        self._state = AssistantState.READY
        self._prev_state = AssistantState.READY
        self._transition_progress = 1.0

        # Mock audio/mic reactive levels (0.0 .. 1.0)
        self._mic_level = 0.35
        self._audio_level = 0.45

        # Debug FPS & wake tracking
        self._show_debug = False
        self._fps = 60.0
        self._frame_times: list[float] = []
        self._low_fps_accum = 0.0
        self._wake_score = 0.0
        self._wake_count = 0
        self._last_route = "route: brain"
        self._latency_line = "latency: not measured"

        # Timing
        self._elapsed = QElapsedTimer()
        self._elapsed.start()
        self._last_frame_s = 0.0

        # Particle arrays (initialized below)
        self._hx: np.ndarray
        self._hy: np.ndarray
        self._size: np.ndarray
        self._alpha: np.ndarray
        self._phase: np.ndarray
        self._edge_w: np.ndarray
        self._hair_w: np.ndarray
        self._init_particles()

        # Pre-rendered glow sprites for fast QPainter additive blitting
        self._sprite_cyan = self._make_glow_sprite(qcolor(Colors.CYAN, 235), 20)
        self._sprite_teal = self._make_glow_sprite(qcolor(Colors.TEAL, 235), 20)
        self._sprite_red = self._make_glow_sprite(qcolor(Colors.RED, 225), 20)
        self._sprite_purple = self._make_glow_sprite(qcolor(Colors.PURPLE, 215), 20)

        # 60 FPS animation loop
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_state(self, state: AssistantState) -> None:
        """Begin a smooth ~400 ms transition to a new assistant state."""
        if state == self._state:
            return
        self._prev_state = self._state
        self._state = state
        self._transition_progress = 0.0

    def set_mic_level(self, level: float) -> None:
        """Update mock microphone input level (0.0 - 1.0) for LISTENING state."""
        self._mic_level = max(0.0, min(1.0, float(level)))

    def set_audio_level(self, level: float) -> None:
        """Update mock TTS output level (0.0 - 1.0) for SPEAKING state."""
        self._audio_level = max(0.0, min(1.0, float(level)))

    def toggle_debug(self) -> None:
        """Toggle the hidden FPS/particle debug overlay (Ctrl+D)."""
        self._show_debug = not self._show_debug
        self.update()

    def set_wake_debug(self, score: float, count: int) -> None:
        """Update last wake score and wake count for the Ctrl+D debug overlay."""
        self._wake_score = float(score)
        self._wake_count = int(count)
        if self._show_debug:
            self.update()

    def set_latency_line(self, line: str) -> None:
        self._latency_line = line
        if self._show_debug:
            self.update()

    def set_route_debug(self, route: str) -> None:
        self._last_route = route
        if self._show_debug:
            self.update()

    @property
    def fps(self) -> float:
        """Most recently measured frames per second."""
        return self._fps

    @property
    def active_particle_count(self) -> int:
        """Number of particles currently being rendered."""
        return self._active_count

    # ------------------------------------------------------------------
    # Particle Sampling (PNG alpha mask + procedural fallback)
    # ------------------------------------------------------------------

    def _init_particles(self) -> None:
        rng = np.random.default_rng(42)
        sampled, reason = self._sample_from_png(rng, self._target_count)
        if sampled is not None:
            print(f"[HoloFigureWidget] Source: silhouette.png ({reason})")
        else:
            print(f"[HoloFigureWidget] Source: placeholder ({reason})")
            sampled = self._sample_procedural(rng, self._target_count)

        hx, hy, edge_w, hair_w, is_edge = sampled
        self._hx = hx.astype(np.float32)
        self._hy = hy.astype(np.float32)
        self._edge_w = edge_w.astype(np.float32)
        self._hair_w = hair_w.astype(np.float32)

        n = len(self._hx)
        self._phase = rng.uniform(0.0, 2.0 * math.pi, size=n).astype(np.float32)

        # Sizes 1.0 to 3.0 px; interior particles smaller & dimmer than edge particles
        edge_sizes = rng.uniform(1.8, 3.0, size=n)
        interior_sizes = rng.uniform(1.0, 1.85, size=n)
        self._size = np.where(is_edge, edge_sizes, interior_sizes).astype(np.float32)

        edge_alphas = np.clip(rng.uniform(0.55, 0.95, size=n) + self._edge_w * 0.15, 0.50, 1.0)
        interior_alphas = rng.uniform(0.18, 0.42, size=n)
        self._alpha = np.where(is_edge, edge_alphas, interior_alphas).astype(np.float32)

        # Shuffle order so adaptive count reduction drops uniformly across edges & interior
        perm = rng.permutation(n)
        self._hx = self._hx[perm]
        self._hy = self._hy[perm]
        self._edge_w = self._edge_w[perm]
        self._hair_w = self._hair_w[perm]
        self._phase = self._phase[perm]
        self._size = self._size[perm]
        self._alpha = self._alpha[perm]

    @staticmethod
    def _flood_fill_background(lum: np.ndarray, tol: float = 0.018) -> np.ndarray:
        """Mask out an opaque uniform background by flood-filling from image borders."""
        h, w = lum.shape
        bg_val = float(lum[0, 0])
        visited = np.zeros((h, w), dtype=bool)
        q: deque[tuple[int, int]] = deque()

        for x in range(w):
            for y in (0, h - 1):
                if abs(float(lum[y, x]) - bg_val) <= tol:
                    visited[y, x] = True
                    q.append((y, x))
        for y in range(1, h - 1):
            for x in (0, w - 1):
                if abs(float(lum[y, x]) - bg_val) <= tol:
                    visited[y, x] = True
                    q.append((y, x))

        while q:
            cy, cx = q.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx]:
                    if abs(float(lum[ny, nx]) - bg_val) <= tol:
                        visited[ny, nx] = True
                        q.append((ny, nx))
        return ~visited

    def _sample_from_png(
        self, rng: np.random.Generator, count: int
    ) -> tuple[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None, str]:
        """Sample ~45% edge/hair-strand and ~55% interior particles from silhouette.png."""
        if self._silhouette_path is None:
            return None, "no path provided"
        if not self._silhouette_path.exists():
            return None, f"missing file: {self._silhouette_path}"

        src = QImage(str(self._silhouette_path))
        if src.isNull():
            return None, f"failed to decode image: {self._silhouette_path}"

        # Work at 320px height preserving aspect ratio for crisp edge gradients
        work_h = 320
        work_w = max(64, int(round(work_h * (src.width() / max(1, src.height())))))
        img = src.convertToFormat(QImage.Format.Format_RGBA8888).scaled(
            work_w,
            work_h,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        w, h = img.width(), img.height()
        bpl = img.bytesPerLine()
        ptr = img.constBits()
        raw = np.frombuffer(ptr, dtype=np.uint8, count=h * bpl).reshape((h, bpl))
        arr = raw[:, : w * 4].reshape((h, w, 4))

        alpha = arr[:, :, 3].astype(np.float32) / 255.0
        lum = (
            0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
        ) / 255.0

        has_transparency = float(alpha.min()) < 0.50
        if has_transparency:
            mask = alpha > 0.08
            strength = alpha
        else:
            # Opaque background: flood-fill from borders if bright, else dark threshold
            if float(lum[0, 0]) > 0.80:
                mask = self._flood_fill_background(lum, tol=0.015)
                strength = mask.astype(np.float32)
            else:
                mask = lum > 0.10
                strength = lum

        fg_pixels = int(mask.sum())
        if fg_pixels < 250:
            return None, f"too few foreground pixels ({fg_pixels})"

        # Tight bounding box so figure fills ~90% of panel height
        ys_nz, xs_nz = np.where(mask)
        y0, y1 = int(ys_nz.min()), int(ys_nz.max()) + 1
        x0, x1 = int(xs_nz.min()), int(xs_nz.max()) + 1
        crop_w = max(1, x1 - x0)
        crop_h = max(1, y1 - y0)
        self._figure_aspect = crop_w / crop_h

        # Gradient magnitude on silhouette mask + internal luminance (captures hair strands)
        gx_m = np.abs(np.diff(strength, axis=1, prepend=strength[:, :1]))
        gy_m = np.abs(np.diff(strength, axis=0, prepend=strength[:1, :]))
        gx_l = np.abs(np.diff(lum * mask, axis=1, prepend=lum[:, :1]))
        gy_l = np.abs(np.diff(lum * mask, axis=0, prepend=lum[:1, :]))
        edges = np.clip(np.hypot(gx_m, gy_m) * 4.0 + np.hypot(gx_l, gy_l) * 2.5, 0.0, 1.0)

        # 45% edge/outline particles, 55% softly filled interior particles
        n_edge = int(count * 0.45)
        n_interior = count - n_edge

        edge_weights = np.where(mask, np.power(edges, 1.2) + 0.015, 0.0)
        edge_sum = float(edge_weights.sum())
        if edge_sum <= 0.0:
            return None, "zero edge weight"
        edge_probs = (edge_weights / edge_sum).ravel()
        edge_idx = rng.choice(w * h, size=n_edge, replace=True, p=edge_probs)

        interior_weights = np.where(mask, strength * (1.0 - 0.55 * edges) + 0.06, 0.0)
        interior_sum = float(interior_weights.sum())
        if interior_sum <= 0.0:
            return None, "zero interior weight"
        interior_probs = (interior_weights / interior_sum).ravel()
        interior_idx = rng.choice(w * h, size=n_interior, replace=True, p=interior_probs)

        chosen = np.concatenate([edge_idx, interior_idx])
        is_edge = np.concatenate([
            np.ones(n_edge, dtype=bool),
            np.zeros(n_interior, dtype=bool),
        ])

        cy, cx = np.divmod(chosen, w)
        hx = ((cx.astype(np.float32) + rng.uniform(-0.45, 0.45, size=count)) - x0) / crop_w
        hy = ((cy.astype(np.float32) + rng.uniform(-0.45, 0.45, size=count)) - y0) / crop_h
        hx = np.clip(hx, 0.0, 1.0)
        hy = np.clip(hy, 0.0, 1.0)

        edge_w = edges[cy, cx]

        # Hair motion mask: outer left/right hair and lower flowing hair; face & shoulders stay stable
        dist_center_x = np.abs(hx - 0.5)
        is_face_core = (dist_center_x < 0.16) & (hy < 0.48)
        is_shoulder_core = (dist_center_x < 0.24) & (hy > 0.60)
        outer_hair = np.clip((dist_center_x - 0.16) / 0.24, 0.0, 1.0) * np.clip(1.08 - hy * 0.75, 0.0, 1.0)
        hair_w = np.where(is_face_core | is_shoulder_core, 0.0, outer_hair).astype(np.float32)

        info = f"{src.width()}x{src.height()}, fg={fg_pixels}, transparent={has_transparency}"
        return (hx, hy, edge_w, hair_w, is_edge), info

    def _sample_procedural(
        self, rng: np.random.Generator, count: int
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Procedural head-and-shoulders + wavy hair fallback when PNG is absent."""
        self._figure_aspect = 0.88
        n_head = int(count * 0.26)
        n_shoulders = int(count * 0.34)
        n_hair = count - n_head - n_shoulders

        # Head + neck
        theta = rng.uniform(0, 2 * math.pi, n_head)
        on_head_rim = rng.random(n_head) < 0.45
        r_head = np.where(on_head_rim, rng.uniform(0.90, 1.0, n_head), np.sqrt(rng.uniform(0, 0.88, n_head)))
        hx_h = 0.50 + 0.115 * r_head * np.cos(theta)
        hy_h = 0.30 + 0.145 * r_head * np.sin(theta)
        ew_h = np.where(on_head_rim, 0.9, 0.15).astype(np.float32)
        hw_h = np.zeros(n_head, dtype=np.float32)

        # Shoulders & upper torso
        sx = rng.uniform(-0.34, 0.34, n_shoulders)
        sy_top = 0.52 + 0.36 * (sx / 0.34) ** 2 * 0.35
        on_sh_rim = rng.random(n_shoulders) < 0.42
        sy = np.where(on_sh_rim, sy_top + rng.normal(0.0, 0.012, n_shoulders), rng.uniform(sy_top, 0.96, n_shoulders))
        hx_s = 0.50 + sx
        hy_s = np.clip(sy, 0.48, 0.98)
        ew_s = np.where(on_sh_rim, 0.9, 0.2).astype(np.float32)
        hw_s = np.zeros(n_shoulders, dtype=np.float32)

        # Flowing wavy hair strands
        t = rng.uniform(0.0, 1.0, n_hair)
        side = rng.choice([-1.0, 1.0], size=n_hair)
        strand = rng.uniform(0.0, 1.0, n_hair)
        on_hair_edge = rng.random(n_hair) < 0.48
        wave = 0.035 * np.sin(t * 10.0 + strand * 4.0)
        spread = 0.11 + 0.19 * np.power(t, 0.75) + 0.06 * strand
        hx_r = 0.50 + side * spread + wave
        hy_r = 0.12 + 0.72 * t + rng.normal(0.0, 0.012, n_hair)
        ew_r = np.where(on_hair_edge, 0.9, 0.3).astype(np.float32)
        hw_r = np.ones(n_hair, dtype=np.float32)

        hx = np.concatenate([hx_h, hx_s, hx_r])
        hy = np.concatenate([hy_h, hy_s, hy_r])
        ew = np.concatenate([ew_h, ew_s, ew_r])
        hw = np.concatenate([hw_h, hw_s, hw_r])
        is_edge = np.concatenate([on_head_rim, on_sh_rim, on_hair_edge])
        return hx, hy, ew, hw, is_edge

    @staticmethod
    def _make_glow_sprite(color: QColor, size: int) -> QPixmap:
        """Create a soft radial glow sprite for fast additive particle rendering."""
        img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = size / 2.0
        grad = QRadialGradient(c, c, c)
        core = QColor(235, 252, 255, color.alpha())
        mid = QColor(color.red(), color.green(), color.blue(), int(color.alpha() * 0.52))
        edge = QColor(color.red(), color.green(), color.blue(), 0)
        grad.setColorAt(0.0, core)
        grad.setColorAt(0.30, mid)
        grad.setColorAt(1.0, edge)
        p.setBrush(grad)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(0, 0, size, size))
        p.end()
        return QPixmap.fromImage(img)

    # ------------------------------------------------------------------
    # Animation & FPS Auto-Scaling
    # ------------------------------------------------------------------

    def _on_tick(self) -> None:
        now_s = self._elapsed.elapsed() / 1000.0
        dt = max(0.001, min(0.1, now_s - self._last_frame_s))
        self._last_frame_s = now_s

        if self._transition_progress < 1.0:
            self._transition_progress = min(
                1.0, self._transition_progress + dt / self.TRANSITION_SEC
            )

        # Measure rolling FPS
        self._frame_times.append(time.perf_counter())
        if len(self._frame_times) > 45:
            self._frame_times.pop(0)
        if len(self._frame_times) >= 10:
            span = self._frame_times[-1] - self._frame_times[0]
            if span > 0:
                self._fps = (len(self._frame_times) - 1) / span

        # Auto-scale down particle count if FPS stays below 40 (floor: 2,500)
        if self._fps < 40.0 and self._active_count > self.MIN_PARTICLES:
            self._low_fps_accum += dt
            if self._low_fps_accum >= 1.5:
                self._active_count = max(
                    self.MIN_PARTICLES, int(self._active_count * 0.85)
                )
                self._low_fps_accum = 0.0
        else:
            self._low_fps_accum = max(0.0, self._low_fps_accum - dt * 0.5)

        self.update()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def _state_weight(self, target: AssistantState) -> float:
        """Return smooth 0..1 blend weight for a given state."""
        t = self._transition_progress
        ease = t * t * (3.0 - 2.0 * t)
        if self._state == target and self._prev_state == target:
            return 1.0
        if self._state == target:
            return ease
        if self._prev_state == target:
            return 1.0 - ease
        return 0.0

    def paintEvent(self, event: object) -> None:  # noqa: N802
        w = self.width()
        h = self.height()
        if w <= 8 or h <= 8:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        t = self._elapsed.elapsed() / 1000.0
        n = self._active_count

        # Subtle background radial hologram aura
        cx, cy = w * 0.5, h * 0.48
        aura_r = min(w, h) * 0.48
        aura = QRadialGradient(cx, cy, aura_r)
        err_w = self._state_weight(AssistantState.ERROR)
        aura_color = qcolor(Colors.RED, 34) if err_w > 0.3 else qcolor(Colors.CYAN, 38)
        aura.setColorAt(0.0, aura_color)
        aura.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(aura)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), aura_r, aura_r)

        # Compute vectorized particle positions
        hx = self._hx[:n]
        hy = self._hy[:n]
        ph = self._phase[:n]
        hw = self._hair_w[:n]

        w_listen = self._state_weight(AssistantState.LISTENING)
        w_think = self._state_weight(AssistantState.THINKING)
        w_speak = self._state_weight(AssistantState.SPEAKING)
        w_err = self._state_weight(AssistantState.ERROR)

        # Gentle wind drift ONLY on hair particles; face & shoulders stay stable
        micro_drift_x = np.sin(t * 0.9 + ph) * 0.0014
        micro_drift_y = np.cos(t * 0.8 + ph * 1.2) * 0.0014
        wind_x = hw * (
            np.sin(t * 1.85 + hy * 6.5 + ph * 0.35) * 0.013
            + 0.005 * np.sin(t * 0.75)
        )
        wind_y = hw * np.cos(t * 1.5 + hx * 5.0) * 0.004

        px = hx + micro_drift_x + wind_x
        py = hy + micro_drift_y + wind_y

        dx = px - 0.5
        dy = py - 0.46
        dist = np.hypot(dx, dy) + 1e-5

        # LISTENING: gentle inward pull + mic brightness boost
        if w_listen > 0.01:
            pull = w_listen * (0.042 + 0.038 * self._mic_level)
            px = px - dx * pull
            py = py - dy * pull

        # THINKING: slow orbital swirl
        if w_think > 0.01:
            angle = w_think * (0.13 * np.sin(t * 1.4 + dist * 4.0))
            ca = np.cos(angle)
            sa = np.sin(angle)
            px = 0.5 + dx * ca - dy * sa
            py = 0.46 + dx * sa + dy * ca

        # SPEAKING: outward ripple waves pulsing with mock audio level
        if w_speak > 0.01:
            ripple = np.sin(dist * 24.0 - t * 8.5) * (
                0.011 + 0.016 * self._audio_level
            )
            px = px + (dx / dist) * ripple * w_speak
            py = py + (dy / dist) * ripple * w_speak

        # Fit figure to ~90% of panel height, preserving aspect ratio, centered horizontally
        fig_h = h * (0.88 if self._compact else 0.90)
        fig_w = fig_h * self._figure_aspect
        if fig_w > w * 0.94:
            fig_w = w * 0.94
            fig_h = fig_w / max(0.2, self._figure_aspect)

        ox = (w - fig_w) * 0.5
        oy = (h - fig_h) * 0.52

        sx = ox + px * fig_w
        sy = oy + py * fig_h

        # Brightness & size (1 to 3 px; interior smaller/dimmer than edge particles)
        bright_boost = 1.0 + 0.25 * w_listen * (0.5 + self._mic_level) + 0.20 * w_speak * self._audio_level
        alphas = np.clip(self._alpha[:n] * bright_boost, 0.15, 1.0)
        sizes = self._size[:n] * (0.72 if self._compact else 1.0)

        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)

        primary_sprite = self._sprite_cyan
        if w_err > 0.5:
            primary_sprite = self._sprite_red
        elif w_think > 0.55:
            primary_sprite = self._sprite_purple

        glow_step = 2 if self._compact else 1
        src_rect = QRectF(primary_sprite.rect())
        teal_rect = QRectF(self._sprite_teal.rect())

        for i in range(0, n, glow_step):
            a = float(alphas[i])
            s = float(sizes[i])
            x = float(sx[i])
            y = float(sy[i])
            r = s * 1.95
            painter.setOpacity(a * 0.72)
            sprite = self._sprite_teal if (i % 5 == 0 and w_err < 0.3) else primary_sprite
            s_rect = teal_rect if sprite is self._sprite_teal else src_rect
            painter.drawPixmap(QRectF(x - r, y - r, r * 2.0, r * 2.0), sprite, s_rect)

        # Crisp bright core points for edge particles
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        core_color = qcolor(Colors.RED, 230) if w_err > 0.5 else QColor(220, 252, 255, 235)
        painter.setBrush(core_color)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(0, n, 2):
            painter.setOpacity(float(alphas[i]) * 0.80)
            r = float(sizes[i]) * 0.48
            painter.drawEllipse(QPointF(float(sx[i]), float(sy[i])), r, r)

        painter.setOpacity(1.0)

        # Hidden debug overlay (Ctrl+D)
        if self._show_debug:
            painter.setFont(hud_font(Metrics.FIGURE_HUD_PX))
            hud_text = tr_key(
                "debug.hud",
                fps=self._fps,
                count=self._active_count,
                state=tr_key(self._state.string_key),
                wake_score=self._wake_score,
                wake_count=self._wake_count,
                route=self._last_route,
            )
            box = QRectF(12, 12, max(460.0, self.width() - 24.0), 28)
            painter.setBrush(qcolor(Colors.BG_DARK, 210))
            painter.setPen(qcolor(Colors.CYAN, 180))
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(qcolor(Colors.CYAN, 255))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, hud_text)
            latency_box = QRectF(12, 42, max(460.0, self.width() - 24.0), 66)
            painter.setBrush(qcolor(Colors.BG_DARK, 220))
            painter.setPen(qcolor(Colors.CYAN, 180))
            painter.drawRoundedRect(latency_box, 6, 6)
            painter.setFont(hud_font(Metrics.FIGURE_META_PX))
            painter.setPen(qcolor(Colors.CYAN, 255))
            text_box = latency_box.adjusted(8, 5, -8, -5)
            painter.drawText(
                text_box,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._latency_line,
            )

        painter.end()
