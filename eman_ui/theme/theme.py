"""Central design system tokens, font loading, and chamfer geometry helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainterPath


class Colors:
    """Authoritative color palette — no hardcoded colors elsewhere."""

    BG_DARK = "#070B14"
    SURFACE = "#0F1626"
    SURFACE_ALT = "#131C31"
    CYAN = "#22D3EE"
    TEAL = "#2DD4BF"
    GREEN = "#22C55E"
    RED = "#EF4444"
    PURPLE = "#8B5CF6"
    ICE_BLUE = "#CBD5E1"
    AMBER = "#FBBF24"
    TEXT = "#E6EAF2"
    MUTED = "#94A3B8"
    BORDER_DIM = "#1E293B"


def qcolor(hex_color: str, alpha: int = 255) -> QColor:
    """Create a QColor from a hex string with an optional 0-255 alpha."""
    c = QColor(hex_color)
    c.setAlpha(max(0, min(255, alpha)))
    return c


class Metrics:
    """Spacing, radii, and typography sizes."""

    WINDOW_WIDTH = 1280
    WINDOW_HEIGHT = 800
    CHAMFER_LG = 16.0
    CHAMFER_MD = 12.0
    CHAMFER_SM = 8.0
    BODY_PX = 15
    SMALL_PX = 13
    TITLE_PX = 20


def chamfer_path(rect: QRectF, cut: float = Metrics.CHAMFER_MD) -> QPainterPath:
    """Return a closed QPainterPath with 45-degree cut corners."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    c = min(cut, w * 0.45, h * 0.45)
    path = QPainterPath()
    path.moveTo(x + c, y)
    path.lineTo(x + w - c, y)
    path.lineTo(x + w, y + c)
    path.lineTo(x + w, y + h - c)
    path.lineTo(x + w - c, y + h)
    path.lineTo(x + c, y + h)
    path.lineTo(x, y + h - c)
    path.lineTo(x, y + c)
    path.closeSubpath()
    return path


def load_fonts(fonts_dir: Path) -> dict[str, str]:
    """Load bundled local fonts from assets/fonts if present."""
    loaded: dict[str, str] = {}
    if not fonts_dir.exists():
        return loaded

    for font_file in sorted(fonts_dir.glob("*.ttf")) + sorted(fonts_dir.glob("*.otf")):
        font_id = QFontDatabase.addApplicationFont(str(font_file))
        if font_id >= 0:
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                loaded[font_file.stem.lower()] = families[0]
    return loaded


def app_font(size_px: int = Metrics.BODY_PX, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """Return the primary UI font with clean fallbacks."""
    font = QFont("Inter")
    font.setFamilies(["Inter", "Segoe UI", "Noto Sans Devanagari", "Noto Nastaliq Urdu"])
    font.setPixelSize(size_px)
    font.setWeight(weight)
    return font


def hud_font(size_px: int = Metrics.SMALL_PX, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    """Return the techno/HUD monospace-style font for small labels and metrics."""
    font = QFont("Orbitron")
    font.setFamilies(["Orbitron", "Rajdhani", "Consolas", "Segoe UI"])
    font.setPixelSize(size_px)
    font.setWeight(weight)
    return font


def load_stylesheet(qss_path: Path) -> str:
    """Load stylesheet.qss and inject theme tokens."""
    if not qss_path.exists():
        return ""
    raw = qss_path.read_text(encoding="utf-8")
    replacements = {
        "@BG_DARK@": Colors.BG_DARK,
        "@SURFACE@": Colors.SURFACE,
        "@SURFACE_ALT@": Colors.SURFACE_ALT,
        "@CYAN@": Colors.CYAN,
        "@TEAL@": Colors.TEAL,
        "@GREEN@": Colors.GREEN,
        "@RED@": Colors.RED,
        "@PURPLE@": Colors.PURPLE,
        "@TEXT@": Colors.TEXT,
        "@MUTED@": Colors.MUTED,
        "@BORDER_DIM@": Colors.BORDER_DIM,
    }
    for token, value in replacements.items():
        raw = raw.replace(token, value)
    return raw
