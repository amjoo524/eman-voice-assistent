"""In-window red chamfered Confirm overlay matching Image 1 (top)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_pixmap


class _ConfirmCard(QWidget):
    """Red chamfered card container for ConfirmOverlay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(Metrics.CONFIRM_WIDTH, Metrics.CONFIRM_HEIGHT)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        painter.fillPath(path, qcolor(Colors.SURFACE, 245))
        painter.setPen(QPen(qcolor(Colors.RED, 80), 5.0))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.RED, 235), 1.8))
        painter.drawPath(path)
        painter.end()


class ConfirmOverlay(QWidget):
    """Modal confirmation overlay inside MainWindow."""

    confirmed = Signal()
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._card = _ConfirmCard(self)
        outer.addWidget(self._card)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(
            Metrics.CONFIRM_PADDING_X, Metrics.CONFIRM_PADDING_TOP,
            Metrics.CONFIRM_PADDING_X, Metrics.CONFIRM_PADDING_BOTTOM,
        )
        layout.setSpacing(Metrics.CONFIRM_LAYOUT_GAP)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Red warning triangle
        warn_lbl = QLabel(self._card)
        warn_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        warn_lbl.setPixmap(svg_pixmap("warning", Colors.RED, size=Metrics.CONFIRM_WARNING_ICON_PX, stroke_width=2.0))
        layout.addWidget(warn_lbl)

        # Title
        title = QLabel(tr_key("confirm.title"), self._card)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(app_font(Metrics.DIALOG_TITLE_PX, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {Colors.TEXT};")
        layout.addWidget(title)

        # Action line with folder icon
        action_row = QHBoxLayout()
        action_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        action_row.setSpacing(10)

        folder_ico = QLabel(self._card)
        folder_ico.setPixmap(svg_pixmap("folder", Colors.AMBER, size=20))
        action_row.addWidget(folder_ico)

        self._action_lbl = QLabel(tr_key("confirm.default_action"), self._card)
        self._action_lbl.setWordWrap(True)
        self._action_lbl.setFont(app_font(Metrics.SETTINGS_TEXT_PX))
        self._action_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        action_row.addWidget(self._action_lbl)
        layout.addLayout(action_row)

        layout.addSpacing(4)

        # Buttons: Yes, do it (red) and No, cancel (outlined, default focus)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(Metrics.CONFIRM_BUTTON_GAP)
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._yes_btn = QPushButton(tr_key("confirm.yes"), self._card)
        self._yes_btn.setFixedSize(Metrics.CONFIRM_BUTTON_WIDTH, Metrics.CONFIRM_BUTTON_HEIGHT)
        self._yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._yes_btn.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        self._yes_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {Colors.RED_WASH};"
            f"  color: {Colors.TEXT};"
            f"  border: 1.5px solid {Colors.RED};"
            f"  border-radius: 8px;"
            f"}}"
            f"QPushButton:hover {{ background-color: {Colors.RED_HIGHLIGHT}; }}"
            f"QPushButton:focus {{ border: 2px solid {Colors.TEXT}; }}"
        )
        self._yes_btn.clicked.connect(self._on_confirm)

        self._no_btn = QPushButton(tr_key("confirm.no"), self._card)
        self._no_btn.setFixedSize(Metrics.CONFIRM_BUTTON_WIDTH, Metrics.CONFIRM_BUTTON_HEIGHT)
        self._no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._no_btn.setFont(app_font(Metrics.SETTINGS_TEXT_PX, QFont.Weight.DemiBold))
        self._no_btn.setDefault(True)
        self._no_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {Colors.BG_DARK};"
            f"  color: {Colors.TEXT};"
            f"  border: 1.5px solid {Colors.BORDER_DIM};"
            f"  border-radius: 8px;"
            f"}}"
            f"QPushButton:hover {{ border: 1.5px solid {Colors.CYAN}; }}"
            f"QPushButton:focus {{ border: 2px solid {Colors.CYAN}; }}"
        )
        self._no_btn.clicked.connect(self._on_cancel)

        btn_row.addWidget(self._yes_btn)
        btn_row.addWidget(self._no_btn)
        layout.addLayout(btn_row)

    def open_confirm(self, action_text: str) -> None:
        """Show the confirm overlay with the specified action and focus No, cancel."""
        self._action_lbl.setText(action_text or tr_key("confirm.default_action"))
        if self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._no_btn.setFocus()

    def _on_confirm(self) -> None:
        self.hide()
        self.confirmed.emit()

    def _on_cancel(self) -> None:
        self.hide()
        self.cancelled.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._on_cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._card.geometry().contains(event.pos()):
            self._on_cancel()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), qcolor(Colors.BG_DARK, 175))
        painter.end()
