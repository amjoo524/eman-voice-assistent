"""Top-bar connection status chip with Auto / Always online / Always offline dropdown."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from core.state_machine import AssistantMode
from core.strings_en import tr_key
from theme.theme import Colors, app_font
from widgets.icons import svg_pixmap


class StatusChip(QPushButton):
    """Clickable status pill showing effective online/offline state and mode menu."""

    mode_selected = Signal(object)  # AssistantMode

    def __init__(self, initial: AssistantMode = AssistantMode.OFFLINE, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = initial
        self.setFixedHeight(36)
        self.setMinimumWidth(258)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 12, 0)
        row.setSpacing(8)

        self._dot = QLabel(self)
        self._dot.setFixedSize(10, 10)
        self._dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self._dot)

        self._label = QLabel(self)
        self._label.setFont(app_font(13))
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self._label)

        chev = QLabel(self)
        chev.setPixmap(svg_pixmap("chevron_down", Colors.MUTED, size=14))
        chev.setStyleSheet("border: none; background: transparent;")
        chev.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(chev)

        self.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {Colors.SURFACE};"
            f"  border: 1px solid rgba(34, 211, 238, 0.45);"
            f"  border-radius: 18px;"
            f"}}"
            f"QPushButton:hover {{ border: 1px solid {Colors.CYAN}; }}"
        )

        self._menu = QMenu(self)
        self._menu.setStyleSheet(
            f"QMenu {{"
            f"  background-color: {Colors.SURFACE};"
            f"  color: {Colors.TEXT};"
            f"  border: 1px solid {Colors.CYAN};"
            f"  border-radius: 8px;"
            f"  padding: 6px;"
            f"}}"
            f"QMenu::item {{ padding: 8px 16px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background-color: rgba(34, 211, 238, 0.18); color: {Colors.CYAN}; }}"
        )
        self._actions = {
            AssistantMode.AUTO: self._menu.addAction(tr_key("mode.auto")),
            AssistantMode.ONLINE: self._menu.addAction(tr_key("mode.dropdown.online")),
            AssistantMode.OFFLINE: self._menu.addAction(tr_key("mode.dropdown.offline")),
        }
        for mode, act in self._actions.items():
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, m=mode: self.mode_selected.emit(m))

        self.clicked.connect(self._open_menu)
        self.set_mode(initial)

    def set_mode(self, mode: AssistantMode) -> None:
        """Update displayed status text, dot color, and checked menu item."""
        self._mode = mode
        for m, act in self._actions.items():
            act.setChecked(m == mode)
        self.set_effective_online(mode == AssistantMode.ONLINE)

    def set_effective_online(self, is_online: bool) -> None:
        """Update displayed Online/Offline chip text and dot, distinguishing Auto vs Manual."""
        if self._mode == AssistantMode.AUTO:
            dot_color = Colors.CYAN if is_online else Colors.AMBER
            text = tr_key("mode.chip.auto_online") if is_online else tr_key("mode.chip.auto_offline")
        else:
            dot_color = Colors.CYAN if is_online else Colors.GREEN
            text = tr_key("mode.chip.online") if is_online else tr_key("mode.chip.offline")
        self._dot.setStyleSheet(
            f"background-color: {dot_color}; border-radius: 5px; border: none;"
        )
        self._label.setText(text)
        self._label.setStyleSheet(f"color: {Colors.TEXT}; border: none; background: transparent;")
        self.adjustSize()

    def _open_menu(self) -> None:
        self._menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
