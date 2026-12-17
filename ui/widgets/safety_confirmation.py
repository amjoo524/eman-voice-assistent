"""Layer 4: Red Warning — Safety confirmation modal dialog for Eman (zero emojis)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from core.command_router import CommandResult
from ui.icons import get_pixmap


class SafetyConfirmationDialog(QDialog):
    """High-visibility red warning modal with custom vector Warning Shield."""

    confirmed = Signal(CommandResult)
    cancelled = Signal()

    def __init__(
        self,
        result: CommandResult,
        voice_confirm_callback=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._result = result
        self._voice_confirm_callback = voice_confirm_callback

        self.setWindowTitle("Eman — Safety Confirmation")
        self.setModal(True)
        self.setFixedSize(460, 290)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        shell = QFrame()
        shell.setStyleSheet(
            "QFrame { background: #131C38; border: 1px solid #EF4444; border-radius: 20px; }"
        )
        shadow = QGraphicsDropShadowEffect(shell)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(239, 68, 68, 95))
        shell.setGraphicsEffect(shadow)

        root = QVBoxLayout(shell)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QFrame()
        header.setFixedHeight(62)
        header.setStyleSheet(
            "QFrame { background: rgba(239, 68, 68, 0.16); border: none; "
            "border-bottom: 1px solid rgba(239, 68, 68, 0.35); "
            "border-top-left-radius: 20px; border-top-right-radius: 20px; }"
        )
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 0, 20, 0)
        h_layout.setSpacing(12)

        shield = QLabel()
        shield.setFixedSize(26, 26)
        shield.setPixmap(get_pixmap("warning_shield", color="#EF4444", size=26))
        shield.setStyleSheet("background: transparent; border: none;")

        h_title = QLabel("Safety Confirmation")
        h_title.setStyleSheet(
            "color: #EF4444; font-size: 16px; font-weight: 800; background: transparent; border: none;"
        )
        h_layout.addWidget(shield)
        h_layout.addWidget(h_title)
        h_layout.addStretch()
        root.addWidget(header)

        body = QVBoxLayout()
        body.setContentsMargins(24, 20, 24, 20)
        body.setSpacing(12)

        desc = QLabel(self._result.action_text)
        desc.setWordWrap(True)
        desc.setStyleSheet(
            "color: #E8EEF7; font-size: 15px; font-weight: 700; background: transparent;"
        )

        sub = QLabel(
            "Yeh ek sensitive action hai. Confirm karne par yeh action turant execute ho jayega."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94A3B8; font-size: 12px; background: transparent;")

        body.addWidget(desc)
        body.addWidget(sub)
        body.addStretch()

        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        cancel_btn = QPushButton("Nahi, rukein")
        cancel_btn.setFixedHeight(40)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            "QPushButton { background: #0B1021; color: #E8EEF7; border: 1px solid #1B264F; "
            "border-radius: 12px; padding: 0 18px; font-size: 13px; font-weight: 600; }"
            "QPushButton:hover { border-color: #94A3B8; }"
        )
        cancel_btn.clicked.connect(self._on_cancel)

        confirm_btn = QPushButton("Haan, karo")
        confirm_btn.setFixedHeight(40)
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.setStyleSheet(
            "QPushButton { background: #EF4444; color: #FFFFFF; border: none; "
            "border-radius: 12px; padding: 0 22px; font-size: 13px; font-weight: 700; }"
            "QPushButton:hover { background: #DC2626; }"
        )
        confirm_btn.clicked.connect(self._on_confirm)

        btn_row.addStretch()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(confirm_btn)
        body.addLayout(btn_row)

        root.addLayout(body)
        outer.addWidget(shell)

    def _on_confirm(self) -> None:
        self.confirmed.emit(self._result)
        self.accept()

    def _on_cancel(self) -> None:
        self.cancelled.emit()
        self.reject()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.cancelled.emit()
        super().closeEvent(event)
