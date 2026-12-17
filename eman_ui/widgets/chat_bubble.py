"""Chat bubble widgets for User and Eman messages with RTL/Nastaliq support."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from eman_ui.theme.theme import COLORS, FONT_FAMILY_LATIN, FONT_FAMILY_URDU
from eman_ui.widgets.icon_loader import load_icon, load_pixmap

_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def _apply_text_direction(label: QLabel, text: str) -> None:
    if _ARABIC_RE.search(text):
        label.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        label.setStyleSheet(
            f"color: {COLORS.TEXT}; font-family: '{FONT_FAMILY_URDU}'; "
            f"font-size: 16px; background: transparent; border: none;"
        )
    else:
        label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        label.setStyleSheet(
            f"color: {COLORS.TEXT}; font-family: '{FONT_FAMILY_LATIN}'; "
            f"font-size: 16px; background: transparent; border: none;"
        )


class UserChatBubble(QWidget):
    """Right-aligned user bubble with mic icon, language/mode tag, and time."""

    def __init__(self, text: str, meta: str = "(Urdu · Online)", time_str: str = "2:14 PM", parent=None) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch()

        card = QFrame()
        card.setMaximumWidth(420)
        card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS.SURFACE}; border: 1px solid {COLORS.BORDER}; border-radius: 16px; }}"
        )
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 12, 16, 10)
        col.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)

        mic_badge = QLabel()
        mic_badge.setFixedSize(26, 26)
        mic_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mic_badge.setPixmap(load_pixmap("mic", color=COLORS.LISTENING_TEAL, size=16))
        mic_badge.setStyleSheet(
            f"background-color: {COLORS.BACKGROUND}; border-radius: 13px;"
        )

        msg = QLabel(text)
        msg.setWordWrap(True)
        _apply_text_direction(msg, text)

        top.addWidget(mic_badge, alignment=Qt.AlignmentFlag.AlignTop)
        top.addWidget(msg, stretch=1)
        col.addLayout(top)

        bottom = QHBoxLayout()
        meta_lbl = QLabel(meta)
        meta_lbl.setStyleSheet(
            f"color: {COLORS.TEXT_MUTED}; font-size: 12px; background: transparent; border: none;"
        )
        time_lbl = QLabel(time_str)
        time_lbl.setStyleSheet(
            f"color: {COLORS.TEXT_MUTED}; font-size: 12px; background: transparent; border: none;"
        )
        bottom.addSpacing(36)
        bottom.addWidget(meta_lbl)
        bottom.addStretch()
        bottom.addWidget(time_lbl)
        col.addLayout(bottom)

        outer.addWidget(card)


class EmanChatBubble(QWidget):
    """Left-aligned Eman bubble with logo, reply text, replay speaker button, and meta."""

    replay_requested = Signal(str)

    def __init__(self, text: str, meta: str = "(Urdu · Online)", time_str: str = "2:14 PM", parent=None) -> None:
        super().__init__(parent)
        self._text = text
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QFrame()
        card.setMaximumWidth(460)
        card.setStyleSheet(
            f"QFrame {{ background-color: {COLORS.SURFACE_ALT}; border: 1px solid {COLORS.BORDER}; border-radius: 16px; }}"
        )
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 12, 14, 10)
        col.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)

        logo = QLabel()
        logo.setFixedSize(26, 26)
        logo.setPixmap(load_pixmap("eman_logo", color=COLORS.LISTENING_TEAL, size=22))
        logo.setStyleSheet("background: transparent; border: none;")

        msg = QLabel(text)
        msg.setWordWrap(True)
        _apply_text_direction(msg, text)

        replay_btn = QPushButton()
        replay_btn.setFixedSize(28, 28)
        replay_btn.setToolTip("Replay voice reply")
        replay_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        replay_btn.setIcon(load_icon("volume", color=COLORS.TEXT_MUTED, size=16))
        replay_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 14px; }}"
            f"QPushButton:hover {{ background-color: {COLORS.SURFACE_HOVER}; }}"
        )
        replay_btn.clicked.connect(lambda: self.replay_requested.emit(self._text))

        top.addWidget(logo, alignment=Qt.AlignmentFlag.AlignTop)
        top.addWidget(msg, stretch=1)
        top.addWidget(replay_btn, alignment=Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)

        meta_lbl = QLabel(f"{meta}  {time_str}")
        meta_lbl.setStyleSheet(
            f"color: {COLORS.TEXT_MUTED}; font-size: 12px; padding-left: 36px; background: transparent; border: none;"
        )
        col.addWidget(meta_lbl)

        outer.addWidget(card)
        outer.addStretch()
