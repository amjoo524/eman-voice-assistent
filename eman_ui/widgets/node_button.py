"""Chamfered glowing navigation node button (Memory, Skills, Character, Settings)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QPushButton

from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_pixmap


class NodeButton(QPushButton):
    """Left-column chamfered button with custom colored border glow and icon."""

    def __init__(
        self,
        label: str,
        icon_name: str,
        accent_color: str,
        parent: QPushButton | None = None,
    ) -> None:
        super().__init__(label, parent)
        self._label = label
        self._icon_name = icon_name
        self._accent = accent_color
        self._hovered = False

        self.setFixedHeight(58)
        self.setMinimumWidth(218)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFont(app_font(15))

    def set_label(self, label: str) -> None:
        """Update localized button text."""
        self._label = label
        self.setText(label)
        self.update()

    def right_anchor_in(self, target_widget: object) -> QPointF:
        """Return the right-center point of this button mapped to target_widget."""
        pt = self.mapTo(target_widget, self.rect().center())
        return QPointF(pt.x() + self.width() * 0.5 - 2.0, pt.y())

    def enterEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        bg_alpha = 225 if self._hovered else 190
        painter.fillPath(path, qcolor(Colors.SURFACE, bg_alpha))

        # Outer glow + crisp colored border
        glow_alpha = 105 if (self._hovered or self.hasFocus()) else 55
        painter.setPen(QPen(qcolor(self._accent, glow_alpha), 5.0))
        painter.drawPath(path)

        border_alpha = 255 if (self._hovered or self.hasFocus()) else 210
        painter.setPen(QPen(qcolor(self._accent, border_alpha), 1.6))
        painter.drawPath(path)

        # Left icon
        pm = svg_pixmap(self._icon_name, self._accent, size=24, stroke_width=1.9)
        icon_y = (self.height() - pm.height()) // 2
        painter.drawPixmap(20, icon_y, pm)

        # Label text
        painter.setFont(self.font())
        painter.setPen(qcolor(Colors.TEXT, 250))
        text_rect = QRectF(56, 0, self.width() - 68, self.height())
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter,
            self._label,
        )
        painter.end()
