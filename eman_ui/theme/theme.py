"""Central design system tokens, font loading, and chamfer geometry helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainterPath


class Colors:
    """Authoritative color palette — no hardcoded colors elsewhere."""

    BG_DARK = "#010C17"
    SURFACE = "#00111E"
    SURFACE_ALT = "#031B2A"
    CYAN = "#00E1EE"
    TEAL = "#24C8D8"
    GREEN = "#08EF8E"
    RED = "#FF4D5B"
    PURPLE = "#B26BFF"
    ICE_BLUE = "#B6D4F1"
    AMBER = "#FFFA4F"
    TEXT = "#ECF5FF"
    MUTED = "#B6D4F1"
    BORDER_DIM = "#15506A"
    GLOW = "#0163A1"
    READY = "#91AABD"
    CYAN_WASH = "rgba(0, 225, 238, 0.16)"
    CYAN_SELECTION = "rgba(0, 225, 238, 0.25)"
    CYAN_HIGHLIGHT = "rgba(0, 225, 238, 0.20)"
    CYAN_EDGE = "rgba(0, 225, 238, 0.55)"
    RED_WASH = "rgba(255, 77, 91, 0.25)"
    RED_HIGHLIGHT = "rgba(255, 77, 91, 0.45)"
    # Chat Panel v3 calm slate-grey tokens
    CHAT_OUTSIDE = "#070A0D"
    CHAT_BODY = "#0F171E"
    CHAT_HEADER = "#0C1217"
    CHAT_INPUT_BG = "#303238"
    CHAT_INPUT_BORDER = "#3E4149"
    CHAT_SEND_BG = "#4F5055"
    CHAT_PLACEHOLDER = "#96979F"


def qcolor(hex_color: str, alpha: int = 255) -> QColor:
    """Create a QColor from a hex string with an optional 0-255 alpha."""
    c = QColor(hex_color)
    c.setAlpha(max(0, min(255, alpha)))
    return c


class Metrics:
    """Spacing, radii, and typography sizes."""

    WINDOW_WIDTH = 1536
    WINDOW_HEIGHT = 1024
    MIN_WINDOW_WIDTH = 1100
    MIN_WINDOW_HEIGHT = 720
    CHAMFER_LG = 18.0
    CHAMFER_MD = 12.0
    CHAMFER_SM = 8.0
    PANEL_RADIUS = 16.0
    PILL_RADIUS = 24.0
    PANEL_BORDER = 2.0
    PANEL_GLOW_WIDE = 8.0
    PANEL_GLOW_MID = 5.0
    PANEL_GLOW_FINE = 2.0
    OUTER_MARGIN = 15
    PANEL_GAP = 18
    BODY_PX = 16
    SMALL_PX = 13
    TITLE_PX = 24
    SUBTITLE_PX = 14
    MONO_PX = 17
    META_PX = 13
    FIGURE_HUD_PX = 12
    FIGURE_META_PX = 10
    NAV_CARD_HEIGHT = 54
    NAV_CARD_MIN_WIDTH = 205
    NAV_CARD_MAX_WIDTH = 228
    NAV_SUBTITLE_HIDE_WIDTH = 99999
    CHAT_MIN_PX = 11
    CHAT_MAX_PX = 20
    CHAT_DEFAULT_PX = 17
    PORTRAIT_FPS = 30
    THINKING_TICK_MS = 100
    CHAT_HISTORY_LIVE = 500
    CHAT_HISTORY_RESTORE = 200
    TYPEWRITER_MAX_CHARS = 300
    TYPEWRITER_CHARS_PER_SECOND = 90
    TITLEBAR_HEIGHT = 68
    TITLE_LOGO_PX = 38
    TITLE_GAP = 14
    WINDOW_BUTTON_SIZE = 40
    NAV_ICON_PX = 20
    NAV_CHEVRON_PX = 18
    NAV_TITLE_PX = 13
    NAV_BODY_PX = 12
    WORLD_HEADER_PX = 22
    WORLD_THUMBNAIL_WIDTH = 250
    WORLD_THUMBNAIL_HEIGHT = 164
    CHAT_TAB_HEIGHT = 64
    CHAT_INPUT_HEIGHT = 72
    CHAT_PANEL_MIN_WIDTH = 360
    CHAT_SCROLL_BOTTOM_THRESHOLD = 36
    CHAT_CONTEXT_MENU_PADDING = 8
    CHAT_TIME_FORMAT = "%H:%M"
    PORTRAIT_DOTS = 120
    PORTRAIT_EDGE_FADE = 0.06
    SUGGESTION_HEIGHT = 86
    SUGGESTION_PILL_RADIUS = 24
    DIALOG_WIDTH = 360
    TITLE_PADDING_X = 22
    TITLE_DIVIDER_HEIGHT = 34
    WINDOW_ICON_PX = 20
    CONTROL_RADIUS = 10
    FOCUS_BORDER = 2
    NAV_PADDING_X = 14
    NAV_PADDING_Y = 8
    NAV_GAP = 12
    NAV_TEXT_GAP = 2
    WORLD_HEADER_ICON_PX = 24
    WORLD_HEADER_GAP = 12
    WORLD_PADDING = 16
    WORLD_SECTION_GAP = 12
    WORLD_BODY_GAP = 28
    WORLD_ROW_H_GAP = 16
    WORLD_ROW_V_GAP = 6
    WORLD_ROW_PX = 17
    WORLD_QUOTE_PX = 16
    WORLD_QUOTE_ROW = 4
    WORLD_MIN_HEIGHT = 210
    STATUS_PILL_HEIGHT = 38
    STATUS_PILL_MIN_WIDTH = 196
    STATUS_PILL_PADDING_X = 16
    STATUS_PILL_GAP = 10
    STATUS_DOT_SIZE = 10
    STATUS_TEXT_PX = 13
    STATUS_BOTTOM_MARGIN = 12
    PORTRAIT_MIN_WIDTH = 240
    PORTRAIT_MIN_HEIGHT = 220
    NAV_COMPACT_HEIGHT = 48
    NAV_COMPACT_GAP = 10
    NAV_REGULAR_GAP = 14
    NAV_COMPACT_WINDOW_HEIGHT = 900
    WORLD_COMPACT_MIN_HEIGHT = 148
    WORLD_COMPACT_THUMB_WIDTH = 166
    WORLD_COMPACT_THUMB_HEIGHT = 76
    WORLD_COMPACT_ROW_PX = 13
    WORLD_COMPACT_PADDING = 10
    WORLD_COMPACT_GAP = 6
    WORLD_COMPACT_ROW_GAP = 2
    PORTRAIT_COMPACT_MIN_HEIGHT = 240
    SUGGESTION_PADDING_X = 22
    SUGGESTION_GAP = 18
    SUGGESTION_ICON_PX = 28
    SUGGESTION_TITLE_PX = 17
    SUGGESTION_DIVIDER_HEIGHT = 34
    SUGGESTION_PILL_PX = 15
    SUGGESTION_PILL_PADDING_X = 16
    SUGGESTION_PILL_PADDING_Y = 10
    MENU_PADDING = 8
    MENU_ITEM_PADDING_X = 14
    MENU_ITEM_PADDING_Y = 9
    DIALOG_PADDING = 22
    DIALOG_TITLE_PX = 20
    COMING_PANEL_HEIGHT = 320
    SLIDE_DURATION_MS = 180
    FALLBACK_LINE_WIDTH = 1.0
    FALLBACK_LINK_SKIP = 7
    PORTRAIT_ANIMATION_PERIOD = 180
    PORTRAIT_HOLO_TINT_ALPHA = 18
    PORTRAIT_HOLO_ACTIVE_ALPHA = 24
    PORTRAIT_HOLO_SCANLINE_STEP = 4
    PORTRAIT_HOLO_SCANLINE_WIDTH = 1.0
    PORTRAIT_HOLO_SCANLINE_ALPHA = 24
    PORTRAIT_HOLO_BAND_HEIGHT = 46
    PORTRAIT_HOLO_BEAM_ALPHA = 62
    PORTRAIT_HOLO_GLITCH_PERIOD = 90
    PORTRAIT_HOLO_GLITCH_DURATION = 3
    PORTRAIT_HOLO_GLITCH_OFFSET = 3
    PORTRAIT_HOLO_GLITCH_OPACITY = 0.28
    PORTRAIT_LISTENING_ALPHA = 35
    OUTER_BOTTOM_MARGIN = 40
    TITLE_BODY_GAP = 22
    BODY_SUGGESTION_GAP = 11
    LAYOUT_LEFT_STRETCH = 23
    LAYOUT_CENTER_STRETCH = 38
    LAYOUT_CHAT_STRETCH = 34
    LAYOUT_TOP_STRETCH = 26
    LAYOUT_WORLD_STRETCH = 10
    NAV_VERTICAL_GAP = 26
    CENTER_INSET_X = 0
    CENTER_INSET_Y = 0
    CONTROL_PADDING_X = 12
    CONTROL_PADDING_Y = 8
    SETTINGS_CARD_WIDTH = 720
    SETTINGS_CARD_HEIGHT = 700
    SETTINGS_ICON_PX = 18
    SETTINGS_HEADING_PX = 15
    SETTINGS_ACTION_GAP = 8
    SETTINGS_CLOSE_BUTTON_SIZE = 32
    SETTINGS_DIVIDER_SIZE = 1
    SETTINGS_METER_HEIGHT = 10
    SETTINGS_TEST_BUTTON_HEIGHT = 28
    SETTINGS_FINE_PX = 11
    SETTINGS_CONTROL_PX = 13
    SETTINGS_SUBHEADING_PX = 14
    SETTINGS_TEXT_PX = 15
    CONFIRM_WIDTH = 460
    CONFIRM_HEIGHT = 244
    CONFIRM_PADDING_X = 28
    CONFIRM_PADDING_TOP = 22
    CONFIRM_PADDING_BOTTOM = 24
    CONFIRM_LAYOUT_GAP = 14
    CONFIRM_WARNING_ICON_PX = 40
    CONFIRM_BUTTON_WIDTH = 148
    CONFIRM_BUTTON_HEIGHT = 42
    CONFIRM_BUTTON_GAP = 16
    MINI_DOCK_SIZE = 56
    MINI_CONTROL_SIZE = 26
    MINI_HOLO_WIDTH = 124
    MINI_HOLO_HEIGHT = 118
    MINI_ACTION_HEIGHT = 36
    CHAT_PANEL_INSET = 0
    CHAT_TAB_GAP = 0
    CHAT_TAB_FONT_PX = 22
    CHAT_TAB_ICON_PX = 22
    CHAT_TAB_ACTIVE_BORDER = 3
    CHAT_TAB_IDLE_BORDER = 1
    CHAT_CONTENT_PADDING_X = 18
    CHAT_CONTENT_PADDING_Y = 14
    CHAT_CONTENT_GAP = 8
    CHAT_DOCUMENT_MARGIN = 4
    CHAT_BLOCK_GAP_PX = 18
    CHAT_LINE_GAP_PX = 7
    CHAT_LINE_HEIGHT = 1.35
    CHAT_INPUT_PADDING_X = 20
    CHAT_INPUT_GAP = 10
    CHAT_INPUT_FONT_PX = 22
    CHAT_INPUT_RADIUS = 14
    CHAT_RAIL_WIDTH = 44
    CHAT_ACTION_BUTTON_SIZE = 44
    CHAT_ACTION_ICON_PX = 23
    CHAT_ICON_SCALE = 0.72
    CHAT_INPUT_HISTORY_MAX = 50
    CHAT_FONT_STEP = 1
    CHAT_RESTORE_BATCH = 20
    CHAT_RESTORE_DELAY_MS = 0
    SCROLLBAR_WIDTH = 10
    SCROLLBAR_MIN_HANDLE = 30
    SCROLLBAR_RADIUS = 5
    THINKING_SLOW_HINT_SECONDS = 8
    THINKING_ROW_PADDING_X = 10
    THINKING_ROW_GAP = 8
    THINKING_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


class Fonts:
    """Font family tokens; bundled font files override the system fallbacks."""

    MONO = "JetBrains Mono"
    UI = "Inter"
    URDU = "Noto Nastaliq Urdu"
    HINDI = "Noto Sans Devanagari"
    SYSTEM_MONO = "Consolas"
    SYSTEM_UI = "Segoe UI"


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
    font = QFont(Fonts.UI)
    font.setFamilies([Fonts.UI, Fonts.SYSTEM_UI, Fonts.HINDI, Fonts.URDU])
    font.setPixelSize(size_px)
    font.setWeight(weight)
    return font


def hud_font(size_px: int = Metrics.SMALL_PX, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    """Return the techno/HUD monospace-style font for small labels and metrics."""
    font = QFont(Fonts.MONO)
    font.setFamilies([Fonts.MONO, Fonts.SYSTEM_MONO, Fonts.SYSTEM_UI])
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
