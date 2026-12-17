"""Layer 3: Expandable Main Window — Multi-Panel Dark Glassmorphism Dashboard.

- Left Sidebar: Navigation tabs (Home, Chat History, Settings, System Control)
  with vector icons and glowing active states.
- Center Conversation Area: Message bubbles with typography hierarchy,
  user command card, Eman audio-wave message bubble with custom QPainter
  waveform player, and bottom bar (text input + circular glow Mic button +
  Language & Offline chips + Send).
- Right / Settings Panel: Clean categorized settings (Language radio buttons
  in native scripts, Offline/Online mode toggle, Privacy/Permissions toggles
  with subtitles, System Control safeguards).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.assistant import AssistantState
from core.settings import Settings
from ui.icons import get_icon, get_pixmap
from ui.widgets.accent_button import AccentButton, GhostButton
from ui.widgets.connectivity_chip import ConnectivityModeChip
from ui.widgets.language_selector import LanguageSelector
from ui.widgets.permissions_screen import PermissionsScreen


class TitleBar(QWidget):
    """Frameless window title bar with vector window controls."""

    def __init__(self, window: QMainWindow, parent=None) -> None:
        super().__init__(parent)
        self._window = window
        self._dragging = False
        self._drag_offset = QPoint()
        self.setObjectName("titleBar")
        self.setFixedHeight(44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(10)

        logo = QLabel()
        logo.setFixedSize(18, 18)
        logo.setPixmap(get_pixmap("logo", color="#00F5D4", size=18))
        logo.setStyleSheet("background: transparent;")

        self._title = QLabel("Eman Voice Assistant")
        self._title.setObjectName("appTitle")

        layout.addWidget(logo)
        layout.addWidget(self._title)
        layout.addStretch()

        self._btn_min = self._make_win_btn("minimize", "#E8EEF7", "#1B264F")
        self._btn_max = self._make_win_btn("maximize", "#E8EEF7", "#1B264F")
        self._btn_close = self._make_win_btn("close", "#E8EEF7", "#EF4444")

        self._btn_min.clicked.connect(window.showMinimized)
        self._btn_max.clicked.connect(self._toggle_maximize)
        self._btn_close.clicked.connect(window.close)

        layout.addWidget(self._btn_min)
        layout.addWidget(self._btn_max)
        layout.addWidget(self._btn_close)

    def _make_win_btn(self, icon_name: str, color: str, hover_bg: str) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(32, 28)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setIcon(get_icon(icon_name, color=color, size=14))
        btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 8px; }}"
            f"QPushButton:hover {{ background: {hover_bg}; }}"
        )
        return btn

    def _toggle_maximize(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
            self._btn_max.setIcon(get_icon("maximize", color="#E8EEF7", size=14))
        else:
            self._window.showMaximized()
            self._btn_max.setIcon(get_icon("restore", color="#E8EEF7", size=14))

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.position().toPoint()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging and not self._window.isMaximized():
            self._window.move(self.mapToGlobal(event.position().toPoint() - self._drag_offset))
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        self._toggle_maximize()


class _WaveformCanvas(QWidget):
    """Custom QPainter audio waveform bars with playback progress."""

    BAR_HEIGHTS = (
        0.35, 0.55, 0.85, 0.45, 0.95, 0.70, 0.40, 0.88,
        0.62, 0.92, 0.50, 0.75, 0.98, 0.60, 0.42, 0.82,
        0.65, 0.90, 0.48, 0.72, 0.54, 0.80, 0.45, 0.60,
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._progress = 0.35
        self._playing = False
        self._tick = 0
        self.setFixedHeight(28)
        self.setMinimumWidth(160)

    def set_state(self, playing: bool, progress: float, tick: int) -> None:
        self._playing = playing
        self._progress = progress
        self._tick = tick
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)

        n = len(self.BAR_HEIGHTS)
        w = self.width()
        h = self.height()
        step = w / max(1, n)
        bar_w = max(2.5, step * 0.55)

        for i, base in enumerate(self.BAR_HEIGHTS):
            amp = base
            if self._playing:
                amp = max(0.2, min(1.0, base + 0.18 * math.sin(self._tick * 0.4 + i * 0.6)))
            bh = max(4.0, (h - 4) * amp)
            x = i * step + (step - bar_w) / 2.0
            y = (h - bh) / 2.0
            active = (i / n) <= self._progress
            p.setBrush(QColor("#00F5D4" if active else "#1B264F"))
            p.drawRoundedRect(QRectF(x, y, bar_w, bh), bar_w / 2, bar_w / 2)


class AudioWaveformPlayer(QWidget):
    """Custom audio waveform player embedded in Eman response bubbles."""

    def __init__(self, duration_text: str = "0:04", parent=None) -> None:
        super().__init__(parent)
        self._playing = False
        self._progress = 0.0
        self._tick = 0

        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._advance)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)

        self._play_btn = QPushButton()
        self._play_btn.setFixedSize(26, 26)
        self._play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._play_btn.setIcon(get_icon("play", color="#0B1021", size=12))
        self._play_btn.setStyleSheet(
            "QPushButton { background: #00F5D4; border: none; border-radius: 13px; }"
            "QPushButton:hover { background: #22FFE2; }"
        )
        self._play_btn.clicked.connect(self._toggle_play)

        self._canvas = _WaveformCanvas()
        self._time_lbl = QLabel(duration_text)
        self._time_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; font-weight: 600; background: transparent;")

        row.addWidget(self._play_btn)
        row.addWidget(self._canvas, stretch=1)
        row.addWidget(self._time_lbl)

    def _toggle_play(self) -> None:
        self._playing = not self._playing
        self._play_btn.setIcon(
            get_icon("pause" if self._playing else "play", color="#0B1021", size=12)
        )
        if self._playing:
            if self._progress >= 1.0:
                self._progress = 0.0
            self._timer.start()
        else:
            self._timer.stop()
        self._canvas.set_state(self._playing, self._progress, self._tick)

    def _advance(self) -> None:
        self._tick += 1
        self._progress += 0.03
        if self._progress >= 1.0:
            self._progress = 1.0
            self._playing = False
            self._timer.stop()
            self._play_btn.setIcon(get_icon("play", color="#0B1021", size=12))
        self._canvas.set_state(self._playing, self._progress, self._tick)


class MessageBubble(QFrame):
    """Styled conversation card for User commands or Eman audio-wave responses."""

    def __init__(self, speaker: str, text: str, with_waveform: bool = False, parent=None) -> None:
        super().__init__(parent)
        is_user = speaker.lower() == "you"
        is_system = speaker.lower() == "system"

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        card = QFrame()
        card.setMaximumWidth(560)
        if is_user:
            card.setStyleSheet(
                "QFrame { background: rgba(0, 245, 212, 0.10); border: 1px solid rgba(0, 245, 212, 0.35); border-radius: 16px; }"
            )
        elif is_system:
            card.setStyleSheet(
                "QFrame { background: rgba(121, 40, 202, 0.12); border: 1px solid rgba(121, 40, 202, 0.35); border-radius: 14px; }"
            )
        else:
            card.setStyleSheet(
                "QFrame { background: #131C38; border: 1px solid #1B264F; border-radius: 16px; }"
            )

        col = QVBoxLayout(card)
        col.setContentsMargins(14, 10, 14, 10)
        col.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        badge = QLabel()
        badge.setFixedSize(14, 14)
        badge_icon = "mic" if is_user else ("system_control" if is_system else "logo")
        badge_col = "#00F5D4" if is_user else ("#A855F7" if is_system else "#10B981")
        badge.setPixmap(get_pixmap(badge_icon, color=badge_col, size=14))
        badge.setStyleSheet("background: transparent; border: none;")

        name_lbl = QLabel(speaker)
        name_lbl.setStyleSheet(
            f"color: {badge_col}; font-size: 11px; font-weight: 700; letter-spacing: 0.4px; background: transparent; border: none;"
        )
        header.addWidget(badge)
        header.addWidget(name_lbl)
        header.addStretch()
        col.addLayout(header)

        body = QLabel(text)
        body.setWordWrap(True)
        body.setStyleSheet(
            "color: #E8EEF7; font-size: 13px; line-height: 1.4; background: transparent; border: none;"
        )
        col.addWidget(body)

        if with_waveform and not is_user and not is_system:
            mode = QLabel("TEXT RESPONSE  ·  READY")
            mode.setObjectName("responseMode")
            col.addWidget(mode)

        if is_user:
            outer.addStretch()
            outer.addWidget(card)
        else:
            outer.addWidget(card)
            outer.addStretch()


class ChatView(QWidget):
    """Center conversation panel with message bubbles, waveform player & bottom bar."""

    message_sent = Signal(str)
    language_changed = Signal(str)
    connectivity_changed = Signal(str)

    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setObjectName("conversationPanel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self._title = QLabel("Home")
        self._title.setObjectName("conversationTitle")
        header.addWidget(self._title)
        header.addStretch()
        self._conn_chip = ConnectivityModeChip(self._settings)
        self._conn_chip.connectivity_changed.connect(self.connectivity_changed.emit)
        header.addWidget(self._conn_chip)
        layout.addLayout(header)

        # Scrollable message stream
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._feed_widget = QWidget()
        self._feed_widget.setStyleSheet("background: transparent;")
        self._feed_layout = QVBoxLayout(self._feed_widget)
        self._feed_layout.setContentsMargins(4, 4, 8, 4)
        self._feed_layout.setSpacing(12)
        self._feed_layout.addStretch()
        self._scroll.setWidget(self._feed_widget)
        layout.addWidget(self._scroll, stretch=1)

        welcome = QLabel("SYSTEM ONLINE  ·  TEXT INTERFACE")
        welcome.setObjectName("welcomeEyebrow")
        welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._feed_layout.insertWidget(0, welcome)

        # Bottom input bar
        bar = QFrame()
        bar.setObjectName("inputBar")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(12, 8, 12, 8)
        bar_layout.setSpacing(10)

        self._lang_selector = LanguageSelector(self._settings, self._settings.language())
        self._lang_selector.language_changed.connect(self.language_changed.emit)

        self._input = QTextEdit()
        self._input.setObjectName("messageInput")
        self._input.setPlaceholderText("Eman se kuch poochein ya command likhein...")
        self._input.setMaximumHeight(42)
        self._input.installEventFilter(self)

        self._send_btn = QPushButton()
        self._send_btn.setFixedSize(40, 40)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setIcon(get_icon("send", color="#0B1021", size=16))
        self._send_btn.setStyleSheet(
            "QPushButton { background: #00F5D4; border: none; border-radius: 20px; }"
            "QPushButton:hover { background: #22FFE2; }"
        )
        self._send_btn.clicked.connect(self._emit_message)

        bar_layout.addWidget(self._lang_selector)
        bar_layout.addWidget(self._input, stretch=1)
        bar_layout.addWidget(self._send_btn)
        layout.addWidget(bar)

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        if obj is self._input and event.type() == QEvent.Type.KeyPress:
            key = event.key() if isinstance(event, QKeyEvent) else 0
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self._emit_message()
                return True
        return super().eventFilter(obj, event)

    def _emit_message(self) -> None:
        text = self._input.toPlainText().strip()
        if text:
            self._input.clear()
            self.message_sent.emit(text)

    def append_message(self, speaker: str, text: str, with_waveform: bool = False) -> None:
        idx = max(0, self._feed_layout.count() - 1)
        bubble = MessageBubble(speaker, text, with_waveform=with_waveform)
        self._feed_layout.insertWidget(idx, bubble)
        QTimer.singleShot(
            20,
            lambda: self._scroll.verticalScrollBar().setValue(
                self._scroll.verticalScrollBar().maximum()
            ),
        )

    def set_listening(self, active: bool) -> None:
        """Keep compatibility with state updates; there is no voice control here."""


class HistoryView(QWidget):
    """Searchable chat history view."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dashboardPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(12)

        title = QLabel("Chat History")
        title.setObjectName("conversationTitle")
        layout.addWidget(title)

        self._list = QListWidget()
        self._list.setStyleSheet(
            "QListWidget { background: #131C38; border: 1px solid #1B264F; border-radius: 16px; padding: 8px; }"
            "QListWidget::item { padding: 10px 12px; border-radius: 10px; color: #E8EEF7; }"
            "QListWidget::item:hover { background: rgba(0, 245, 212, 0.08); }"
        )
        self._list.addItem("Project ka status batao  —  Project abhi 70% mukammal hai.")
        layout.addWidget(self._list, stretch=1)

    def add_entry(self, text: str) -> None:
        self._list.insertItem(0, text)

    def filter_entries(self, query: str) -> None:
        q = query.strip().lower()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(q) and q not in item.text().lower())


