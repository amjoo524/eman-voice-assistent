"""Reusable token-based panels with one cached glow pixmap per widget."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from theme.theme import Colors, Metrics, chamfer_path, qcolor


class Panel(QWidget):
    """Paint a surface and a resize-cached cyan edge glow without graphics effects."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        chamfered: bool = False,
        rounded: bool = True,
        fill_color: str = Colors.SURFACE,
    ) -> None:
        super().__init__(parent)
        self._chamfered = chamfered
        self._rounded = rounded
        self._fill_color = fill_color
        self._glow_cache = QPixmap()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        self._rebuild_glow()
        super().resizeEvent(event)

    def _shape(self, rect: QRectF):
        if self._chamfered:
            return chamfer_path(rect, Metrics.CHAMFER_LG)
        path = chamfer_path(rect, 0.0)
        if self._rounded:
            from PySide6.QtGui import QPainterPath

            path = QPainterPath()
            path.addRoundedRect(rect, Metrics.PANEL_RADIUS, Metrics.PANEL_RADIUS)
        return path

    def _rebuild_glow(self) -> None:
        if self.width() <= 0 or self.height() <= 0:
            self._glow_cache = QPixmap()
            return
        pixmap = QPixmap(self.size())
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(
            Metrics.PANEL_GLOW_WIDE / 2,
            Metrics.PANEL_GLOW_WIDE / 2,
            -Metrics.PANEL_GLOW_WIDE / 2,
            -Metrics.PANEL_GLOW_WIDE / 2,
        )
        path = self._shape(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(qcolor(Colors.GLOW, 34), Metrics.PANEL_GLOW_WIDE))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 62), Metrics.PANEL_GLOW_MID))
        painter.drawPath(path)
        painter.end()
        self._glow_cache = pixmap

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._glow_cache.isNull():
            painter.drawPixmap(0, 0, self._glow_cache)
        rect = QRectF(self.rect()).adjusted(
            Metrics.PANEL_BORDER / 2,
            Metrics.PANEL_BORDER / 2,
            -Metrics.PANEL_BORDER / 2,
            -Metrics.PANEL_BORDER / 2,
        )
        path = self._shape(rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(self._fill_color, 242))
        painter.drawPath(path)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(qcolor(Colors.CYAN, 238), Metrics.PANEL_BORDER))
        painter.drawPath(path)
        painter.end()


class Card(Panel):
    """Rounded card surface using the shared panel paint and cached glow."""


class Pill(Panel):
    """Rounded pill with the common cyan outline and cached glow."""

    def _shape(self, rect: QRectF):
        from PySide6.QtGui import QPainterPath

        path = QPainterPath()
        path.addRoundedRect(rect, Metrics.PILL_RADIUS, Metrics.PILL_RADIUS)
        return path
