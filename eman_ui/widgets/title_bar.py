"""Custom frameless title bar matching Image 2, with StatusChip and LanguagePill."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QFont, QMouseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from core.state_machine import AssistantMode
from core.strings_en import tr_key
from theme.theme import Colors, app_font
from widgets.icons import svg_icon, svg_pixmap
from widgets.language_pill import LanguagePill
from widgets.status_chip import StatusChip


class TitleBar(QWidget):
    """Top bar with logo, status chip, language pill, Hologram|Simple, gear, and window controls."""

    mode_selected = Signal(object)  # AssistantMode
    language_selected = Signal(str)  # language code
    view_mode_changed = Signal(bool)  # True = Hologram, False = Simple
    hands_free_mute_toggled = Signal(bool)
    gear_clicked = Signal()
    floating_clicked = Signal()
    minimize_clicked = Signal()
    maximize_clicked = Signal()
    close_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(64)
        self._drag_pos: QPoint | None = None
        self._is_hologram = True

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 10, 16, 10)
        layout.setSpacing(14)

        # Logo + "Eman"
        logo = QLabel(self)
        logo.setPixmap(svg_pixmap("waveform", Colors.CYAN, size=28, stroke_width=2.3))
        layout.addWidget(logo)

        title = QLabel(tr_key("app.name"), self)
        title.setFont(app_font(22, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {Colors.TEXT};")
        layout.addWidget(title)

        layout.addSpacing(8)

        # Status chip with dropdown
        self.status_chip = StatusChip(AssistantMode.OFFLINE, self)
        self.status_chip.mode_selected.connect(self.mode_selected.emit)
        layout.addWidget(self.status_chip)

        # Hands-free indicator + quick mute button (visible only when hands-free is ON)
        self._hf_wrap = QWidget(self)
        self._hf_wrap.setFixedHeight(34)
        self._hf_wrap.setVisible(False)
        hf_row = QHBoxLayout(self._hf_wrap)
        hf_row.setContentsMargins(10, 0, 8, 0)
        hf_row.setSpacing(6)
        self._hf_lbl = QLabel(tr_key("handsfree.badge"), self._hf_wrap)
        self._hf_lbl.setFont(app_font(12, QFont.Weight.DemiBold))
        hf_row.addWidget(self._hf_lbl)
        self._hf_mute_btn = QPushButton(self._hf_wrap)
        self._hf_mute_btn.setCheckable(True)
        self._hf_mute_btn.setFixedSize(24, 24)
        self._hf_mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hf_mute_btn.setToolTip(tr_key("handsfree.mute_tooltip"))
        self._hf_mute_btn.setIcon(svg_icon("mic", Colors.GREEN, size=14))
        self._hf_mute_btn.setStyleSheet("border: none; background: transparent;")
        self._hf_mute_btn.toggled.connect(self.hands_free_mute_toggled.emit)
        hf_row.addWidget(self._hf_mute_btn)
        self._hf_wrap.setStyleSheet(
            f"background-color: {Colors.SURFACE}; border: 1px solid {Colors.GREEN}; border-radius: 17px;"
        )
        layout.addWidget(self._hf_wrap)

        layout.addStretch(1)

        # Language pill with 7-language dropdown
        self.language_pill = LanguagePill("en", self)
        self.language_pill.language_selected.connect(self.language_selected.emit)
        layout.addWidget(self.language_pill)

        # Hologram | Simple segmented toggle
        seg_wrap = QWidget(self)
        seg_wrap.setFixedHeight(36)
        seg_wrap.setStyleSheet(
            f"background-color: {Colors.SURFACE};"
            f"border: 1px solid rgba(34, 211, 238, 0.45);"
            f"border-radius: 18px;"
        )
        seg_layout = QHBoxLayout(seg_wrap)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)

        self._holo_btn = QPushButton(tr_key("titlebar.view.hologram"), seg_wrap)
        self._simple_btn = QPushButton(tr_key("titlebar.view.simple"), seg_wrap)
        for btn in (self._holo_btn, self._simple_btn):
            btn.setFixedHeight(28)
            btn.setMinimumWidth(82)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(app_font(13, QFont.Weight.DemiBold))

        self._holo_btn.clicked.connect(lambda: self.set_hologram_mode(True))
        self._simple_btn.clicked.connect(lambda: self.set_hologram_mode(False))
        seg_layout.addWidget(self._holo_btn)
        seg_layout.addWidget(self._simple_btn)
        self._refresh_view_toggle()
        layout.addWidget(seg_wrap)

        layout.addSpacing(4)

        # Gear menu (Settings / Floating) + Window controls
        self._gear_btn = self._icon_btn("gear", Colors.ICE_BLUE, tr_key("titlebar.gear.settings"))
        self._gear_menu = QMenu(self)
        self._gear_menu.setStyleSheet(
            f"QMenu {{"
            f"  background-color: {Colors.SURFACE};"
            f"  color: {Colors.TEXT};"
            f"  border: 1px solid {Colors.CYAN};"
            f"  border-radius: 8px;"
            f"  padding: 6px;"
            f"}}"
            f"QMenu::item {{ padding: 8px 18px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background-color: rgba(34, 211, 238, 0.18); color: {Colors.CYAN}; }}"
        )
        act_settings = self._gear_menu.addAction(tr_key("titlebar.gear.settings"))
        act_floating = self._gear_menu.addAction(tr_key("titlebar.gear.floating"))
        act_settings.triggered.connect(self.gear_clicked.emit)
        act_floating.triggered.connect(self.floating_clicked.emit)
        self._gear_btn.clicked.connect(
            lambda: self._gear_menu.exec(self._gear_btn.mapToGlobal(self._gear_btn.rect().bottomLeft()))
        )
        layout.addWidget(self._gear_btn)

        div = QWidget(self)
        div.setFixedSize(1, 22)
        div.setStyleSheet(f"background-color: {Colors.BORDER_DIM};")
        layout.addWidget(div)

        self._min_btn = self._icon_btn("minimize", Colors.ICE_BLUE, tr_key("titlebar.minimize"))
        self._max_btn = self._icon_btn("maximize", Colors.ICE_BLUE, tr_key("titlebar.maximize"))
        self._close_btn = self._icon_btn("close", Colors.ICE_BLUE, tr_key("titlebar.close"))
        self._min_btn.clicked.connect(self.minimize_clicked.emit)
        self._max_btn.clicked.connect(self.maximize_clicked.emit)
        self._close_btn.clicked.connect(self.close_clicked.emit)

        layout.addWidget(self._min_btn)
        layout.addWidget(self._max_btn)
        layout.addWidget(self._close_btn)

    def _icon_btn(self, icon_name: str, color: str, tooltip: str) -> QPushButton:
        btn = QPushButton(self)
        btn.setFixedSize(32, 32)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tooltip)
        btn.setIcon(svg_icon(icon_name, color, size=18))
        btn.setIconSize(QSize(18, 18))
        btn.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: 6px; background: transparent; }}"
            f"QPushButton:hover {{ background-color: rgba(34, 211, 238, 0.14); }}"
        )
        return btn

    def set_hologram_mode(self, enabled: bool) -> None:
        """Switch between Hologram and Simple view mode."""
        if self._is_hologram == enabled:
            return
        self._is_hologram = enabled
        self._refresh_view_toggle()
        self.view_mode_changed.emit(enabled)

    def _refresh_view_toggle(self) -> None:
        active = (
            f"QPushButton {{ background-color: {Colors.CYAN}; color: {Colors.BG_DARK}; "
            f"border: none; border-radius: 14px; padding: 0 12px; }}"
        )
        inactive = (
            f"QPushButton {{ background-color: transparent; color: {Colors.TEXT}; "
            f"border: none; border-radius: 14px; padding: 0 12px; }}"
            f"QPushButton:hover {{ color: {Colors.CYAN}; }}"
        )
        self._holo_btn.setStyleSheet(active if self._is_hologram else inactive)
        self._simple_btn.setStyleSheet(inactive if self._is_hologram else active)

    def set_status_mode(self, mode: AssistantMode) -> None:
        """Sync top status chip with shared mode."""
        self.status_chip.set_mode(mode)

    def set_effective_online(self, is_online: bool) -> None:
        """Update top status chip effective online/offline label."""
        self.status_chip.set_effective_online(is_online)

    def set_hands_free_status(self, enabled: bool, muted: bool) -> None:
        """Show/hide top-bar hands-free badge and quick mute button."""
        self._hf_wrap.setVisible(enabled)
        if not enabled:
            return
        self._hf_mute_btn.blockSignals(True)
        self._hf_mute_btn.setChecked(muted)
        self._hf_mute_btn.blockSignals(False)
        color = Colors.AMBER if muted else Colors.GREEN
        self._hf_lbl.setText(tr_key("handsfree.muted") if muted else tr_key("handsfree.badge"))
        self._hf_lbl.setStyleSheet(f"color: {color}; border: none; background: transparent;")
        self._hf_mute_btn.setIcon(svg_icon("mic", color, size=14))
        self._hf_wrap.setStyleSheet(
            f"background-color: {Colors.SURFACE}; border: 1px solid {color}; border-radius: 17px;"
        )

    def set_language_code(self, code: str) -> None:
        """Sync top language pill with shared language."""
        self.language_pill.set_language(code)

    # ------------------------------------------------------------------
    # Drag & double-click maximize
    # ------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            if win and win.windowHandle() and win.windowHandle().startSystemMove():
                return
            self._drag_pos = event.globalPosition().toPoint() - win.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_clicked.emit()
        super().mouseDoubleClickEvent(event)
