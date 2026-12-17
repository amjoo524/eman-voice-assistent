"""Layer 2: Floating Card — frameless dark glassmorphism card (~380x220+).

Top bar:
  - Left: Eman vector logo + glowing status dot
  - Center/Right: "Sirf is computer par" / "Internet se jura" pill, Always on Top toggle, Close (x)
Center:
  - Animated 80px voice orb with dynamic sine-wave / audio-reactive glow rings
  - State subtitle ("Sun raha hoon...", etc.) + live transcript fade-in
Bottom bar:
  - Language selector ("بلتی", "اردو", etc. in native script), Mic button,
    Quick chips ("Song play karo", "Project ka status", "Volume kam karo"),
    "Bari window" expand button.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.state_machine import AssistantState
from ui.icons import get_icon, get_pixmap
from ui.widgets.connectivity_chip import ConnectivityModeChip
from ui.widgets.language_selector import LanguageSelector
from ui.widgets.offline_banner import OfflineBanner
from ui.widgets.orb_widget import OrbWidget


class _GlowingDot(QWidget):
    """Tiny glowing status indicator dot next to the Eman logo."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor("#00F5D4")
        self.setFixedSize(10, 10)

    def set_color(self, hex_color: str) -> None:
        self._color = QColor(hex_color)
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._color.red(), self._color.green(), self._color.blue(), 85))
        p.drawEllipse(0, 0, 10, 10)
        p.setBrush(self._color)
        p.drawEllipse(2, 2, 6, 6)


