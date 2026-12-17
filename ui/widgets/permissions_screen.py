"""Transparent Permissions Screen for Eman (zero emojis, vector icons)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.settings import Settings
from ui.icons import get_pixmap


class PermissionsScreen(QWidget):
    """Permissions screen with toggles, vector icons, and clear subtitles."""

    permission_changed = Signal(str, bool)

    PERMISSIONS = [
        (
            "microphone",
            "mic",
            "Microphone Access",
            "Zaroori hai taaki Eman aapki awaz sun sake aur voice commands follow kar sake.",
            True,
        ),
        (
            "system_control",
            "system_control",
            "System Control",
            "Eman ko system lock, volume, aur media controls chalane ke liye zaroori hai.",
            False,
        ),
        (
            "files",
            "files",
            "Local Files",
            "Local project files/notes padhne aur 'Project ka status batao' jaise jawab dene ke liye zaroori hai.",
            False,
        ),
        (
            "apps_access",
            "apps",
            "Apps Access",
            "Browser, Word, Excel, jaise apps kholne ke liye zaroori hai.",
            False,
        ),
    ]

    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._toggles: dict[str, QCheckBox] = {}
        self.setObjectName("permissionsScreen")
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        for key, icon_name, name, explanation, default in self.PERMISSIONS:
            layout.addWidget(self._make_permission_card(key, icon_name, name, explanation, default))

    def _make_permission_card(
        self, key: str, icon_name: str, name: str, explanation: str, default: bool
    ) -> QWidget:
        card = QWidget()
        card.setObjectName("permissionCard")
        card.setStyleSheet(
            "QWidget#permissionCard {"
            "background: #0B1021; border: 1px solid #1B264F; border-radius: 12px;"
            "}"
        )

        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(12)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(20, 20)
        icon_lbl.setPixmap(get_pixmap(icon_name, color="#00F5D4", size=18))
        icon_lbl.setStyleSheet("background: transparent;")

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        title_lbl = QLabel(name)
        title_lbl.setStyleSheet("color: #E8EEF7; font-size: 13px; font-weight: 700; background: transparent;")
        sub_lbl = QLabel(explanation)
        sub_lbl.setWordWrap(True)
        sub_lbl.setStyleSheet("color: #94A3B8; font-size: 11px; background: transparent;")

        text_col.addWidget(title_lbl)
        text_col.addWidget(sub_lbl)

        toggle = QCheckBox()
        toggle.setObjectName(f"permToggle_{key}")
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        stored = self._settings.value(f"perm_{key}", default)
        toggle.setChecked(bool(stored))
        toggle.setStyleSheet(
            "QCheckBox { background: transparent; }"
            "QCheckBox::indicator { width: 20px; height: 20px; border: 1px solid #1B264F; "
            "border-radius: 6px; background: #131C38; }"
            "QCheckBox::indicator:checked { background: #00F5D4; border-color: #00F5D4; }"
        )
        toggle.toggled.connect(lambda checked, k=key: self._on_toggled(k, checked))

        self._toggles[key] = toggle

        row.addWidget(icon_lbl)
        row.addLayout(text_col, stretch=1)
        row.addWidget(toggle)
        return card

    def _on_toggled(self, key: str, checked: bool) -> None:
        self._settings.setValue(f"perm_{key}", checked)
        self._settings.sync()
        self.permission_changed.emit(key, checked)

    def is_enabled(self, key: str) -> bool:
        toggle = self._toggles.get(key)
        return toggle.isChecked() if toggle else False
