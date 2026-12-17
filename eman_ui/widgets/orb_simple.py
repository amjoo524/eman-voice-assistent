"""Glowing orb widget for Simple mode, sharing the same states as HoloFigureWidget."""

from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from core.state_machine import AssistantState
from theme.theme import Colors, qcolor


class SimpleOrbWidget(QWidget):
    """Animated glowing orb used when 'Simple' view mode is selected."""

    TRANSITION_SEC = 0.40

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._state = AssistantState.READY
        self._prev_state = AssistantState.READY
        self._transition_progress = 1.0
        self._mic_level = 0.35
        self._audio_level = 0.45

        self._elapsed = QElapsedTimer()
        self._elapsed.start()
        self._last_s = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def set_state(self, state: AssistantState) -> None:
        if state == self._state:
            return
        self._prev_state = self._state
        self._state = state
        self._transition_progress = 0.0

    def set_mic_level(self, level: float) -> None:
        self._mic_level = max(0.0, min(1.0, float(level)))

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def _state_weight(self, target: AssistantState) -> float:
        t = self._transition_progress
        ease = t * t * (3.0 - 2.0 * t)
        if self._state == target and self._prev_state == target:
            return 1.0
        if self._state == target:
            return ease
        if self._prev_state == target:
            return 1.0 - ease
        return 0.0

    def _on_tick(self) -> None:
        now_s = self._elapsed.elapsed() / 1000.0
        dt = max(0.001, min(0.1, now_s - self._last_s))
        self._last_s = now_s
        if self._transition_progress < 1.0:
            self._transition_progress = min(1.0, self._transition_progress + dt / self.TRANSITION_SEC)
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        w, h = self.width(), self.height()
        if w <= 8 or h <= 8:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._elapsed.elapsed() / 1000.0

        w_listen = self._state_weight(AssistantState.LISTENING)
        w_think = self._state_weight(AssistantState.THINKING)
        w_speak = self._state_weight(AssistantState.SPEAKING)
        w_err = self._state_weight(AssistantState.ERROR)

        cx, cy = w * 0.5, h * 0.5
        base_r = min(w, h) * 0.24
        breath = 1.0 + 0.04 * math.sin(t * 2.1)
        listen_scale = 1.0 - 0.10 * w_listen * (0.4 + 0.6 * self._mic_level)
        speak_scale = 1.0 + 0.12 * w_speak * self._audio_level
        r = base_r * breath * listen_scale * speak_scale

        accent = Colors.RED if w_err > 0.5 else (Colors.PURPLE if w_think > 0.55 else Colors.CYAN)

        # Outer aura
        aura_r = r * 2.15
        aura = QRadialGradient(cx, cy, aura_r)
        aura.setColorAt(0.0, qcolor(accent, 95))
        aura.setColorAt(0.45, qcolor(accent, 36))
        aura.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setBrush(aura)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(cx, cy), aura_r, aura_r)

        # Speaking expanding ripples
        if w_speak > 0.02:
            for k in range(3):
                phase = ((t * 1.4 + k * 0.33) % 1.0)
                rip_r = r * (1.05 + phase * 0.95)
                alpha = int((1.0 - phase) * 165 * w_speak * (0.4 + 0.6 * self._audio_level))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(qcolor(Colors.TEAL, alpha), 2.0))
                painter.drawEllipse(QPointF(cx, cy), rip_r, rip_r)

        # Thinking orbital arcs
        if w_think > 0.02:
            arc_r = r * 1.38
            arc_rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2.0, arc_r * 2.0)
            painter.setPen(QPen(qcolor(Colors.CYAN, int(200 * w_think)), 2.4))
            deg = int((t * 140.0) % 360)
            painter.drawArc(arc_rect, deg * 16, 85 * 16)
            painter.drawArc(arc_rect, (deg + 180) * 16, 85 * 16)

        # Core glowing orb
        core = QRadialGradient(cx - r * 0.2, cy - r * 0.2, r * 1.1)
        core.setColorAt(0.0, QColor(235, 253, 255, 245))
        core.setColorAt(0.45, qcolor(accent, 225))
        core.setColorAt(1.0, qcolor(Colors.SURFACE, 210))
        painter.setBrush(core)
        painter.setPen(QPen(qcolor(accent, 235), 2.0))
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.end()
