"""Editable local Notes panel for the right-hand tab."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget

from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font


class NotesPanel(QWidget):
    """Simple editable notes area persisted locally."""

    notes_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)

        self._editor = QTextEdit(self)
        self._editor.setFont(app_font(Metrics.SETTINGS_TEXT_PX))
        self._editor.setPlaceholderText(tr_key("notes.placeholder"))
        self._editor.setStyleSheet(
            f"QTextEdit {{"
            f"  background-color: {Colors.BG_DARK};"
            f"  color: {Colors.TEXT};"
            f"  border: 1px solid {Colors.BORDER_DIM};"
            f"  border-radius: 10px;"
            f"  padding: 12px;"
            f"}}"
            f"QTextEdit:focus {{ border: 1px solid {Colors.CYAN}; }}"
        )
        self._editor.textChanged.connect(lambda: self.notes_changed.emit(self._editor.toPlainText()))
        layout.addWidget(self._editor)

    def set_text(self, text: str) -> None:
        """Populate saved notes without re-emitting unnecessary signals."""
        self._editor.blockSignals(True)
        self._editor.setPlainText(text)
        self._editor.blockSignals(False)

    def text(self) -> str:
        """Return current notes content."""
        return self._editor.toPlainText()
