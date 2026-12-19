"""In-window Settings overlay panel matching Image 1 (bottom-left)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.elevenlabs_tts import DEFAULT_VOICE_ID_EN, DEFAULT_VOICE_ID_UR, MONTHLY_CHAR_LIMIT
from core.settings_store import SettingsStore
from core.state_machine import AssistantMode
from core.strings_en import LANGUAGES, tr_key
from core.voice_stt import list_input_devices
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_icon, svg_pixmap
from widgets.segmented import SegmentedControl
from widgets.toggle import ToggleSwitch


class _SettingsCard(QWidget):
    """Chamfered cyan-bordered card container for SettingsPanel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(Metrics.SETTINGS_CARD_WIDTH, Metrics.SETTINGS_CARD_HEIGHT)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        painter.fillPath(path, qcolor(Colors.SURFACE, 245))
        painter.setPen(QPen(qcolor(Colors.CYAN, 65), 4.5))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 225), 1.6))
        painter.drawPath(path)
        painter.end()


class SettingsPanel(QWidget):
    """Dimmed-backdrop overlay inside MainWindow for Language, Mode, Permissions, and Voice."""

    closed = Signal()
    mic_test_toggled = Signal(bool)
    voice_test_requested = Signal()
    reset_assistant_requested = Signal()
    floating_requested = Signal()

    def __init__(
        self,
        store: SettingsStore,
        has_tts_key: bool = False,
        initial_tts_chars: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._has_tts_key = has_tts_key
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._card = _SettingsCard(self)
        outer.addWidget(self._card)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(24, 18, 22, 22)
        card_layout.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        gear_lbl = QLabel(self._card)
        gear_lbl.setPixmap(svg_pixmap("gear", Colors.CYAN, size=22))
        header.addWidget(gear_lbl)

        title = QLabel(tr_key("settings.title"), self._card)
        title.setFont(app_font(Metrics.DIALOG_TITLE_PX, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        header.addWidget(title)
        header.addStretch(1)

        self._close_btn = QPushButton(self._card)
        self._close_btn.setFixedSize(Metrics.SETTINGS_CLOSE_BUTTON_SIZE, Metrics.SETTINGS_CLOSE_BUTTON_SIZE)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setIcon(svg_icon("close", Colors.CYAN, size=18))
        self._close_btn.setIconSize(QSize(18, 18))
        self._close_btn.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: 6px; background: transparent; }}"
            f"QPushButton:hover {{ background-color: {Colors.CYAN_WASH}; }}"
        )
        self._close_btn.clicked.connect(self.close_panel)
        header.addWidget(self._close_btn)
        card_layout.addLayout(header)

        # Divider under header
        h_div = QWidget(self._card)
        h_div.setFixedHeight(Metrics.SETTINGS_DIVIDER_SIZE)
        h_div.setStyleSheet(f"background-color: {Colors.BORDER_DIM};")
        card_layout.addWidget(h_div)

        # Two-column body
        cols = QHBoxLayout()
        cols.setSpacing(24)

        # Left column: Language radios + Auto-detect toggle
        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        lang_hdr = QLabel(tr_key("settings.language"), self._card)
        lang_hdr.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        lang_hdr.setStyleSheet(f"color: {Colors.CYAN};")
        left_col.addWidget(lang_hdr)

        self._lang_group = QButtonGroup(self._card)
        self._lang_radios: dict[str, QRadioButton] = {}
        radio_qss = (
            f"QRadioButton {{ color: {Colors.TEXT}; spacing: 10px; padding: 2px 0; }}"
            f"QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 9px; "
            f"  border: 2px solid {Colors.CYAN}; background: transparent; }}"
            f"QRadioButton::indicator:checked {{ background-color: {Colors.CYAN}; "
            f"  border: 3px solid {Colors.SURFACE}; outline: 2px solid {Colors.CYAN}; }}"
        )
        for lang in LANGUAGES:
            rb = QRadioButton(lang.native_label, self._card)
            rb.setFont(app_font(Metrics.SETTINGS_TEXT_PX))
            rb.setCursor(Qt.CursorShape.PointingHandCursor)
            rb.setStyleSheet(radio_qss)
            rb.toggled.connect(
                lambda checked, code=lang.code: self._on_radio_toggled(code, checked)
            )
            self._lang_group.addButton(rb)
            self._lang_radios[lang.code] = rb
            left_col.addWidget(rb)

        left_col.addStretch(1)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(12)
        self._auto_detect_toggle = ToggleSwitch(self._store.auto_detect_language, self._card)
        self._auto_detect_toggle.toggled_changed.connect(self._store.set_auto_detect_language)
        auto_row.addWidget(self._auto_detect_toggle)

        auto_lbl = QLabel(tr_key("settings.auto_detect"), self._card)
        auto_lbl.setFont(app_font(Metrics.SETTINGS_SUBHEADING_PX))
        auto_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        auto_row.addWidget(auto_lbl, stretch=1)
        left_col.addLayout(auto_row)

        # Voice section (Microphone, Speech language, Level meter, Test button)
        voice_hdr = QLabel(tr_key("settings.voice"), self._card)
        voice_hdr.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        voice_hdr.setStyleSheet(f"color: {Colors.CYAN}; margin-top: 6px;")
        left_col.addWidget(voice_hdr)

        combo_qss = (
            f"QComboBox {{ background-color: {Colors.BG_DARK}; color: {Colors.TEXT}; "
            f"border: 1px solid {Colors.BORDER_DIM}; border-radius: 6px; padding: 4px 8px; }}"
            f"QComboBox:hover {{ border: 1px solid {Colors.CYAN}; }}"
            f"QComboBox QAbstractItemView {{ background-color: {Colors.SURFACE}; color: {Colors.TEXT}; "
            f"selection-background-color: {Colors.CYAN_SELECTION}; }}"
        )

        self._mic_combo = QComboBox(self._card)
        self._mic_combo.setFont(app_font(Metrics.SETTINGS_CONTROL_PX))
        self._mic_combo.setStyleSheet(combo_qss)
        self._populate_mics()
        self._mic_combo.currentIndexChanged.connect(self._on_mic_selected)
        left_col.addWidget(self._mic_combo)

        self._speech_lang_combo = QComboBox(self._card)
        self._speech_lang_combo.setFont(app_font(Metrics.SETTINGS_CONTROL_PX))
        self._speech_lang_combo.setStyleSheet(combo_qss)
        self._speech_lang_combo.addItem(
            f"{tr_key('settings.voice.speech_lang')}: {tr_key('settings.voice.speech_lang.auto')}",
            "auto",
        )
        for lang in LANGUAGES:
            self._speech_lang_combo.addItem(lang.native_label, lang.code)
        idx_lang = self._speech_lang_combo.findData(self._store.speech_language)
        if idx_lang >= 0:
            self._speech_lang_combo.setCurrentIndex(idx_lang)
        self._speech_lang_combo.currentIndexChanged.connect(self._on_speech_lang_selected)
        left_col.addWidget(self._speech_lang_combo)

        test_row = QHBoxLayout()
        test_row.setSpacing(8)
        self._mic_level = QProgressBar(self._card)
        self._mic_level.setRange(0, 100)
        self._mic_level.setValue(0)
        self._mic_level.setTextVisible(False)
        self._mic_level.setFixedHeight(Metrics.SETTINGS_METER_HEIGHT)
        self._mic_level.setStyleSheet(
            f"QProgressBar {{ background-color: {Colors.BG_DARK}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 5px; }}"
            f"QProgressBar::chunk {{ background-color: {Colors.CYAN}; border-radius: 4px; }}"
        )
        test_row.addWidget(self._mic_level, stretch=1)

        self._test_mic_btn = QPushButton(tr_key("settings.voice.test_mic"), self._card)
        self._test_mic_btn.setCheckable(True)
        self._test_mic_btn.setFixedHeight(Metrics.SETTINGS_TEST_BUTTON_HEIGHT)
        self._test_mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_mic_btn.setFont(app_font(Metrics.META_PX))
        self._test_mic_btn.setStyleSheet(
            f"QPushButton {{ background-color: {Colors.BG_DARK}; color: {Colors.TEXT}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 6px; padding: 0 10px; }}"
            f"QPushButton:checked {{ background-color: {Colors.CYAN_SELECTION}; color: {Colors.CYAN}; }}"
        )
        self._test_mic_btn.toggled.connect(self._on_test_toggled)
        test_row.addWidget(self._test_mic_btn)
        left_col.addLayout(test_row)

        hf_row = QHBoxLayout()
        hf_row.setSpacing(10)
        self._hf_toggle = ToggleSwitch(self._store.hands_free, self._card)
        self._hf_toggle.toggled_changed.connect(self._on_hands_free_toggled)
        hf_row.addWidget(self._hf_toggle)
        hf_lbl = QLabel(tr_key("settings.voice.hands_free"), self._card)
        hf_lbl.setFont(app_font(Metrics.SETTINGS_CONTROL_PX))
        hf_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        hf_row.addWidget(hf_lbl, stretch=1)
        self._hf_mute_btn = QPushButton(self._card)
        self._hf_mute_btn.setCheckable(True)
        self._hf_mute_btn.setChecked(self._store.hands_free_muted)
        self._hf_mute_btn.setEnabled(self._store.hands_free)
        self._hf_mute_btn.setToolTip(tr_key("settings.voice.hands_free_mute"))
        self._hf_mute_btn.setIcon(svg_icon("mic", Colors.CYAN, size=Metrics.SETTINGS_ICON_PX))
        self._hf_mute_btn.setStyleSheet(
            f"QPushButton {{ color: {Colors.CYAN}; background: {Colors.SURFACE}; "
            f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.CONTROL_RADIUS}px; }}"
            f"QPushButton:checked {{ color: {Colors.AMBER}; border-color: {Colors.AMBER}; }}"
        )
        self._hf_mute_btn.toggled.connect(self._store.set_hands_free_muted)
        hf_row.addWidget(self._hf_mute_btn)
        left_col.addLayout(hf_row)

        sens_row = QHBoxLayout()
        sens_row.setSpacing(8)
        sens_lbl = QLabel(tr_key("settings.voice.sensitivity"), self._card)
        sens_lbl.setFont(app_font(Metrics.META_PX))
        sens_lbl.setStyleSheet(f"color: {Colors.MUTED};")
        sens_row.addWidget(sens_lbl)
        self._sens_slider = QSlider(Qt.Orientation.Horizontal, self._card)
        self._sens_slider.setRange(10, 100)
        self._sens_slider.setValue(int(round(self._store.wake_sensitivity * 100)))
        self._sens_slider.valueChanged.connect(lambda v: self._store.set_wake_sensitivity(v / 100.0))
        sens_row.addWidget(self._sens_slider, stretch=1)
        left_col.addLayout(sens_row)

        self._consent_lbl = QLabel(tr_key("settings.voice.consent"), self._card)
        self._consent_lbl.setWordWrap(True)
        self._consent_lbl.setFont(app_font(Metrics.SETTINGS_FINE_PX))
        self._consent_lbl.setStyleSheet(f"color: {Colors.MUTED};")
        self._consent_lbl.setVisible(self._store.hands_free)
        left_col.addWidget(self._consent_lbl)

        cols.addLayout(left_col, stretch=1)

        # Vertical divider
        v_div = QWidget(self._card)
        v_div.setFixedWidth(Metrics.SETTINGS_DIVIDER_SIZE)
        v_div.setStyleSheet(f"background-color: {Colors.BORDER_DIM};")
        cols.addWidget(v_div)

        # Right column: Mode segmented + Permissions
        right_col = QVBoxLayout()
        right_col.setSpacing(12)

        mode_hdr = QLabel(tr_key("settings.mode"), self._card)
        mode_hdr.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        mode_hdr.setStyleSheet(f"color: {Colors.CYAN};")
        right_col.addWidget(mode_hdr)

        self._mode_seg = SegmentedControl(self._store.mode, self._card)
        self._mode_seg.mode_selected.connect(self._store.set_mode)
        right_col.addWidget(self._mode_seg)

        appearance_hdr = QLabel(tr_key("settings.center_display"), self._card)
        appearance_hdr.setFont(app_font(Metrics.SETTINGS_HEADING_PX, QFont.Weight.DemiBold))
        appearance_hdr.setStyleSheet(f"color: {Colors.CYAN};")
        right_col.addWidget(appearance_hdr)

        self._center_display_combo = QComboBox(self._card)
        self._center_display_combo.setFont(app_font(Metrics.SMALL_PX))
        self._center_display_combo.setStyleSheet(combo_qss)
        self._center_display_combo.addItem(tr_key("settings.center_portrait"), "portrait")
        self._center_display_combo.addItem(tr_key("settings.center_particles"), "particles")
        self._center_display_combo.setCurrentIndex(self._center_display_combo.findData(self._store.center_display))
        self._center_display_combo.currentIndexChanged.connect(
            lambda index: self._store.set_center_display(str(self._center_display_combo.itemData(index) or "portrait"))
        )
        right_col.addWidget(self._center_display_combo)

        self._view_mode_combo = QComboBox(self._card)
        self._view_mode_combo.setFont(app_font(Metrics.SMALL_PX))
        self._view_mode_combo.setStyleSheet(combo_qss)
        self._view_mode_combo.addItem(tr_key("titlebar.view.hologram"), True)
        self._view_mode_combo.addItem(tr_key("titlebar.view.simple"), False)
        self._view_mode_combo.setCurrentIndex(self._view_mode_combo.findData(self._store.hologram_mode))
        self._view_mode_combo.currentIndexChanged.connect(
            lambda index: self._store.set_hologram_mode(bool(self._view_mode_combo.itemData(index)))
        )
        right_col.addWidget(self._view_mode_combo)

        right_col.addSpacing(4)

        perm_hdr = QLabel(tr_key("settings.permissions"), self._card)
        perm_hdr.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        perm_hdr.setStyleSheet(f"color: {Colors.CYAN};")
        right_col.addWidget(perm_hdr)

        self._perm_toggles: dict[str, ToggleSwitch] = {}
        perm_specs = (
            ("microphone", "mic", "perm.mic.title", "perm.mic.subtitle"),
            ("files", "folder", "perm.files.title", "perm.files.subtitle"),
            ("system_control", "gear", "perm.system.title", "perm.system.subtitle"),
            ("apps_access", "grid", "perm.apps.title", "perm.apps.subtitle"),
        )
        for key, icon_name, title_k, sub_k in perm_specs:
            prow = QHBoxLayout()
            prow.setSpacing(12)

            ico = QLabel(self._card)
            ico.setPixmap(svg_pixmap(icon_name, Colors.CYAN, size=20))
            prow.addWidget(ico)

            txt_col = QVBoxLayout()
            txt_col.setSpacing(1)
            t_lbl = QLabel(tr_key(title_k), self._card)
            t_lbl.setFont(app_font(Metrics.SETTINGS_SUBHEADING_PX, QFont.Weight.Medium))
            t_lbl.setStyleSheet(f"color: {Colors.TEXT};")
            s_lbl = QLabel(tr_key(sub_k), self._card)
            s_lbl.setFont(app_font(Metrics.META_PX))
            s_lbl.setStyleSheet(f"color: {Colors.MUTED};")
            txt_col.addWidget(t_lbl)
            txt_col.addWidget(s_lbl)
            prow.addLayout(txt_col, stretch=1)

            tog = ToggleSwitch(self._store.get_permission(key), self._card)
            tog.toggled_changed.connect(lambda val, k=key: self._store.set_permission(k, val))
            self._perm_toggles[key] = tog
            prow.addWidget(tog)

            right_col.addLayout(prow)

        # ElevenLabs Voice output controls
        tts_row = QHBoxLayout()
        tts_row.setSpacing(10)
        self._voice_replies_toggle = ToggleSwitch(
            self._store.get_voice_replies(self._has_tts_key), self._card
        )
        self._voice_replies_toggle.toggled_changed.connect(self._store.set_voice_replies)
        tts_row.addWidget(self._voice_replies_toggle)
        vr_lbl = QLabel(tr_key("settings.voice.replies"), self._card)
        vr_lbl.setFont(app_font(Metrics.SETTINGS_CONTROL_PX))
        vr_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        tts_row.addWidget(vr_lbl, stretch=1)

        self._test_voice_btn = QPushButton(tr_key("settings.voice.test_voice"), self._card)
        self._test_voice_btn.setFixedHeight(Metrics.SETTINGS_TEST_BUTTON_HEIGHT)
        self._test_voice_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._test_voice_btn.setFont(app_font(Metrics.META_PX))
        self._test_voice_btn.setStyleSheet(
            f"QPushButton {{ background-color: {Colors.BG_DARK}; color: {Colors.TEXT}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 6px; padding: 0 10px; }}"
            f"QPushButton:hover {{ background-color: {Colors.CYAN_HIGHLIGHT}; }}"
        )
        self._test_voice_btn.clicked.connect(self.voice_test_requested.emit)
        tts_row.addWidget(self._test_voice_btn)
        right_col.addLayout(tts_row)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(8)
        vol_lbl = QLabel(tr_key("settings.voice.volume"), self._card)
        vol_lbl.setFont(app_font(Metrics.META_PX))
        vol_lbl.setStyleSheet(f"color: {Colors.MUTED};")
        vol_row.addWidget(vol_lbl)
        self._vol_slider = QSlider(Qt.Orientation.Horizontal, self._card)
        self._vol_slider.setRange(0, 100)
        self._vol_slider.setValue(int(round(self._store.tts_volume * 100)))
        self._vol_slider.valueChanged.connect(lambda v: self._store.set_tts_volume(v / 100.0))
        vol_row.addWidget(self._vol_slider, stretch=1)
        right_col.addLayout(vol_row)

        vp_row = QHBoxLayout()
        vp_row.setSpacing(8)
        self._en_voice_combo = QComboBox(self._card)
        self._en_voice_combo.setFont(app_font(Metrics.META_PX))
        self._en_voice_combo.setStyleSheet(combo_qss)
        self._en_voice_combo.addItem(f"{tr_key('settings.voice.voice_en')}: Sarah", DEFAULT_VOICE_ID_EN)
        self._en_voice_combo.currentIndexChanged.connect(
            lambda: self._store.set_voice_id_en(str(self._en_voice_combo.currentData() or ""))
        )
        vp_row.addWidget(self._en_voice_combo, stretch=1)

        self._ur_voice_combo = QComboBox(self._card)
        self._ur_voice_combo.setFont(app_font(Metrics.META_PX))
        self._ur_voice_combo.setStyleSheet(combo_qss)
        self._ur_voice_combo.addItem(f"{tr_key('settings.voice.voice_ur')}: Sarah", DEFAULT_VOICE_ID_UR)
        self._ur_voice_combo.currentIndexChanged.connect(
            lambda: self._store.set_voice_id_ur(str(self._ur_voice_combo.currentData() or ""))
        )
        vp_row.addWidget(self._ur_voice_combo, stretch=1)
        right_col.addLayout(vp_row)

        self._usage_lbl = QLabel(
            tr_key("settings.voice.usage", used=initial_tts_chars, limit=MONTHLY_CHAR_LIMIT),
            self._card,
        )
        self._usage_lbl.setFont(app_font(Metrics.META_PX))
        self._usage_lbl.setStyleSheet(f"color: {Colors.CYAN};")
        right_col.addWidget(self._usage_lbl)

        self._ur_fallback_lbl = QLabel(tr_key("settings.voice.ur_unavailable"), self._card)
        self._ur_fallback_lbl.setFont(app_font(Metrics.SETTINGS_FINE_PX))
        self._ur_fallback_lbl.setStyleSheet(f"color: {Colors.AMBER};")
        self._ur_fallback_lbl.setVisible(False)
        right_col.addWidget(self._ur_fallback_lbl)

        attrib_lbl = QLabel(tr_key("settings.voice.attribution"), self._card)
        attrib_lbl.setFont(app_font(Metrics.SETTINGS_FINE_PX))
        attrib_lbl.setStyleSheet(f"color: {Colors.MUTED};")
        right_col.addWidget(attrib_lbl)

        settings_actions = QHBoxLayout()
        settings_actions.setSpacing(Metrics.SETTINGS_ACTION_GAP)
        self._reset_btn = QPushButton(tr_key("settings.reset_assistant"), self._card)
        self._reset_btn.setFont(app_font(Metrics.SMALL_PX))
        self._reset_btn.setStyleSheet(self._action_button_style())
        self._reset_btn.clicked.connect(self.reset_assistant_requested.emit)
        settings_actions.addWidget(self._reset_btn)
        self._floating_btn = QPushButton(tr_key("settings.open_floating"), self._card)
        self._floating_btn.setFont(app_font(Metrics.SMALL_PX))
        self._floating_btn.setStyleSheet(self._action_button_style())
        self._floating_btn.clicked.connect(self.floating_requested.emit)
        settings_actions.addWidget(self._floating_btn)
        right_col.addLayout(settings_actions)

        right_col.addStretch(1)
        cols.addLayout(right_col, stretch=1)
        card_layout.addLayout(cols, stretch=1)

        # Sync from shared store
        self._store.language_changed.connect(self._sync_language)
        self._store.mode_changed.connect(self._sync_mode)
        self._store.center_display_changed.connect(self._sync_center_display)
        self._store.hologram_mode_changed.connect(self._sync_hologram_mode)
        self._sync_language(self._store.language_code)
        self._sync_mode(self._store.mode)

    def open_panel(self) -> None:
        """Show the settings overlay and focus it for Esc handling."""
        if self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
        self._sync_language(self._store.language_code)
        self._sync_mode(self._store.mode)
        self.show()
        self.raise_()
        self.setFocus()

    def close_panel(self) -> None:
        """Hide the settings overlay and stop any active mic test."""
        if self._test_mic_btn.isChecked():
            self._test_mic_btn.setChecked(False)
        self.hide()
        self.closed.emit()

    def set_mic_level(self, level: float) -> None:
        """Update the live Voice test meter (0.0 .. 1.0)."""
        self._mic_level.setValue(int(max(0.0, min(1.0, level)) * 100))

    def set_tts_usage(self, chars: int) -> None:
        """Update monthly ElevenLabs character usage label."""
        self._usage_lbl.setText(
            tr_key("settings.voice.usage", used=chars, limit=MONTHLY_CHAR_LIMIT)
        )

    def set_urdu_fallback(self, unavailable: bool) -> None:
        """Show/hide warning when Urdu voice is unavailable on the current plan."""
        self._ur_fallback_lbl.setVisible(unavailable)

    def set_female_voices(self, voices: list[tuple[str, str]]) -> None:
        """Populate female-only voice pickers while preserving Sarah & Reva defaults."""
        for combo, prefix_key, default_id, saved_id in (
            (self._en_voice_combo, "settings.voice.voice_en", DEFAULT_VOICE_ID_EN, self._store.voice_id_en),
            (self._ur_voice_combo, "settings.voice.voice_ur", DEFAULT_VOICE_ID_UR, self._store.voice_id_ur),
        ):
            combo.blockSignals(True)
            combo.clear()
            prefix = tr_key(prefix_key)
            for name, vid in voices:
                combo.addItem(f"{prefix}: {name}", vid)
            target = saved_id or default_id
            idx = combo.findData(target)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def _populate_mics(self) -> None:
        self._mic_combo.blockSignals(True)
        self._mic_combo.clear()
        self._mic_combo.addItem(
            f"{tr_key('settings.voice.mic')}: {tr_key('settings.voice.mic.default')}",
            None,
        )
        for dev_idx, dev_name in list_input_devices():
            self._mic_combo.addItem(dev_name, dev_idx)
        saved = self._store.mic_device
        found = self._mic_combo.findData(saved)
        if found >= 0:
            self._mic_combo.setCurrentIndex(found)
        self._mic_combo.blockSignals(False)

    def _on_mic_selected(self) -> None:
        self._store.set_mic_device(self._mic_combo.currentData())

    def _on_speech_lang_selected(self) -> None:
        code = self._speech_lang_combo.currentData() or "auto"
        self._store.set_speech_language(str(code))

    def _on_test_toggled(self, checked: bool) -> None:
        self._test_mic_btn.setText(
            tr_key("settings.voice.stop_test") if checked else tr_key("settings.voice.test_mic")
        )
        if not checked:
            self._mic_level.setValue(0)
        self.mic_test_toggled.emit(checked)

    def _on_hands_free_toggled(self, enabled: bool) -> None:
        self._consent_lbl.setVisible(enabled)
        self._hf_mute_btn.setEnabled(enabled)
        self._store.set_hands_free(enabled)

    def _on_radio_toggled(self, code: str, checked: bool) -> None:
        if checked:
            self._store.set_language(code)

    def _sync_language(self, code: str) -> None:
        rb = self._lang_radios.get(code)
        if rb and not rb.isChecked():
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)

    def _sync_mode(self, mode: AssistantMode) -> None:
        self._mode_seg.set_mode(mode)

    def _sync_center_display(self, value: str) -> None:
        index = self._center_display_combo.findData(value)
        if index >= 0 and index != self._center_display_combo.currentIndex():
            self._center_display_combo.blockSignals(True)
            self._center_display_combo.setCurrentIndex(index)
            self._center_display_combo.blockSignals(False)

    def _sync_hologram_mode(self, enabled: bool) -> None:
        index = self._view_mode_combo.findData(enabled)
        if index >= 0 and index != self._view_mode_combo.currentIndex():
            self._view_mode_combo.blockSignals(True)
            self._view_mode_combo.setCurrentIndex(index)
            self._view_mode_combo.blockSignals(False)

    @staticmethod
    def _action_button_style() -> str:
        return (
            f"QPushButton {{ color: {Colors.CYAN}; background: {Colors.SURFACE}; "
            f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.CONTROL_RADIUS}px; "
            f"padding: {Metrics.CONTROL_PADDING_Y}px {Metrics.CONTROL_PADDING_X}px; }}"
            f"QPushButton:hover {{ background: {Colors.SURFACE_ALT}; }}"
            f"QPushButton:focus {{ border: {Metrics.FOCUS_BORDER}px solid {Colors.ICE_BLUE}; }}"
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_panel()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._card.geometry().contains(event.pos()):
            self.close_panel()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), qcolor(Colors.BG_DARK, 175))
        painter.end()
