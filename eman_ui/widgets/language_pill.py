"""Top-bar language selector pill with 7-language dropdown."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from core.strings_en import LANGUAGES
from theme.theme import Colors, app_font
from widgets.icons import svg_pixmap


class LanguagePill(QPushButton):
    """Clickable language pill showing globe icon, active language, and 7-item menu."""

    language_selected = Signal(str)  # language code

    def __init__(self, initial_code: str = "en", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._code = initial_code
        self.setFixedHeight(36)
        self.setMinimumWidth(140)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(8)

        globe = QLabel(self)
        globe.setPixmap(svg_pixmap("globe", Colors.CYAN, size=16))
        globe.setStyleSheet("border: none; background: transparent;")
        globe.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(globe)

        self._label = QLabel(self)
        self._label.setFont(app_font(14))
        self._label.setStyleSheet(f"color: {Colors.TEXT}; border: none; background: transparent;")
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
        self._actions: dict[str, object] = {}
        for lang in LANGUAGES:
            act = self._menu.addAction(lang.native_label)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, code=lang.code: self.language_selected.emit(code))
            self._actions[lang.code] = act

        self.clicked.connect(self._open_menu)
        self.set_language(initial_code)

    def set_language(self, code: str) -> None:
        """Update displayed language label and menu checkmark."""
        self._code = code
        label = "English"
        for lang in LANGUAGES:
            if lang.code == code:
                label = lang.native_label
                break
        self._label.setText(label)
        for c, act in self._actions.items():
            act.setChecked(c == code)
        self.adjustSize()

    def _open_menu(self) -> None:
        self._menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
