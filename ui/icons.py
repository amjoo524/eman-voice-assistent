"""Clean vector SVG icon library for Eman.

Zero emojis anywhere: every UI icon is rendered from crisp 24x24 material-style
SVG paths via QtSvg.QSvgRenderer and tinted dynamically to the requested color.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_SVG_PATHS: dict[str, str] = {
    "home": (
        '<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z" '
        'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "history": (
        '<circle cx="12" cy="12" r="9" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M12 7v5l3.5 2" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83'
        'l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 '
        '1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3'
        'a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9'
        'a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" '
        'fill="none" stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "system_control": (
        '<rect x="3" y="4" width="18" height="12" rx="2.5" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M8 20h8M12 16v4" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
        '<path d="M7 9h4M13 11h4" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "mic": (
        '<rect x="9" y="3" width="6" height="11" rx="3" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "mic_off": (
        '<rect x="9" y="3" width="6" height="11" rx="3" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M5 11a7 7 0 0 0 14 0M12 18v3M4 4l16 16" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "search": (
        '<circle cx="11" cy="11" r="7" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M20 20l-3.8-3.8" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "globe": (
        '<circle cx="12" cy="12" r="9" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<ellipse cx="12" cy="12" rx="4" ry="9" fill="none" stroke="{color}" stroke-width="1.6"/>'
        '<path d="M3.5 9h17M3.5 15h17" fill="none" stroke="{color}" stroke-width="1.6"/>'
    ),
    "mode": (
        '<path d="M12 3v3M12 18v3M4.93 4.93l2.12 2.12M16.95 16.95l2.12 2.12M3 12h3M18 12h3'
        'M4.93 19.07l2.12-2.12M16.95 7.05l2.12-2.12" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="12" cy="12" r="4" fill="none" stroke="{color}" stroke-width="1.8"/>'
    ),
    "online": (
        '<path d="M5 12.55a11 11 0 0 1 14 0M8.5 16a6 6 0 0 1 7 0" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="12" cy="19.5" r="1.4" fill="{color}"/>'
    ),
    "offline": (
        '<path d="M5 12.55a11 11 0 0 1 14 0M8.5 16a6 6 0 0 1 7 0M3 3l18 18" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="12" cy="19.5" r="1.4" fill="{color}"/>'
    ),
    "files": (
        '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" '
        'fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "apps": (
        '<rect x="3" y="3" width="7" height="7" rx="1.8" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1.8" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1.8" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1.8" fill="none" stroke="{color}" stroke-width="1.8"/>'
    ),
    "warning_shield": (
        '<path d="M12 2.5l8 3.2v5.8c0 5-3.4 9.2-8 10.5-4.6-1.3-8-5.5-8-10.5V5.7l8-3.2z" '
        'fill="none" stroke="{color}" stroke-width="1.9" stroke-linejoin="round"/>'
        '<path d="M12 8.5v5" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
        '<circle cx="12" cy="16.5" r="1.2" fill="{color}"/>'
    ),
    "close": (
        '<path d="M6 6l12 12M18 6L6 18" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "minimize": (
        '<path d="M5 12h14" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "maximize": (
        '<rect x="5" y="5" width="14" height="14" rx="2" fill="none" stroke="{color}" stroke-width="1.8"/>'
    ),
    "restore": (
        '<rect x="4" y="8" width="12" height="12" rx="2" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<path d="M8 8V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2" fill="none" stroke="{color}" stroke-width="1.8"/>'
    ),
    "send": (
        '<path d="M21 3L10 14M21 3l-7 18-4-7-7-4 18-7z" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>'
    ),
    "expand": (
        '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "pin": (
        '<path d="M12 17v5M8 4h8l-1 6 3 3v2H6v-2l3-3-1-6z" fill="none" stroke="{color}" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/>'
    ),
    "play": (
        '<polygon points="7,5 19,12 7,19" fill="{color}"/>'
    ),
    "pause": (
        '<rect x="6" y="5" width="4" height="14" rx="1" fill="{color}"/>'
        '<rect x="14" y="5" width="4" height="14" rx="1" fill="{color}"/>'
    ),
    "chevron_down": (
        '<path d="M6 9l6 6 6-6" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "logo": (
        '<circle cx="12" cy="12" r="8.5" fill="none" stroke="{color}" stroke-width="1.8"/>'
        '<circle cx="12" cy="12" r="4" fill="{color}"/>'
    ),
}


@lru_cache(maxsize=256)
def get_pixmap(name: str, color: str = "#E8EEF7", size: int = 18) -> QPixmap:
    """Render a named vector SVG icon into a crisp QPixmap."""
    body = _SVG_PATHS.get(name, _SVG_PATHS["logo"]).format(color=color)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return pixmap


def get_icon(name: str, color: str = "#E8EEF7", size: int = 18) -> QIcon:
    """Return a QIcon for the named vector icon."""
    return QIcon(get_pixmap(name, color=color, size=size))
