"""Local Lucide-style SVG icon loader with dynamic color tinting."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ICONS_DIR = Path(__file__).resolve().parent.parent / "assets" / "icons"


@lru_cache(maxsize=256)
def load_pixmap(name: str, color: str = "#E6EAF2", size: int = 18) -> QPixmap:
    """Load a local SVG file from assets/icons and render it tinted to `color`."""
    svg_path = ICONS_DIR / f"{name}.svg"
    if not svg_path.exists():
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        return pix

    raw = svg_path.read_text(encoding="utf-8").replace("currentColor", color)
    renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pix


def load_icon(name: str, color: str = "#E6EAF2", size: int = 18) -> QIcon:
    """Return a QIcon rendered from a local SVG asset."""
    return QIcon(load_pixmap(name, color=color, size=size))
