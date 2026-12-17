"""Confirm popup modal reproducing the bottom-center showcase dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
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

from eman_ui.theme.theme import COLORS
from eman_ui.widgets.icon_loader import load_icon, load_pixmap


class ConfirmDialog(QDialog):
    """Modal confirm popup with dimmed backdrop, red warning icon, and no 'don't ask again'."""

    def __init__(self, action_text: str = 'Folder "Project" delete karna', parent=None) -> None:
        super().__init__(parent)
        self.setModal(True)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(400, 290)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setObjectName("WindowShell")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 160))
        card.setGraphicsEffect(shadow)

        col = QVBoxLayout(card)
        col.setContentsMargins(24, 16, 24, 24)
        col.setSpacing(14)

        # Top-right close button
        top_row = QHBoxLayout()
        top_row.addStretch()
        close_btn = QPushButton()
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setIcon(load_icon("close", color=COLORS.TEXT_MUTED, size=16))
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 8px; }}"
            f"QPushButton:hover {{ background-color: {COLORS.SURFACE_HOVER}; }}"
        )
        close_btn.clicked.connect(self.reject)
        top_row.addWidget(close_btn)
        col.addLayout(top_row)

        # Red warning icon
        warn_lbl = QLabel()
        warn_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        warn_lbl.setPixmap(load_pixmap("alert_triangle", color=COLORS.DANGER_RED, size=42))
        warn_lbl.setStyleSheet("background: transparent;")
        col.addWidget(warn_lbl)

        # Title
        title = QLabel("Kya aap waqai yeh\nkarna chahte hain?")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"color: {COLORS.TEXT}; font-size: 19px; font-weight: 700; background: transparent;"
        )
        col.addWidget(title)

        # Action line with folder icon
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        act_row.addStretch()
        folder_ic = QLabel()
        folder_ic.setPixmap(load_pixmap("folder", color=COLORS.TEXT, size=18))
        folder_ic.setStyleSheet("background: transparent;")
        act_lbl = QLabel(action_text)
        act_lbl.setStyleSheet(
            f"color: {COLORS.TEXT_MUTED}; font-size: 15px; background: transparent;"
        )
        act_row.addWidget(folder_ic)
        act_row.addWidget(act_lbl)
        act_row.addStretch()
        col.addLayout(act_row)

        col.addStretch()

        # Two buttons: "Haan, karo" (red) and "Nahi, rukein" (neutral, default focus)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(12)

        self._btn_yes = QPushButton("Haan, karo")
        self._btn_yes.setObjectName("DangerButton")
        self._btn_yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_yes.clicked.connect(self.accept)

        self._btn_no = QPushButton("Nahi, rukein")
        self._btn_no.setObjectName("NeutralButton")
        self._btn_no.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_no.setDefault(True)
        self._btn_no.clicked.connect(self.reject)

        btn_row.addStretch()
        btn_row.addWidget(self._btn_yes)
        btn_row.addWidget(self._btn_no)
        btn_row.addStretch()
        col.addLayout(btn_row)

        outer.addWidget(card)
        self._btn_no.setFocus()