class FloatingCard(QWidget):
    """Translucent dark glassmorphism card that floats above other windows."""

    expand_requested = Signal()
    close_requested = Signal()
    language_changed = Signal(str)
    always_on_top_toggled = Signal(bool)
    mic_toggled = Signal(bool)
    quick_command_clicked = Signal(str)

    DEFAULT_SIZE = QSize(420, 260)

    QUICK_CHIPS = (
        "Song play karo",
        "Project ka status",
        "Volume kam karo",
    )

    def __init__(self, settings, assistant) -> None:
        super().__init__()
        self._settings = settings
        self._assistant = assistant
        self._fsm = self._assistant.fsm
        self._mic_active = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)

        self._dragging = False
        self._drag_offset = QPoint()

        saved_size = settings.floating_card_size()
        self.setMinimumSize(380, 236)
        self.resize(
            max(saved_size.width(), self.DEFAULT_SIZE.width()),
            max(saved_size.height(), self.DEFAULT_SIZE.height()),
        )
        self.move(settings.floating_card_pos())

        self._build_ui()
        self._apply_settings()

        # Bind to assistant / state machine
        self._fsm.stateChanged.connect(self._on_state_changed)
        self._fsm.statusTextChanged.connect(self._on_status_text_changed)
        self._assistant.transcriptChanged.connect(self._on_transcript_changed)
        self._assistant.responseChanged.connect(self._on_response_changed)
        self._assistant.language_change_requested.connect(self._on_language_change_requested)

    # ------------------------------------------------------------------ UI build
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(0)

        self._container = QWidget(self)
        self._container.setObjectName("cardContainer")

        shadow = QGraphicsDropShadowEffect(self._container)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 245, 212, 42))
        self._container.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self._container)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)

        # ---- Top Bar
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(8)

        logo_icon = QLabel()
        logo_icon.setFixedSize(18, 18)
        logo_icon.setPixmap(get_pixmap("logo", color="#00F5D4", size=18))
        logo_icon.setStyleSheet("background: transparent;")

        title = QLabel("Eman")
        title.setStyleSheet(
            "color: #E8EEF7; font-size: 14px; font-weight: 800; letter-spacing: 0.4px; background: transparent;"
        )

        self._status_dot = _GlowingDot()

        top_bar.addWidget(logo_icon)
        top_bar.addWidget(title)
        top_bar.addWidget(self._status_dot)
        top_bar.addStretch()

        self._conn_chip = ConnectivityModeChip(self._settings, self._container)
        self._conn_chip.connectivity_changed.connect(self._on_connectivity_changed)
        top_bar.addWidget(self._conn_chip)

        self._aot_btn = QPushButton()
        self._aot_btn.setCheckable(True)
        self._aot_btn.setFixedSize(28, 28)
        self._aot_btn.setToolTip("Always on Top")
        self._aot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._aot_btn.setIcon(get_icon("pin", color="#94A3B8", size=14))
        self._aot_btn.setStyleSheet(
            "QPushButton { background: rgba(11, 16, 33, 0.7); border: 1px solid #1B264F; border-radius: 14px; }"
            "QPushButton:checked { border-color: #00F5D4; background: rgba(0, 245, 212, 0.14); }"
            "QPushButton:hover { border-color: #00F5D4; }"
        )
        self._aot_btn.toggled.connect(self._on_always_on_top_toggled)
        top_bar.addWidget(self._aot_btn)

        self._close_btn = QPushButton()
        self._close_btn.setFixedSize(28, 28)
        self._close_btn.setToolTip("Close card")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setIcon(get_icon("close", color="#94A3B8", size=14))
        self._close_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; border-radius: 14px; }"
            "QPushButton:hover { background: rgba(239, 68, 68, 0.2); }"
        )
        self._close_btn.clicked.connect(self.close_requested.emit)
        top_bar.addWidget(self._close_btn)

        layout.addLayout(top_bar)

        # ---- Offline Banner
        self._offline_banner = OfflineBanner(self._container)
        layout.addWidget(self._offline_banner)

        # ---- Center: 80px Orb + State Subtitle + Fade-in Live Transcript/Response
        center = QHBoxLayout()
        center.setContentsMargins(0, 2, 0, 2)
        center.setSpacing(14)

        self._orb = OrbWidget(self._fsm, size=80, show_text=False, parent=self._container)
        center.addWidget(self._orb)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(4)

        self._status_label = QLabel(self._fsm.status_text)
        self._status_label.setStyleSheet(
            "color: #00F5D4; font-size: 13px; font-weight: 700; background: transparent;"
        )

        self._transcript_label = QLabel("Boliye ya koi command chunein...")
        self._transcript_label.setWordWrap(True)
        self._transcript_label.setStyleSheet(
            "color: #E8EEF7; font-size: 12px; background: transparent;"
        )
        self._transcript_opacity = QGraphicsOpacityEffect(self._transcript_label)
        self._transcript_label.setGraphicsEffect(self._transcript_opacity)
        self._fade_anim = QPropertyAnimation(self._transcript_opacity, b"opacity", self)
        self._fade_anim.setDuration(280)
        self._fade_anim.setStartValue(0.25)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._response = QLabel("")
        self._response.setWordWrap(True)
        self._response.setStyleSheet(
            "color: #94A3B8; font-size: 12px; background: transparent;"
        )

        text_col.addStretch()
        text_col.addWidget(self._status_label)
        text_col.addWidget(self._transcript_label)
        text_col.addWidget(self._response)
        text_col.addStretch()
        center.addLayout(text_col, stretch=1)
        layout.addLayout(center, stretch=1)

        # ---- Quick Command Chips
        chips_row = QHBoxLayout()
        chips_row.setContentsMargins(0, 0, 0, 0)
        chips_row.setSpacing(6)
        for chip_text in self.QUICK_CHIPS:
            chip = QPushButton(chip_text)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setStyleSheet(
                "QPushButton { background: rgba(11, 16, 33, 0.72); color: #94A3B8; "
                "border: 1px solid #1B264F; border-radius: 11px; padding: 4px 10px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { color: #00F5D4; border-color: #00F5D4; background: rgba(0, 245, 212, 0.08); }"
            )
            chip.clicked.connect(lambda _=False, cmd=chip_text: self.quick_command_clicked.emit(cmd))
            chips_row.addWidget(chip)
        chips_row.addStretch()
        layout.addLayout(chips_row)

        # ---- Bottom Bar
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 4, 0, 0)
        bottom.setSpacing(8)

        self._language = LanguageSelector(self._settings, self._settings.language(), self._container)
        self._language.language_changed.connect(self._on_language_changed)
        bottom.addWidget(self._language)

        bottom.addStretch()

        self._mic_btn = QPushButton()
        self._mic_btn.setCheckable(True)
        self._mic_btn.setFixedSize(34, 34)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Toggle microphone")
        self._mic_btn.toggled.connect(self._on_mic_btn_toggled)
        self._refresh_mic_style(False)
        bottom.addWidget(self._mic_btn)

        self._open_btn = QPushButton(" Bari window")
        self._open_btn.setIcon(get_icon("expand", "#0B1021", 14))
        self._open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_btn.setFixedHeight(32)
        self._open_btn.setStyleSheet(
            "QPushButton { background: #00F5D4; color: #0B1021; border: none; "
            "border-radius: 12px; padding: 0 12px; font-size: 12px; font-weight: 700; }"
            "QPushButton:hover { background: #22FFE2; }"
        )
        self._open_btn.clicked.connect(self.expand_requested.emit)
        bottom.addWidget(self._open_btn)

        layout.addLayout(bottom)
        outer.addWidget(self._container)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # type: ignore[override]
        # Card surface is painted by cardContainer stylesheet + drop shadow.
        super().paintEvent(event)

    # ------------------------------------------------------------------ settings & helpers
    def _apply_settings(self) -> None:
        aot = self._settings.floating_card_always_on_top()
        self._aot_btn.setChecked(aot)
        self._update_aot_icon(aot)
        self._update_window_flags()
        self._conn_chip.set_network_state(self._conn_chip._is_online)

    def _update_aot_icon(self, checked: bool) -> None:
        self._aot_btn.setIcon(get_icon("pin", color="#00F5D4" if checked else "#94A3B8", size=14))

    def _update_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if self._aot_btn.isChecked():
            flags |= Qt.WindowType.WindowStaysOnTopHint
        was_visible = self.isVisible()
        self.setWindowFlags(flags)
        if was_visible:
            self.show()

    def _on_always_on_top_toggled(self, checked: bool) -> None:
        self._update_aot_icon(checked)
        self._settings.set_floating_card_always_on_top(checked)
        self._settings.sync()
        self._update_window_flags()
        self.always_on_top_toggled.emit(checked)

    def _on_mic_btn_toggled(self, checked: bool) -> None:
        self._mic_active = checked
        self._refresh_mic_style(checked)
        self.mic_toggled.emit(checked)

    def _refresh_mic_style(self, active: bool) -> None:
        color = "#0B1021" if active else "#00F5D4"
        self._mic_btn.setIcon(get_icon("mic", color=color, size=16))
        if active:
            self._mic_btn.setStyleSheet(
                "QPushButton { background: #00F5D4; border: 1px solid #00F5D4; border-radius: 17px; }"
            )
        else:
            self._mic_btn.setStyleSheet(
                "QPushButton { background: rgba(11, 16, 33, 0.8); border: 1px solid #1B264F; border-radius: 17px; }"
                "QPushButton:hover { border-color: #00F5D4; }"
            )

    def _on_connectivity_changed(self, mode: str) -> None:
        self._settings.set_connectivity(mode)
        self._settings.sync()
        self._conn_chip._refresh()

    def _on_language_changed(self, code: str) -> None:
        self._settings.set_language(code)
        self._settings.sync()
        self.language_changed.emit(code)

    def _on_language_change_requested(self, code: str) -> None:
        self._settings.set_language(code)
        self._settings.sync()
        self._language.set_language(code)
        self.language_changed.emit(code)
        self._set_transcript_fade(
            f"Language switched to {self._settings.language_name_for_code(code)}."
        )

    def set_network_online(self, is_online: bool) -> None:
        self._conn_chip.set_network_state(is_online)
        if is_online:
            self._offline_banner.hide_banner()
        else:
            self._offline_banner.show_banner()

    def _set_transcript_fade(self, text: str) -> None:
        self._transcript_label.setText(text)
        self._fade_anim.stop()
        self._fade_anim.start()

    # ------------------------------------------------------------------ dragging
    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.position().toPoint()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging:
            self.move(self.mapToGlobal(event.position().toPoint() - self._drag_offset))
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._settings.set_floating_card_pos(self.pos())
            self._settings.sync()
            event.accept()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._settings.set_floating_card_size(self.size())
        self._settings.sync()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.close_requested.emit()
        event.ignore()

    # ------------------------------------------------------------------ state & pipeline bindings
    def _on_status_text_changed(self, text: str) -> None:
        self._status_label.setText(text)

    def _on_state_changed(self, state: AssistantState) -> None:
        dot_colors = {
            AssistantState.IDLE: "#00F5D4",
            AssistantState.LISTENING: "#00F5D4",
            AssistantState.THINKING: "#7928CA",
            AssistantState.SPEAKING: "#10B981",
            AssistantState.ERROR: "#EF4444",
        }
        col = dot_colors.get(state, "#00F5D4")
        self._status_dot.set_color(col)
        self._status_label.setStyleSheet(
            f"color: {col}; font-size: 13px; font-weight: 700; background: transparent;"
        )
        if state is AssistantState.LISTENING:
            self._status_label.setText("Sun raha hoon...")
            self._response.setText("")

    def _on_transcript_changed(self, text: str) -> None:
        if text:
            self._set_transcript_fade(text)

    def _on_response_changed(self, text: str) -> None:
        if text:
            self._response.setText(text)

    def _on_partial_transcript(self, text: str) -> None:
        self._set_transcript_fade(text)

    def _on_final_transcript(self, text: str) -> None:
        self._set_transcript_fade(text)

    def _on_response_text(self, text: str) -> None:
        self._response.setText(text)

    def _on_tts_state(self, active: bool) -> None:
        self._status_label.setText("Jawab de raha hoon..." if active else self._fsm.status_text)

    def _on_tts_amplitude(self, level: float) -> None:
        self._orb.audioLevel = level
        self._orb.update()

    def _on_wake_word(self) -> None:
        self._set_transcript_fade("Wake word sun diya. Boliye...")

    def _on_pipeline_error(self, error: str) -> None:
        self._response.setText(f"<span style='color:#EF4444'>{error}</span>")

    def _on_listening_state(self, active: bool) -> None:
        if self._mic_btn.isChecked() != active:
            self._mic_btn.blockSignals(True)
            self._mic_btn.setChecked(active)
            self._refresh_mic_style(active)
            self._mic_btn.blockSignals(False)
        if active:
            self._status_label.setText("Sun raha hoon...")