class SettingsView(QWidget):
    """Categorized Settings Panel: Language radio buttons, Mode toggle, Privacy, System Control."""

    hotkey_changed = Signal(str)
    language_changed = Signal(str)
    connectivity_changed = Signal(str)
    always_on_top_changed = Signal(bool)

    def __init__(self, settings: Settings, compact: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._compact = compact
        self.setObjectName("settingsPanel")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16 if compact else 24, 16, 16 if compact else 24, 24)
        layout.setSpacing(14)

        title = QLabel("Quick Settings" if compact else "Settings")
        title.setObjectName("settingsTitle")
        if compact:
            title.setStyleSheet("color: #E8EEF7; font-size: 16px; font-weight: 700; background: transparent;")
        subtitle = QLabel("Preferences persist automatically.")
        subtitle.setObjectName("settingsSubtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # ---- 1. Language (radio buttons in native scripts)
        lang_card = self._make_card("Language (Native Script)")
        lang_layout = lang_card.layout()
        self._lang_group = QButtonGroup(self)
        self._lang_radios: dict[str, QRadioButton] = {}
        current_lang = self._settings.language()
        for display_name, code in Settings.LANGUAGES:
            rb = QRadioButton(display_name)
            rb.setChecked(code == current_lang)
            rb.toggled.connect(lambda checked, c=code: self._on_lang_radio(c, checked))
            self._lang_group.addButton(rb)
            self._lang_radios[code] = rb
            lang_layout.addWidget(rb)
        layout.addWidget(lang_card)

        # ---- 2. Offline / Online Mode Toggle
        mode_card = self._make_card("Connectivity Mode")
        mode_layout = mode_card.layout()
        self._mode_buttons: dict[str, QPushButton] = {}
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        for m_key, m_label in (("Auto", "Auto"), ("Online", "Online"), ("Offline", "Offline")):
            btn = QPushButton(m_label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, mk=m_key: self._on_mode_btn(mk))
            self._mode_buttons[m_key] = btn
            mode_row.addWidget(btn)
        mode_layout.addLayout(mode_row)
        self._refresh_mode_buttons(self._settings.connectivity())
        layout.addWidget(mode_card)

        # ---- 3. Privacy & Permissions
        perm_card = self._make_card("Privacy & Permissions")
        self._permissions = PermissionsScreen(self._settings)
        perm_card.layout().addWidget(self._permissions)
        layout.addWidget(perm_card)

        # ---- 4. System Control & Safeguards
        sys_card = self._make_card("System Control & Voice")
        sys_layout = sys_card.layout()

        hk_row = QHBoxLayout()
        hk_lbl = QLabel("Global Hotkey")
        hk_lbl.setObjectName("settingsFieldLabel")
        self._hotkey_edit = QLineEdit(self._settings.hotkey())
        self._hotkey_edit.setMaximumWidth(140)
        self._hotkey_edit.editingFinished.connect(
            lambda: self.hotkey_changed.emit(self._hotkey_edit.text())
        )
        hk_row.addWidget(hk_lbl)
        hk_row.addStretch()
        hk_row.addWidget(self._hotkey_edit)
        sys_layout.addLayout(hk_row)

        self._aot = QCheckBox("Floating card always on top")
        self._aot.setChecked(self._settings.always_on_top())
        self._aot.toggled.connect(self.always_on_top_changed.emit)
        sys_layout.addWidget(self._aot)

        op_row = QHBoxLayout()
        op_lbl = QLabel("Mini Orb Opacity")
        op_lbl.setObjectName("settingsFieldLabel")
        self._opacity = QSlider(Qt.Orientation.Horizontal)
        self._opacity.setRange(40, 100)
        self._opacity.setValue(int(self._settings.orb_opacity() * 100))
        op_row.addWidget(op_lbl)
        op_row.addWidget(self._opacity)
        sys_layout.addLayout(op_row)

        ww_row = QHBoxLayout()
        ww_lbl = QLabel("Wake Word")
        ww_lbl.setObjectName("settingsFieldLabel")
        self._wake_word_combo = QComboBox()
        self._wake_word_combo.addItems(["Disabled", "Eman", "Hey Eman"])
        ww_index = {"None": 0, "Eman": 1, "Hey Eman": 2}.get(self._settings.wake_word() or "None", 0)
        self._wake_word_combo.setCurrentIndex(ww_index)
        self._wake_word_combo.currentTextChanged.connect(self._on_wake_word_changed)
        ww_row.addWidget(ww_lbl)
        ww_row.addStretch()
        ww_row.addWidget(self._wake_word_combo)
        sys_layout.addLayout(ww_row)

        btn_row = QHBoxLayout()
        self._open_card_btn = GhostButton("Show Floating Card")
        self._reset_orb_btn = GhostButton("Reset Orb")
        btn_row.addWidget(self._open_card_btn)
        btn_row.addWidget(self._reset_orb_btn)
        sys_layout.addLayout(btn_row)

        layout.addWidget(sys_card)
        layout.addStretch()

        scroll.setWidget(body)
        outer.addWidget(scroll)

    def _make_card(self, header_text: str) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(10)
        hdr = QLabel(header_text)
        hdr.setObjectName("settingsCardHeader")
        col.addWidget(hdr)
        return card

    def _on_lang_radio(self, code: str, checked: bool) -> None:
        if checked:
            self.language_changed.emit(code)

    def _on_mode_btn(self, mode: str) -> None:
        self._refresh_mode_buttons(mode)
        self.connectivity_changed.emit(mode)

    def _refresh_mode_buttons(self, active_mode: str) -> None:
        for key, btn in self._mode_buttons.items():
            is_active = key == active_mode
            btn.setChecked(is_active)
            if is_active:
                btn.setStyleSheet(
                    "QPushButton { background: rgba(0, 245, 212, 0.16); color: #00F5D4; "
                    "border: 1px solid #00F5D4; border-radius: 10px; padding: 6px 10px; font-weight: 700; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background: #0B1021; color: #94A3B8; "
                    "border: 1px solid #1B264F; border-radius: 10px; padding: 6px 10px; font-weight: 600; }"
                    "QPushButton:hover { color: #E8EEF7; border-color: #00F5D4; }"
                )

    def _on_wake_word_changed(self, text: str) -> None:
        mapping = {"Disabled": None, "Eman": "Eman", "Hey Eman": "Hey Eman"}
        self._settings.set_wake_word(mapping.get(text))
        self._settings.sync()

    # ------------------------------------------------------------------ public sync
    def set_language(self, code: str) -> None:
        rb = self._lang_radios.get(code)
        if rb and not rb.isChecked():
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)

    def set_connectivity(self, mode: str) -> None:
        self._refresh_mode_buttons(mode)

    def set_always_on_top(self, checked: bool) -> None:
        self._aot.setChecked(checked)

    def set_hotkey_text(self, text: str) -> None:
        self._hotkey_edit.setText(text)

    def set_orb_opacity(self, value: int) -> None:
        self._opacity.setValue(value)


