"""Read-only live transcript / conversation display."""

from __future__ import annotations

from PySide6.QtWidgets import QTextEdit, QVBoxLayout, QWidget


class TranscriptArea(QWidget):
    """Scrolling read-only transcript used by the Floating Card and Main Window."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._edit = QTextEdit()
        self._edit.setReadOnly(True)
        self._edit.setObjectName("transcriptEdit")
        self._edit.setPlaceholderText("Transcript appears here...")
        layout.addWidget(self._edit)

        self.setObjectName("transcriptArea")

    def append(self, speaker: str, text: str) -> None:
        self._edit.append(f"<b>{speaker}:</b> {text}")

    def set_text(self, text: str) -> None:
        self._edit.setPlainText(text)

    def text(self) -> str:
        return self._edit.toPlainText()

    def clear(self) -> None:
        self._edit.clear()

    def scroll_to_bottom(self) -> None:
        self._edit.verticalScrollBar().setValue(self._edit.verticalScrollBar().maximum())
