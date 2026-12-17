"""Connectivity Mode Chip for Eman (zero-emoji vector pill).

Displays current connectivity status with a glowing vector indicator:
  - Online  -> "Internet se jura" (cyan)
  - Offline -> "Sirf is computer par" (soft red)
  - Auto    -> "Auto (network ke mutabiq)" (amber/cyan)
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton

from core.settings import Settings
from ui.icons import get_pixmap


class ConnectivityModeChip(QPushButton):
    """Clickable connectivity status pill with a quick-switcher menu."""

    connectivity_changed = Signal(str)

    MODE_META = {
        "Online": ("online", "#00F5D4", "Internet se jura"),
        "Offline": ("offline", "#EF4444", "Sirf is computer par"),
        "Auto": ("mode", "#F59E0B", "Auto (network ke mutabiq)"),
    }

    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._current_mode = settings.connectivity()
        self._is_online = True

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(28)
        self.setObjectName("connectivityChip")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(6)

        self._icon_lbl = QLabel()
        self._icon_lbl.setFixedSize(14, 14)
        self._icon_lbl.setStyleSheet("background: transparent; border: none;")

        self._text_lbl = QLabel()
        self._text_lbl.setStyleSheet("background: transparent; border: none; font-size: 11px; font-weight: 600;")

        layout.addWidget(self._icon_lbl)
        layout.addWidget(self._text_lbl)

        self._build_menu()
        self._refresh()
        self.clicked.connect(self._show_menu)

    def set_network_state(self, is_online: bool) -> None:
        self._is_online = is_online
        self._refresh()

    def mode(self) -> str:
        return self._current_mode

    def _effective_mode(self) -> str:
        if self._current_mode == "Auto":
            return "Online" if self._is_online else "Offline"
        return self._current_mode

    def _refresh(self) -> None:
        eff = self._effective_mode()
        icon_name, color, label = self.MODE_META.get(eff, self.MODE_META["Online"])
        if self._current_mode == "Auto":
            label = "Internet se jura" if self._is_online else "Sirf is computer par"

        self._icon_lbl.setPixmap(get_pixmap(icon_name, color=color, size=14))
        self._text_lbl.setText(label)
        self._text_lbl.setStyleSheet(
            f"color: {color}; background: transparent; border: none; font-size: 11px; font-weight: 600;"
        )
        self.setStyleSheet(
            f"QPushButton#connectivityChip {{"
            f"background: rgba(11, 16, 33, 0.72); border: 1px solid {color}55; border-radius: 14px;"
            f"}}"
            f"QPushButton#connectivityChip:hover {{ border-color: {color}; background: rgba(19, 28, 56, 0.95); }}"
        )
        self.setMinimumWidth(self._text_lbl.sizeHint().width() + 40)

    def _build_menu(self) -> None:
        self._menu = QMenu(self)
        for mode_key, text in (
            ("Auto", "Auto (network ke mutabiq)"),
            ("Online", "Hamesha Online"),
            ("Offline", "Hamesha Sirf Computer Par (Offline)"),
        ):
            act = self._menu.addAction(text)
            act.triggered.connect(lambda _=False, m=mode_key: self._select(m))

    def _show_menu(self) -> None:
        self._menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _select(self, mode: str) -> None:
        self._current_mode = mode
        self._settings.set_connectivity(mode)
        self._settings.sync()
        self._refresh()
        self.connectivity_changed.emit(mode)