class SystemControlView(QWidget):
    """System Control & Safeguards dashboard tab."""

    command_triggered = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("systemControlPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(14)

        title = QLabel("System Control & Safeguards")
        title.setObjectName("conversationTitle")
        sub = QLabel(
            "Safe local actions execute immediately; sensitive actions require Layer 4 Red Warning confirmation."
        )
        sub.setObjectName("settingsSubtitle")
        sub.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(sub)

        safe_card = QFrame()
        safe_card.setObjectName("settingsCard")
        sc_layout = QVBoxLayout(safe_card)
        sc_layout.setContentsMargins(16, 14, 16, 16)
        sc_layout.setSpacing(10)
        hdr = QLabel("Quick Local Actions")
        hdr.setObjectName("settingsCardHeader")
        sc_layout.addWidget(hdr)

        row = QHBoxLayout()
        row.setSpacing(10)
        for label, cmd in (
            ("Project Status", "Project ka status batao"),
            ("Play / Pause Media", "Song play karo"),
            ("Volume Down", "Volume kam karo"),
            ("Volume Up", "Volume barhao"),
        ):
            b = GhostButton(label)
            b.clicked.connect(lambda _=False, c=cmd: self.command_triggered.emit(c))
            row.addWidget(b)
        sc_layout.addLayout(row)
        layout.addWidget(safe_card)

        guard_card = QFrame()
        guard_card.setObjectName("settingsCard")
        gc_layout = QVBoxLayout(guard_card)
        gc_layout.setContentsMargins(16, 14, 16, 16)
        gc_layout.setSpacing(8)
        ghdr = QLabel("Protected Actions (Require Red Warning Confirmation)")
        ghdr.setObjectName("settingsCardHeader")
        gc_layout.addWidget(ghdr)

        for item in (
            "File or folder deletion",
            "System shutdown or restart",
            "Sending messages or emails",
            "Modifying core system settings",
        ):
            lbl = QLabel(f"•  {item}")
            lbl.setStyleSheet("color: #94A3B8; font-size: 13px; background: transparent;")
            gc_layout.addWidget(lbl)

        layout.addWidget(guard_card)
        layout.addStretch()


class MainWindow(QMainWindow):
    """Expandable full desktop dashboard: sidebar, center chat, right quick-settings."""

    def __init__(self, settings: Settings, assistant, hotkey_manager, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._assistant = assistant
        self._hotkey = hotkey_manager

        self.setObjectName("mainWindow")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Eman")

        self.resize(settings.main_window_size())
        self.move(settings.main_window_pos())
        if settings.main_window_maximized():
            self.showMaximized()

        shell = QWidget()
        shell.setObjectName("mainShell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self._title_bar = TitleBar(self)
        shell_layout.addWidget(self._title_bar)

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # ---- Left Sidebar
        self._sidebar = QWidget()
        self._sidebar.setObjectName("sidebar")
        sb_layout = QVBoxLayout(self._sidebar)
        sb_layout.setContentsMargins(0, 16, 0, 16)
        sb_layout.setSpacing(12)

        logo_row = QHBoxLayout()
        logo_row.setContentsMargins(18, 4, 16, 4)
        logo_row.setSpacing(8)
        sb_icon = QLabel()
        sb_icon.setFixedSize(20, 20)
        sb_icon.setPixmap(get_pixmap("logo", color="#00F5D4", size=20))
        sb_icon.setStyleSheet("background: transparent;")
        self._logo = QLabel("Eman")
        self._logo.setObjectName("sidebarLogo")
        logo_row.addWidget(sb_icon)
        logo_row.addWidget(self._logo)
        logo_row.addStretch()
        sb_layout.addLayout(logo_row)

        search_wrap = QHBoxLayout()
        search_wrap.setContentsMargins(14, 0, 14, 4)
        self._search = QLineEdit()
        self._search.setObjectName("historySearch")
        self._search.setPlaceholderText("Search history...")
        self._search.addAction(
            get_icon("search", color="#94A3B8", size=14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        search_wrap.addWidget(self._search)
        sb_layout.addLayout(search_wrap)

        self._nav = QListWidget()
        self._nav.setObjectName("navList")
        self._nav.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        nav_items = (
            ("Home", "home"),
            ("Chat History", "history"),
            ("Settings", "settings"),
            ("System Control", "system_control"),
        )
        for label, icon_name in nav_items:
            item = QListWidgetItem(get_icon(icon_name, color="#94A3B8", size=16), label)
            self._nav.addItem(item)
        self._nav.setCurrentRow(0)
        self._nav.currentRowChanged.connect(self._on_nav_changed)
        sb_layout.addWidget(self._nav)
        sb_layout.addStretch()

        content_layout.addWidget(self._sidebar)

        # ---- Center Stack + Right Settings Panel
        self._stack = QStackedWidget()
        self._chat_view = ChatView(settings)
        self._history_view = HistoryView()
        self._settings_view = SettingsView(settings, compact=False)
        self._system_view = SystemControlView()

        # Home page combines Center Conversation Area + Right Quick-Settings Panel
        home_page = QWidget()
        home_page.setObjectName("dashboardPage")
        home_layout = QHBoxLayout(home_page)
        home_layout.setContentsMargins(0, 0, 0, 0)
        home_layout.setSpacing(0)
        home_layout.addWidget(self._chat_view, stretch=1)

        right_divider = QFrame()
        right_divider.setFixedWidth(1)
        right_divider.setStyleSheet("background: #1B264F;")
        home_layout.addWidget(right_divider)

        self._quick_settings = SettingsView(settings, compact=True)
        self._quick_settings.setFixedWidth(300)
        home_layout.addWidget(self._quick_settings)

        self._stack.addWidget(home_page)           # index 0: Home
        self._stack.addWidget(self._history_view)  # index 1: Chat History
        self._stack.addWidget(self._settings_view) # index 2: Settings
        self._stack.addWidget(self._system_view)   # index 3: System Control

        content_layout.addWidget(self._stack, stretch=1)
        shell_layout.addWidget(content, stretch=1)
        self.setCentralWidget(shell)

        self._apply_settings()
        self._wire_signals()

    def _apply_settings(self) -> None:
        lang = self._settings.language()
        conn = self._settings.connectivity()
        hotkey = self._settings.hotkey()
        aot = self._settings.always_on_top()

        for panel in (self._settings_view, self._quick_settings):
            panel.set_language(lang)
            panel.set_connectivity(conn)
            panel.set_hotkey_text(hotkey)
            panel.set_always_on_top(aot)
            panel.set_orb_opacity(int(self._settings.orb_opacity() * 100))

        self._hotkey.set_hotkey(hotkey)

    def _on_nav_changed(self, row: int) -> None:
        self._stack.setCurrentIndex(row)
        nav_icons = ("home", "history", "settings", "system_control")
        for idx, icon_name in enumerate(nav_icons):
            color = "#00F5D4" if idx == row else "#94A3B8"
            self._nav.item(idx).setIcon(get_icon(icon_name, color=color, size=16))

    def _wire_signals(self) -> None:
        assistant = self._assistant
        assistant.stateChanged.connect(self._on_assistant_state)
        assistant.transcriptChanged.connect(self._on_assistant_transcript)
        assistant.responseChanged.connect(self._on_assistant_response)
        assistant.errorOccurred.connect(self._on_assistant_error)

        self._chat_view.message_sent.connect(assistant.send_text)
        self._chat_view.language_changed.connect(self._sync_language)
        self._chat_view.connectivity_changed.connect(self._sync_connectivity)

        self._search.textChanged.connect(self._history_view.filter_entries)
        self._system_view.command_triggered.connect(assistant.send_text)

        for panel in (self._settings_view, self._quick_settings):
            panel.language_changed.connect(self._sync_language)
            panel.connectivity_changed.connect(self._sync_connectivity)
            panel.always_on_top_changed.connect(self._sync_aot)
            panel.hotkey_changed.connect(self._on_hotkey_changed)

    def _sync_language(self, code: str) -> None:
        self._settings.set_language(code)
        self._settings.sync()
        self._settings_view.set_language(code)
        self._quick_settings.set_language(code)
        self._chat_view._lang_selector.set_language(code)

    def _sync_connectivity(self, mode: str) -> None:
        self._settings.set_connectivity(mode)
        self._settings.sync()
        self._settings_view.set_connectivity(mode)
        self._quick_settings.set_connectivity(mode)
        self._chat_view._conn_chip._current_mode = mode
        self._chat_view._conn_chip._refresh()

    def _sync_aot(self, checked: bool) -> None:
        self._settings.set_always_on_top(checked)
        self._settings.sync()
        self._settings_view.set_always_on_top(checked)
        self._quick_settings.set_always_on_top(checked)

    def _on_assistant_state(self, state: AssistantState) -> None:
        self._chat_view.set_listening(state is AssistantState.LISTENING)
        if state is AssistantState.THINKING:
            self._chat_view.append_message("System", "Soch raha hoon...")

    def _on_assistant_transcript(self, text: str) -> None:
        if text:
            self._chat_view.append_message("You", text)
            self._history_view.add_entry(f"You: {text}")

    def _on_assistant_response(self, text: str) -> None:
        if text:
            self._chat_view.append_message("Eman", text, with_waveform=True)
            self._history_view.add_entry(f"Eman: {text}")

    def _on_assistant_error(self, message: str) -> None:
        self._chat_view.append_message("System", f"Error: {message}")

    def _on_hotkey_changed(self, text: str) -> None:
        ok = self._hotkey.set_hotkey(text)
        if ok:
            self._settings.set_hotkey(text)
            self._settings.sync()
            self._settings_view.set_hotkey_text(text)
            self._quick_settings.set_hotkey_text(text)
        else:
            QMessageBox.warning(self, "Invalid hotkey", "Could not register that hotkey combination.")
            cur = self._settings.hotkey()
            self._settings_view.set_hotkey_text(cur)
            self._quick_settings.set_hotkey_text(cur)

    def moveEvent(self, event) -> None:  # type: ignore[override]
        super().moveEvent(event)
        if not self.isMaximized():
            self._settings.set_main_window_pos(self.pos())
            self._settings.sync()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if not self.isMaximized():
            self._settings.set_main_window_size(self.size())
            self._settings.sync()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._settings.set_main_window_maximized(self.isMaximized())
        if not self.isMaximized():
            self._settings.set_main_window_pos(self.pos())
            self._settings.set_main_window_size(self.size())
        self._settings.sync()
        super().closeEvent(event)
