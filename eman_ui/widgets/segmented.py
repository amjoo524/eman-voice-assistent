"""3-segment Mode control (Auto / Online / Offline) with captions matching Image 1."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.state_machine import AssistantMode
from core.strings_en import tr_key
from theme.theme import Colors, app_font


class SegmentedControl(QWidget):
    """Mode selector with Auto / Online / Offline segments and captions."""

    mode_selected = Signal(object)  # AssistantMode

    def __init__(self, initial: AssistantMode = AssistantMode.AUTO, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = initial
        self._buttons: dict[AssistantMode, QPushButton] = {}

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        items = (
            (AssistantMode.AUTO, tr_key("mode.auto"), tr_key("mode.auto.caption")),
            (AssistantMode.ONLINE, tr_key("mode.online"), tr_key("mode.online.caption")),
            (AssistantMode.OFFLINE, tr_key("mode.offline"), tr_key("mode.offline.caption")),
        )
        for mode, title, caption in items:
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(5)

            btn = QPushButton(title, self)
            btn.setFixedHeight(38)
            btn.setMinimumWidth(84)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(app_font(14, QFont.Weight.DemiBold))
            btn.clicked.connect(lambda _c=False, m=mode: self._select(m))
            self._buttons[mode] = btn
            col.addWidget(btn)

            cap = QLabel(caption, self)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setFont(app_font(12))
            cap.setStyleSheet(f"color: {Colors.MUTED};")
            col.addWidget(cap)

            row.addLayout(col, stretch=1)

        self._refresh_styles()

    def set_mode(self, mode: AssistantMode) -> None:
        """Update selected segment without emitting mode_selected."""
        self._mode = mode
        self._refresh_styles()

    def _select(self, mode: AssistantMode) -> None:
        if mode == self._mode:
            return
        self._mode = mode
        self._refresh_styles()
        self.mode_selected.emit(mode)

    def _refresh_styles(self) -> None:
        active_qss = (
            f"QPushButton {{"
            f"  background-color: {Colors.CYAN};"
            f"  color: {Colors.BG_DARK};"
            f"  border: 1px solid {Colors.CYAN};"
            f"  border-radius: 8px;"
            f"  padding: 0 12px;"
            f"}}"
        )
        idle_qss = (
            f"QPushButton {{"
            f"  background-color: {Colors.BG_DARK};"
            f"  color: {Colors.TEXT};"
            f"  border: 1px solid rgba(34, 211, 238, 0.40);"
            f"  border-radius: 8px;"
            f"  padding: 0 12px;"
            f"}}"
            f"QPushButton:hover {{ border: 1px solid {Colors.CYAN}; }}"
        )
        for mode, btn in self._buttons.items():
            btn.setStyleSheet(active_qss if mode == self._mode else idle_qss)
