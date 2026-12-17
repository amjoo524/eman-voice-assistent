"""Language selector for the Eman assistant UI (zero emojis, vector globe icon)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from core.settings import Settings
from ui.icons import get_pixmap


class LanguageSelector(QWidget):
    """Dropdown of supported assistant languages in native scripts."""

    language_changed = Signal(str)

    def __init__(
        self,
        settings: Settings | None = None,
        current_code: str = "en",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self._icon = QLabel()
        self._icon.setFixedSize(16, 16)
        self._icon.setPixmap(get_pixmap("globe", color="#00F5D4", size=16))
        self._icon.setStyleSheet("background: transparent;")

        self._combo = QComboBox()
        self._combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self._combo.setStyleSheet(
            "QComboBox { background: rgba(11, 16, 33, 0.75); border: 1px solid #1B264F; "
            "border-radius: 10px; padding: 4px 10px; color: #E8EEF7; font-size: 12px; font-weight: 600; }"
            "QComboBox:hover { border-color: #00F5D4; }"
        )

        if settings is not None:
            for name, code in settings.LANGUAGES:
                self._combo.addItem(name, code)
        else:
            for name, code in Settings.LANGUAGES:
                self._combo.addItem(name, code)

        if current_code:
            index = self._combo.findData(current_code)
            if index >= 0:
                self._combo.setCurrentIndex(index)
        self._combo.currentIndexChanged.connect(self._on_changed)

        layout.addWidget(self._icon)
        layout.addWidget(self._combo)

    def _on_changed(self, _index: int) -> None:
        code = self._combo.currentData()
        if code:
            self.language_changed.emit(str(code))

    def set_language(self, code: str) -> None:
        index = self._combo.findData(code)
        if index >= 0 and index != self._combo.currentIndex():
            self._combo.blockSignals(True)
            self._combo.setCurrentIndex(index)
            self._combo.blockSignals(False)

    def language(self) -> str:
        return str(self._combo.currentData() or "en")
