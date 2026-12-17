"""Bottom suggestions strip with 4 numbered clickable prompt pills."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_pixmap


class SuggestionsBar(QWidget):
    """Bottom bar displaying 'Suggestions' and four numbered quick-action pills."""

    suggestion_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(62)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(12)

        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(svg_pixmap("lightbulb", Colors.CYAN, size=18))
        layout.addWidget(icon_lbl)

        title = QLabel(tr_key("suggestions.title"), self)
        title.setFont(app_font(15))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        layout.addWidget(title)

        divider = QWidget(self)
        divider.setFixedSize(1, 24)
        divider.setStyleSheet(f"background-color: {Colors.BORDER_DIM};")
        layout.addWidget(divider)

        self._pills: list[tuple[QPushButton, str]] = []
        for idx in range(1, 5):
            key = f"suggestions.{idx}"
            text = tr_key(key)
            pill = self._make_pill(idx, text)
            layout.addWidget(pill, stretch=1)
            self._pills.append((pill, key))

    def _make_pill(self, number: int, text: str) -> QPushButton:
        btn = QPushButton(self)
        btn.setFixedHeight(38)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: rgba(15, 22, 38, 0.85);"
            f"  border: 1px solid rgba(34, 211, 238, 0.42);"
            f"  border-radius: 19px;"
            f"  padding: 0px 14px;"
            f"  text-align: left;"
            f"}}"
            f"QPushButton:hover {{"
            f"  border: 1px solid {Colors.CYAN};"
            f"  background-color: rgba(34, 211, 238, 0.12);"
            f"}}"
        )
        inner = QHBoxLayout(btn)
        inner.setContentsMargins(6, 0, 10, 0)
        inner.setSpacing(10)

        num_badge = QLabel(str(number), btn)
        num_badge.setFixedSize(22, 22)
        num_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num_badge.setFont(app_font(12))
        num_badge.setStyleSheet(
            f"background-color: {Colors.CYAN}; color: {Colors.BG_DARK}; "
            f"border-radius: 11px; font-weight: bold;"
        )
        num_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        inner.addWidget(num_badge)

        lbl = QLabel(text, btn)
        lbl.setFont(app_font(14))
        lbl.setStyleSheet(f"color: {Colors.TEXT}; border: none; background: transparent;")
        lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        inner.addWidget(lbl, stretch=1)

        btn.clicked.connect(lambda _checked=False, t=text: self.suggestion_clicked.emit(t))
        return btn

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_SM)
        painter.fillPath(path, qcolor(Colors.SURFACE, 200))
        painter.setPen(QPen(qcolor(Colors.CYAN, 45), 3.5))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 175), 1.3))
        painter.drawPath(path)
        painter.end()
