"""'My World' info card with dotted globe, live clock/date, and CPU/RAM stats."""

from __future__ import annotations

import math
from datetime import datetime

import psutil
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QWidget

from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font, chamfer_path, hud_font, qcolor
from widgets.icons import svg_pixmap


class InfoCard(QWidget):
    """Bottom-left chamfered card showing time, date, dotted globe, and CPU/RAM."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(218, 152)
        self.setMaximumHeight(168)

        self._cpu_pct = 0
        self._ram_pct = 0
        self._time_str = ""
        self._date_str = ""

        # Precompute 3D-projected dots on a sphere for the dotted globe
        self._globe_dots: list[tuple[float, float, float]] = []
        for lat_deg in range(-75, 80, 15):
            lat = math.radians(lat_deg)
            r_ring = math.cos(lat)
            y = math.sin(lat)
            steps = max(6, int(18 * r_ring))
            for i in range(steps):
                lon = (2.0 * math.pi * i) / steps
                x = r_ring * math.cos(lon)
                z = r_ring * math.sin(lon)
                if z >= -0.15:
                    self._globe_dots.append((x, y, z))

        # Prime psutil cpu_percent and start 2-second refresh timer
        psutil.cpu_percent(interval=None)
        self._refresh_stats()

        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._refresh_stats)
        self._timer.start()

    def _refresh_stats(self) -> None:
        now = datetime.now()
        self._time_str = now.strftime("%H:%M")
        self._date_str = now.strftime("%b %d, %Y")
        self._cpu_pct = int(round(psutil.cpu_percent(interval=None)))
        self._ram_pct = int(round(psutil.virtual_memory().percent))
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        painter.fillPath(path, qcolor(Colors.SURFACE, 195))
        painter.setPen(QPen(qcolor(Colors.CYAN, 50), 4.0))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 195), 1.4))
        painter.drawPath(path)

        # Title: "My World"
        painter.setFont(app_font(15))
        painter.setPen(qcolor(Colors.CYAN, 245))
        painter.drawText(QRectF(14, 10, self.width() - 28, 22), Qt.AlignmentFlag.AlignLeft, tr_key("world.title"))

        # Dotted globe on the left
        gx, gy = 48.0, 74.0
        gr = 27.0
        painter.setPen(QPen(qcolor(Colors.CYAN, 80), 1.0))
        painter.setBrush(qcolor(Colors.BG_DARK, 160))
        painter.drawEllipse(QPointF(gx, gy), gr, gr)

        painter.setPen(Qt.PenStyle.NoPen)
        for dx, dy, dz in self._globe_dots:
            alpha = int(110 + 140 * max(0.0, dz))
            painter.setBrush(qcolor(Colors.CYAN, alpha))
            dot_r = 1.15 if dz > 0.35 else 0.85
            painter.drawEllipse(QPointF(gx + dx * gr * 0.9, gy - dy * gr * 0.9), dot_r, dot_r)

        # Clock & Date on the right
        clock_pm = svg_pixmap("clock", Colors.MUTED, size=14)
        cal_pm = svg_pixmap("calendar", Colors.MUTED, size=14)
        painter.drawPixmap(88, 52, clock_pm)
        painter.drawPixmap(88, 78, cal_pm)

        painter.setFont(hud_font(13))
        painter.setPen(qcolor(Colors.TEXT, 240))
        painter.drawText(QRectF(108, 49, self.width() - 118, 20), Qt.AlignmentFlag.AlignVCenter, self._time_str)
        painter.drawText(QRectF(108, 75, self.width() - 118, 20), Qt.AlignmentFlag.AlignVCenter, self._date_str)

        # Bottom row: CPU & RAM
        cpu_pm = svg_pixmap("cpu", Colors.CYAN, size=14)
        ram_pm = svg_pixmap("ram", Colors.CYAN, size=14)
        bottom_y = self.height() - 32
        painter.drawPixmap(14, bottom_y + 2, cpu_pm)
        painter.drawPixmap(104, bottom_y + 2, ram_pm)

        painter.setFont(hud_font(12))
        painter.setPen(qcolor(Colors.ICE_BLUE, 235))
        painter.drawText(
            QRectF(32, bottom_y, 70, 20),
            Qt.AlignmentFlag.AlignVCenter,
            tr_key("world.cpu", value=self._cpu_pct),
        )
        painter.drawText(
            QRectF(122, bottom_y, self.width() - 130, 20),
            Qt.AlignmentFlag.AlignVCenter,
            tr_key("world.ram", value=self._ram_pct),
        )
        painter.end()
