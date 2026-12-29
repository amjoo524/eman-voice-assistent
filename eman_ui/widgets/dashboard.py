"""Dashboard widgets for the Eman UI v2 composition."""

from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QFont,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.state_machine import AssistantMode, AssistantState
from core.strings_en import LANGUAGES, tr_key
from theme.theme import Colors, Fonts, Metrics, app_font, chamfer_path, hud_font, qcolor
from widgets.icons import svg_icon, svg_pixmap
from widgets.panels import Card, Pill


class TitleBar(Card):
    """Reference title bar with frameless drag and window controls."""

    mode_selected = Signal(object)
    language_selected = Signal(str)
    view_mode_changed = Signal(bool)
    hands_free_mute_toggled = Signal(bool)
    gear_clicked = Signal()
    floating_clicked = Signal()
    minimize_clicked = Signal()
    maximize_clicked = Signal()
    close_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(Metrics.TITLEBAR_HEIGHT)
        self._drag_pos: QPoint | None = None
        self._mode = AssistantMode.OFFLINE
        self._language_code = "en"
        self._hologram_mode = True
        self._hands_free = False
        self._hands_free_muted = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(Metrics.TITLE_PADDING_X, 0, Metrics.TITLE_PADDING_X, 0)
        layout.setSpacing(Metrics.TITLE_GAP)

        logo = QLabel(self)
        logo.setPixmap(svg_pixmap("sparkle", Colors.CYAN, size=Metrics.TITLE_LOGO_PX))
        layout.addWidget(logo)

        title = QLabel(tr_key("app.product_title"), self)
        title.setFont(hud_font(Metrics.TITLE_PX, weight=QFont.Weight.Bold))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        layout.addWidget(title)

        divider = QFrame(self)
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFixedHeight(Metrics.TITLE_DIVIDER_HEIGHT)
        divider.setStyleSheet(f"color: {Colors.CYAN}; background: {Colors.CYAN}; max-width: {Metrics.PANEL_BORDER}px;")
        layout.addWidget(divider)

        subtitle = QLabel(tr_key("app.subtitle"), self)
        subtitle.setFont(app_font(Metrics.SUBTITLE_PX))
        subtitle.setStyleSheet(f"color: {Colors.ICE_BLUE};")
        layout.addWidget(subtitle)
        layout.addStretch(1)

        self._min_btn = self._window_button("minimize", "titlebar.minimize")
        self._max_btn = self._window_button("maximize", "titlebar.maximize")
        self._close_btn = self._window_button("close", "titlebar.close")
        self._min_btn.clicked.connect(self.minimize_clicked.emit)
        self._max_btn.clicked.connect(self.maximize_clicked.emit)
        self._close_btn.clicked.connect(self.close_clicked.emit)
        for button in (self._min_btn, self._max_btn, self._close_btn):
            layout.addWidget(button)

    def _window_button(self, icon_name: str, tooltip_key: str) -> QPushButton:
        button = QPushButton(self)
        button.setFixedSize(Metrics.WINDOW_BUTTON_SIZE, Metrics.WINDOW_BUTTON_SIZE)
        button.setToolTip(tr_key(tooltip_key))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIcon(svg_icon(icon_name, Colors.CYAN, size=Metrics.WINDOW_ICON_PX))
        button.setIconSize(QSize(Metrics.WINDOW_ICON_PX, Metrics.WINDOW_ICON_PX))
        button.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: {Metrics.CONTROL_RADIUS}px; background: transparent; }}"
            f"QPushButton:hover {{ background: {Colors.SURFACE_ALT}; }}"
            f"QPushButton:focus {{ border: {Metrics.FOCUS_BORDER}px solid {Colors.CYAN}; }}"
        )
        return button

    def set_status_mode(self, mode: AssistantMode) -> None:
        self._mode = mode

    def set_effective_online(self, is_online: bool) -> None:
        _ = is_online

    def set_language_code(self, code: str) -> None:
        self._language_code = code

    def set_hologram_mode(self, enabled: bool) -> None:
        if self._hologram_mode != enabled:
            self._hologram_mode = enabled
            self.view_mode_changed.emit(enabled)

    def set_hands_free_status(self, enabled: bool, muted: bool) -> None:
        self._hands_free = enabled
        self._hands_free_muted = muted

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if window and window.windowHandle() and window.windowHandle().startSystemMove():
                return
            self._drag_pos = event.globalPosition().toPoint() - window.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_clicked.emit()
        super().mouseDoubleClickEvent(event)


class NavigationCard(QPushButton):
    """Compact chamfered navigation card with accent color and right-edge port dot."""

    def __init__(
        self,
        label: str,
        subtitle: str,
        icon_name: str,
        parent: QWidget | None = None,
        *,
        accent_color: str = Colors.CYAN,
    ) -> None:
        super().__init__(parent)
        self._accent = accent_color
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(Metrics.NAV_CARD_MIN_WIDTH)
        self.setMaximumWidth(Metrics.NAV_CARD_MAX_WIDTH)
        self.setFixedHeight(Metrics.NAV_CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; text-align: left; }")

        row = QHBoxLayout(self)
        row.setContentsMargins(Metrics.NAV_PADDING_X, Metrics.NAV_PADDING_Y, Metrics.NAV_PADDING_X + 10, Metrics.NAV_PADDING_Y)
        row.setSpacing(Metrics.NAV_GAP)

        icon_box = QLabel(self)
        icon_box.setFixedSize(32, 32)
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setStyleSheet(
            f"background: rgba(255, 255, 255, 0.04); "
            f"border: 1px solid {qcolor(accent_color, 95).name(QColor.NameFormat.HexArgb)}; "
            f"border-radius: 7px;"
        )
        icon_box.setPixmap(svg_pixmap(icon_name, accent_color, size=Metrics.NAV_ICON_PX))
        row.addWidget(icon_box)

        text_col = QVBoxLayout()
        text_col.setSpacing(Metrics.NAV_TEXT_GAP)
        self.title_label = QLabel(label.upper(), self)
        self.title_label.setFont(app_font(Metrics.NAV_TITLE_PX, weight=QFont.Weight.Bold))
        self.title_label.setStyleSheet(f"color: {Colors.TEXT}; letter-spacing: 1.0px; background: transparent;")
        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setFont(app_font(Metrics.NAV_BODY_PX))
        self.subtitle_label.setStyleSheet(f"color: {Colors.ICE_BLUE}; background: transparent;")
        self.subtitle_label.setVisible(False)
        text_col.addWidget(self.title_label)
        text_col.addWidget(self.subtitle_label)
        row.addLayout(text_col, stretch=1)

    @property
    def accent_color(self) -> str:
        return self._accent

    def set_subtitle_visible(self, visible: bool) -> None:
        self.subtitle_label.setVisible(visible)

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -5.5, -1.5)
        path = chamfer_path(rect, Metrics.CHAMFER_SM)

        grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
        left_alpha = 52 if self._hovered else 32
        grad.setColorAt(0.0, qcolor(self._accent, left_alpha))
        grad.setColorAt(0.55, qcolor(Colors.SURFACE_ALT, 235))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE, 240))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawPath(path)

        border_color = Colors.ICE_BLUE if self.hasFocus() else self._accent
        border_alpha = 220 if (self._hovered or self.hasFocus()) else 125
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(qcolor(border_color, border_alpha), 1.5))
        painter.drawPath(path)

        # Right-edge glowing port dot where the circuit wire connects
        port_x = rect.right()
        port_y = rect.center().y()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(qcolor(self._accent, 75))
        painter.drawEllipse(QPoint(int(port_x), int(port_y)), 5, 5)
        painter.setBrush(qcolor(self._accent, 245))
        painter.drawEllipse(QPoint(int(port_x), int(port_y)), 2, 2)
        painter.end()


class StatePill(Pill):
    """Assistant state with both text and a state-colored marker."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, fill_color=Colors.SURFACE)
        self.setFixedHeight(Metrics.STATUS_PILL_HEIGHT)
        self.setMinimumWidth(Metrics.STATUS_PILL_MIN_WIDTH)
        self._state = AssistantState.READY
        self._hands_free = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(Metrics.STATUS_PILL_PADDING_X, 0, Metrics.STATUS_PILL_PADDING_X, 0)
        layout.setSpacing(Metrics.STATUS_PILL_GAP)
        self._dot = QLabel(self)
        self._dot.setFixedSize(Metrics.STATUS_DOT_SIZE, Metrics.STATUS_DOT_SIZE)
        layout.addWidget(self._dot)
        self._label = QLabel(self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self._label.setFont(app_font(Metrics.STATUS_TEXT_PX, weight=QFont.Weight.Bold))
        layout.addWidget(self._label)
        layout.addStretch(1)
        self.set_state(self._state)

    def set_hands_free(self, active: bool) -> None:
        self._hands_free = active
        self.set_state(self._state)

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        key = f"status.{state.value}.pill"
        text = tr_key(key)
        color = {
            AssistantState.READY: Colors.READY,
            AssistantState.LISTENING: Colors.GREEN,
            AssistantState.THINKING: Colors.PURPLE,
            AssistantState.SPEAKING: Colors.CYAN,
            AssistantState.ERROR: Colors.RED,
        }[state]
        self._label.setText(text)
        self._label.setStyleSheet(f"color: {color};")
        self._dot.setStyleSheet(
            f"background: {color}; border-radius: {Metrics.STATUS_DOT_SIZE // 2}px;"
        )
        self.update()


class PortraitWidget(QWidget):
    """Cached portrait/fallback canvas with a low-cost, state-aware dot overlay."""

    def __init__(self, image_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image_path = image_path
        self._source = QImage(str(image_path)) if image_path.exists() else QImage()
        self._scaled_cache = QImage()
        self._fallback_cache = QPixmap()
        self._edge_color = self._sample_edge_color()
        self._state = AssistantState.READY
        self._audio_level = 0.0
        self._phase = 0
        self._reduced = False
        self._dots = [
            (0.08 + ((i * 37) % 83) / 100, 0.08 + ((i * 61) % 83) / 100, 1 + (i % 3))
            for i in range(Metrics.PORTRAIT_DOTS)
        ]
        self._timer = QTimer(self)
        self._timer.setInterval(round(1000 / Metrics.PORTRAIT_FPS))
        self._timer.timeout.connect(self._tick)
        if self._source.isNull():
            import logging

            logging.getLogger("eman.ui").info("portrait: fallback")
        self.setMinimumSize(Metrics.PORTRAIT_MIN_WIDTH, Metrics.PORTRAIT_COMPACT_MIN_HEIGHT)

    @property
    def edge_color(self) -> QColor:
        return QColor(self._edge_color)

    def _sample_edge_color(self) -> QColor:
        if self._source.isNull():
            return qcolor(Colors.BG_DARK)
        points = (
            self._source.pixelColor(0, 0),
            self._source.pixelColor(self._source.width() - 1, 0),
            self._source.pixelColor(0, self._source.height() - 1),
            self._source.pixelColor(self._source.width() - 1, self._source.height() - 1),
        )
        return QColor(
            sum(color.red() for color in points) // len(points),
            sum(color.green() for color in points) // len(points),
            sum(color.blue() for color in points) // len(points),
        )

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, level))

    def set_reduced(self, reduced: bool) -> None:
        self._reduced = reduced
        self._sync_timer()
        self.update()

    def _sync_timer(self) -> None:
        active = self.isVisible() and self.window().isActiveWindow() and not self._reduced
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event: object) -> None:  # noqa: N802
        self.window().installEventFilter(self)
        self._sync_timer()
        super().showEvent(event)

    def hideEvent(self, event: object) -> None:  # noqa: N802
        self.window().removeEventFilter(self)
        self._sync_timer()
        super().hideEvent(event)

    def eventFilter(self, watched: object, event: QEvent) -> bool:  # noqa: N802
        if watched is self.window() and event.type() in (
            QEvent.Type.WindowActivate,
            QEvent.Type.WindowDeactivate,
            QEvent.Type.WindowStateChange,
        ):
            self._sync_timer()
        return super().eventFilter(watched, event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange):
            self._sync_timer()
        super().changeEvent(event)

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        self._rebuild_image_cache()
        self._rebuild_fallback_cache()
        super().resizeEvent(event)

    def _rebuild_image_cache(self) -> None:
        if self._source.isNull() or self.width() <= 0 or self.height() <= 0:
            self._scaled_cache = QImage()
            return
        scaled = self._source.scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
        )
        x = max(0, (scaled.width() - self.width()) // 2)
        y = max(0, (scaled.height() - self.height()) // 2)
        image = scaled.copy(x, y, self.width(), self.height()).convertToFormat(QImage.Format.Format_ARGB32)
        fade_x = max(1, round(image.width() * Metrics.PORTRAIT_EDGE_FADE))
        fade_y = max(1, round(image.height() * Metrics.PORTRAIT_EDGE_FADE))
        last_y = image.height() - fade_y
        last_x = image.width() - fade_x
        for py in range(image.height()):
            if py < fade_y:
                y_edge = py / fade_y
                x_range = range(image.width())
            elif py >= last_y:
                y_edge = (image.height() - 1 - py) / fade_y
                x_range = range(image.width())
            else:
                y_edge = 1.0
                x_range = tuple(range(fade_x)) + tuple(range(last_x, image.width()))
            for px in x_range:
                edge = min(px / fade_x, (image.width() - 1 - px) / fade_x, y_edge, 1.0)
                color = image.pixelColor(px, py)
                color.setAlpha(round(color.alpha() * max(0.0, edge)))
                image.setPixelColor(px, py, color)
        self._scaled_cache = image

    def _rebuild_fallback_cache(self) -> None:
        if self._source.isNull() or self.width() <= 0 or self.height() <= 0:
            pixmap = QPixmap(self.size())
            pixmap.fill(self._edge_color)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(qcolor(Colors.GLOW, 90), Metrics.FALLBACK_LINE_WIDTH))
            points = [QPoint(int(x * self.width()), int(y * self.height())) for x, y, _r in self._dots]
            for index, point in enumerate(points):
                if index % Metrics.FALLBACK_LINK_SKIP == 0:
                    painter.drawLine(point, points[(index + 9) % len(points)])
            painter.setPen(Qt.PenStyle.NoPen)
            for x, y, radius in self._dots:
                painter.setBrush(qcolor(Colors.CYAN, 110))
                painter.drawEllipse(QPoint(int(x * self.width()), int(y * self.height())), radius, radius)
            painter.end()
            self._fallback_cache = pixmap

    def _tick(self) -> None:
        if not self.isVisible() or not self.window().isActiveWindow() or self._reduced:
            self._sync_timer()
            return
        self._phase = (self._phase + 1) % Metrics.PORTRAIT_ANIMATION_PERIOD
        self.update()

    def _paint_hologram(self, painter: QPainter) -> None:
        if self._reduced or self._source.isNull():
            return
        color = {
            AssistantState.READY: Colors.CYAN,
            AssistantState.LISTENING: Colors.GREEN,
            AssistantState.THINKING: Colors.PURPLE,
            AssistantState.SPEAKING: Colors.CYAN,
            AssistantState.ERROR: Colors.RED,
        }[self._state]
        alpha = Metrics.PORTRAIT_HOLO_TINT_ALPHA
        if self._state in (AssistantState.LISTENING, AssistantState.THINKING, AssistantState.SPEAKING):
            alpha += Metrics.PORTRAIT_HOLO_ACTIVE_ALPHA
        if self._state == AssistantState.SPEAKING:
            alpha += round(self._audio_level * Metrics.PORTRAIT_HOLO_ACTIVE_ALPHA)
        if self._state == AssistantState.THINKING:
            pulse = (math.sin(self._phase / Metrics.PORTRAIT_ANIMATION_PERIOD * math.tau) + 1) / 2
            start, end = QColor(Colors.PURPLE), QColor(Colors.CYAN)
            color = QColor(
                round(start.red() + (end.red() - start.red()) * pulse),
                round(start.green() + (end.green() - start.green()) * pulse),
                round(start.blue() + (end.blue() - start.blue()) * pulse),
            )

        painter.fillRect(self.rect(), qcolor(color, alpha))
        painter.setPen(QPen(
            qcolor(Colors.BG_DARK, Metrics.PORTRAIT_HOLO_SCANLINE_ALPHA),
            Metrics.PORTRAIT_HOLO_SCANLINE_WIDTH,
        ))
        for y in range(0, self.height(), Metrics.PORTRAIT_HOLO_SCANLINE_STEP):
            painter.drawLine(0, y, self.width(), y)

        scan_y = round(self._phase / Metrics.PORTRAIT_ANIMATION_PERIOD * self.height())
        half_band = Metrics.PORTRAIT_HOLO_BAND_HEIGHT // 2
        band = QLinearGradient(0, scan_y - half_band, 0, scan_y + half_band)
        band.setColorAt(0.0, qcolor(color, 0))
        band.setColorAt(0.5, qcolor(color, Metrics.PORTRAIT_HOLO_BEAM_ALPHA))
        band.setColorAt(1.0, qcolor(color, 0))
        painter.fillRect(QRectF(0, scan_y - half_band, self.width(), half_band * 2), band)

        if self._phase % Metrics.PORTRAIT_HOLO_GLITCH_PERIOD < Metrics.PORTRAIT_HOLO_GLITCH_DURATION:
            glitch_y = (self._phase * 7) % max(1, self.height() - Metrics.PORTRAIT_HOLO_GLITCH_DURATION)
            strip = QRectF(0, glitch_y, self.width(), Metrics.PORTRAIT_HOLO_GLITCH_DURATION)
            painter.save()
            painter.setClipRect(strip)
            painter.setOpacity(Metrics.PORTRAIT_HOLO_GLITCH_OPACITY)
            painter.drawImage(
                QRectF(Metrics.PORTRAIT_HOLO_GLITCH_OFFSET, glitch_y, self.width(), strip.height()),
                self._scaled_cache,
                strip,
            )
            painter.restore()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), self._edge_color)
        if self._source.isNull():
            if not self._fallback_cache.isNull():
                painter.drawPixmap(0, 0, self._fallback_cache)
        elif not self._scaled_cache.isNull():
            painter.drawImage(self.rect(), self._scaled_cache)
        self._paint_hologram(painter)
        painter.end()


class MyWorldCard(Card):
    """Mode/language/status summary synchronized with SettingsStore."""

    mode_selected = Signal(object)
    language_selected = Signal(str)

    def __init__(self, image_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._image_path = image_path
        self._world_source = QImage(str(image_path)) if image_path.exists() else QImage()
        self._world_cache = QPixmap()
        self._mode = AssistantMode.OFFLINE
        self._language_code = "en"
        self._effective_online = False
        self._state = AssistantState.READY
        self.setMinimumHeight(Metrics.WORLD_MIN_HEIGHT)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(Metrics.WORLD_PADDING, Metrics.WORLD_PADDING, Metrics.WORLD_PADDING, Metrics.WORLD_PADDING)
        outer.setSpacing(Metrics.WORLD_SECTION_GAP)

        header = QHBoxLayout()
        header.setSpacing(Metrics.WORLD_HEADER_GAP)
        star = QLabel(self)
        star.setPixmap(svg_pixmap("star", Colors.AMBER, size=Metrics.WORLD_HEADER_ICON_PX))
        header.addWidget(star)
        title = QLabel(tr_key("world.title"), self)
        title.setFont(app_font(Metrics.WORLD_HEADER_PX, weight=QFont.Weight.Bold))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        header.addWidget(title)
        header.addStretch(1)
        outer.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(Metrics.WORLD_BODY_GAP)
        self._thumbnail = QLabel(self)
        self._thumbnail.setMinimumSize(Metrics.WORLD_THUMBNAIL_WIDTH, Metrics.WORLD_THUMBNAIL_HEIGHT)
        self._thumbnail.setMaximumWidth(Metrics.WORLD_THUMBNAIL_WIDTH)
        self._thumbnail.setStyleSheet(
            f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.CONTROL_RADIUS}px;"
        )
        body.addWidget(self._thumbnail)

        rows = QGridLayout()
        rows.setHorizontalSpacing(Metrics.WORLD_ROW_H_GAP)
        rows.setVerticalSpacing(Metrics.WORLD_ROW_V_GAP)
        self._rows = rows
        self._name_value = self._value_label(Colors.TEXT)
        self._mode_value = self._menu_value(Colors.GREEN)
        self._status_value = self._value_label(Colors.CYAN)
        self._language_value = self._menu_value(Colors.TEXT)
        self._quote = QLabel(tr_key("world.quote"), self)
        self._quote.setFont(app_font(Metrics.WORLD_QUOTE_PX))
        self._quote.setStyleSheet(f"color: {Colors.ICE_BLUE}; font-style: italic;")
        self._row_labels: list[QLabel] = []
        self._row_values = [self._name_value, self._mode_value, self._status_value, self._language_value]
        for row, (key, value) in enumerate((
            ("world.name.label", self._name_value),
            ("world.mode.label", self._mode_value),
            ("world.status.label", self._status_value),
            ("world.language.label", self._language_value),
        )):
            label = QLabel(tr_key(key), self)
            label.setFont(hud_font(Metrics.WORLD_ROW_PX))
            label.setStyleSheet(f"color: {Colors.ICE_BLUE};")
            self._row_labels.append(label)
            rows.addWidget(label, row, 0, Qt.AlignmentFlag.AlignLeft)
            rows.addWidget(value, row, 1, Qt.AlignmentFlag.AlignLeft)
        rows.addWidget(self._quote, Metrics.WORLD_QUOTE_ROW, 0, 1, 2)
        body.addLayout(rows, stretch=1)
        outer.addLayout(body, stretch=1)
        self._mode_value.clicked.connect(self._show_mode_menu)
        self._language_value.clicked.connect(self._show_language_menu)
        self._refresh_values()

    def _value_label(self, color: str) -> QLabel:
        label = QLabel(self)
        label.setFont(hud_font(Metrics.WORLD_ROW_PX))
        label.setStyleSheet(f"color: {color};")
        return label

    def _menu_value(self, color: str) -> QPushButton:
        button = QPushButton(self)
        button.setFont(hud_font(Metrics.WORLD_ROW_PX))
        button.setStyleSheet(
            f"QPushButton {{ color: {color}; background: transparent; border: none; text-align: left; }}"
            f"QPushButton:hover {{ color: {Colors.CYAN}; }}"
            f"QPushButton:focus {{ border: {Metrics.FOCUS_BORDER}px solid {Colors.CYAN}; }}"
        )
        return button

    def set_mode(self, mode: AssistantMode, effective_online: bool | None = None) -> None:
        self._mode = mode
        if effective_online is not None:
            self._effective_online = effective_online
        self._refresh_values()

    def set_effective_online(self, online: bool) -> None:
        self._effective_online = online
        self._refresh_values()

    def set_language(self, code: str) -> None:
        self._language_code = code
        self._refresh_values()

    def set_state(self, state: AssistantState) -> None:
        self._state = state
        self._refresh_values()

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        if not self._world_source.isNull() and self._thumbnail.size().isValid():
            scaled = self._world_source.scaled(
                self._thumbnail.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            crop_x = max(0, (scaled.width() - self._thumbnail.width()) // 2)
            crop_y = max(0, (scaled.height() - self._thumbnail.height()) // 2)
            self._world_cache = QPixmap.fromImage(
                scaled.copy(crop_x, crop_y, self._thumbnail.width(), self._thumbnail.height())
            )
            self._thumbnail.setPixmap(self._world_cache)
        else:
            self._thumbnail.setStyleSheet(
                f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.CONTROL_RADIUS}px; "
                f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {Colors.SURFACE_ALT}, stop:1 {Colors.BG_DARK});"
            )
        super().resizeEvent(event)

    def set_compact(self, compact: bool) -> None:
        if compact:
            self.setMinimumHeight(Metrics.WORLD_COMPACT_MIN_HEIGHT)
            self.layout().setContentsMargins(*([Metrics.WORLD_COMPACT_PADDING] * 4))
            self.layout().setSpacing(Metrics.WORLD_COMPACT_GAP)
            self._rows.setVerticalSpacing(Metrics.WORLD_COMPACT_ROW_GAP)
            self._rows.setHorizontalSpacing(Metrics.WORLD_ROW_V_GAP)
            self._quote.hide()
            for label in self._row_labels + self._row_values:
                label.setFont(hud_font(Metrics.WORLD_COMPACT_ROW_PX))
            self._thumbnail.setMinimumSize(
                Metrics.WORLD_COMPACT_THUMB_WIDTH, Metrics.WORLD_COMPACT_THUMB_HEIGHT
            )
            self._thumbnail.setMaximumWidth(Metrics.WORLD_COMPACT_THUMB_WIDTH)
        else:
            self.setMinimumHeight(Metrics.WORLD_MIN_HEIGHT)
            self.layout().setContentsMargins(*([Metrics.WORLD_PADDING] * 4))
            self.layout().setSpacing(Metrics.WORLD_SECTION_GAP)
            self._rows.setVerticalSpacing(Metrics.WORLD_ROW_V_GAP)
            self._rows.setHorizontalSpacing(Metrics.WORLD_ROW_H_GAP)
            self._quote.show()
            for label in self._row_labels:
                label.setFont(hud_font(Metrics.WORLD_ROW_PX))
            for label in self._row_values:
                label.setFont(hud_font(Metrics.WORLD_ROW_PX))
            self._thumbnail.setMinimumSize(
                Metrics.WORLD_THUMBNAIL_WIDTH, Metrics.WORLD_THUMBNAIL_HEIGHT
            )
            self._thumbnail.setMaximumWidth(Metrics.WORLD_THUMBNAIL_WIDTH)

    def _refresh_values(self) -> None:
        self._name_value.setText(tr_key("world.name.value"))
        online = self._effective_online if self._mode == AssistantMode.AUTO else self._mode == AssistantMode.ONLINE
        self._mode_value.setText(f"{tr_key('mode.online') if online else tr_key('mode.offline')}  ›")
        self._mode_value.setStyleSheet(
            f"QPushButton {{ color: {Colors.GREEN if online else Colors.MUTED}; background: transparent; border: none; text-align: left; }}"
            f"QPushButton:hover {{ color: {Colors.CYAN}; }}"
            f"QPushButton:focus {{ border: {Metrics.FOCUS_BORDER}px solid {Colors.CYAN}; }}"
        )
        self._status_value.setText(tr_key(f"status.{self._state.value}.pill"))
        lang_key = f"world.language.{self._language_code}"
        self._language_value.setText(f"{tr_key(lang_key)}  ›")

    def _menu_style(self) -> str:
        return (
            f"QMenu {{ background: {Colors.SURFACE}; color: {Colors.TEXT}; "
            f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.CONTROL_RADIUS}px; "
            f"padding: {Metrics.MENU_PADDING}px; }}"
            f"QMenu::item {{ padding: {Metrics.MENU_ITEM_PADDING_Y}px {Metrics.MENU_ITEM_PADDING_X}px; }}"
            f"QMenu::item:selected {{ background: {Colors.SURFACE_ALT}; color: {Colors.CYAN}; }}"
        )

    def _build_mode_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_style())
        entries = (
            (AssistantMode.AUTO, tr_key("mode.auto")),
            (AssistantMode.ONLINE, tr_key("mode.dropdown.online")),
            (AssistantMode.OFFLINE, tr_key("mode.dropdown.offline")),
        )
        for mode, text in entries:
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(mode == self._mode)
            action.triggered.connect(lambda _checked=False, value=mode: self.mode_selected.emit(value))
        return menu

    def _show_mode_menu(self) -> None:
        menu = self._build_mode_menu()
        menu.exec(self._mode_value.mapToGlobal(self._mode_value.rect().bottomLeft()))

    def _build_language_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_style())
        for option in LANGUAGES:
            label = tr_key(f"world.language.{option.code}")
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(option.code == self._language_code)
            action.triggered.connect(lambda _checked=False, code=option.code: self.language_selected.emit(code))
        return menu

    def _show_language_menu(self) -> None:
        menu = self._build_language_menu()
        menu.exec(self._language_value.mapToGlobal(self._language_value.rect().bottomLeft()))


class SuggestionsBar(Card):
    """Config-driven quick suggestions and a More menu."""

    suggestion_clicked = Signal(str)

    def __init__(self, config_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(Metrics.SUGGESTION_HEIGHT)
        self._config_path = config_path
        self._suggestions, self._alternate = self._read_config()
        row = QHBoxLayout(self)
        row.setContentsMargins(Metrics.SUGGESTION_PADDING_X, 0, Metrics.SUGGESTION_PADDING_X, 0)
        row.setSpacing(Metrics.SUGGESTION_GAP)
        icon = QLabel(self)
        icon.setPixmap(svg_pixmap("lightbulb", Colors.CYAN, size=Metrics.SUGGESTION_ICON_PX))
        row.addWidget(icon)
        title = QLabel(tr_key("suggestions.divider"), self)
        title.setFont(app_font(Metrics.SUGGESTION_TITLE_PX, weight=QFont.Weight.Bold))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        row.addWidget(title)
        self._pill_container = QWidget(self)
        self._pill_layout = QHBoxLayout(self._pill_container)
        self._pill_layout.setContentsMargins(0, 0, 0, 0)
        self._pill_layout.setSpacing(Metrics.SUGGESTION_GAP)
        row.addWidget(self._pill_container, stretch=1)
        self._set_pills(self._suggestions)
        divider = QFrame(self)
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFixedHeight(Metrics.SUGGESTION_DIVIDER_HEIGHT)
        divider.setStyleSheet(f"background: {Colors.BORDER_DIM}; max-width: {Metrics.PANEL_BORDER}px;")
        row.addWidget(divider)
        self._more = QPushButton(self)
        self._more.setText(tr_key("suggestions.more"))
        self._more.setIcon(svg_icon("chart", Colors.CYAN, size=Metrics.SUGGESTION_ICON_PX))
        self._more.setFont(app_font(Metrics.BODY_PX))
        self._more.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more.setStyleSheet(
            f"QPushButton {{ color: {Colors.TEXT}; background: transparent; border: none; padding: {Metrics.CONTROL_PADDING_Y}px {Metrics.CONTROL_PADDING_X}px; }}"
            f"QPushButton:hover {{ color: {Colors.CYAN}; }}"
        )
        self._more.clicked.connect(self._show_more)
        row.addWidget(self._more)

    def _read_config(self) -> tuple[list[str], list[str]]:
        try:
            raw = json.loads(self._config_path.read_text(encoding="utf-8"))
            current = raw.get("suggestions", [])
            alternate = raw.get("alternate", [])
            if isinstance(current, list) and isinstance(alternate, list):
                return [str(item) for item in current], [str(item) for item in alternate]
        except (OSError, ValueError, TypeError):
            pass
        return [tr_key(f"suggestions.{index}") for index in range(1, 5)], []

    def _set_pills(self, texts: list[str]) -> None:
        for text in texts:
            button = QPushButton(text, self._pill_container)
            button.setFont(app_font(Metrics.SUGGESTION_PILL_PX))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                f"QPushButton {{ color: {Colors.ICE_BLUE}; background: {Colors.SURFACE_ALT}; "
                f"border: {Metrics.PANEL_BORDER / 2}px solid {Colors.GLOW}; border-radius: {Metrics.SUGGESTION_PILL_RADIUS}px; "
                f"padding: {Metrics.SUGGESTION_PILL_PADDING_Y}px {Metrics.SUGGESTION_PILL_PADDING_X}px; }}"
                f"QPushButton:hover {{ color: {Colors.CYAN}; border-color: {Colors.CYAN}; }}"
                f"QPushButton:focus {{ border: {Metrics.FOCUS_BORDER}px solid {Colors.CYAN}; }}"
            )
            button.clicked.connect(lambda _checked=False, value=text: self.suggestion_clicked.emit(value))
            self._pill_layout.addWidget(button)

    def _show_more(self) -> None:
        menu = QMenu(self)
        menu.setTitle(tr_key("suggestions.more_title"))
        menu.setStyleSheet(
            f"QMenu {{ background: {Colors.SURFACE}; color: {Colors.TEXT}; border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; "
            f"border-radius: {Metrics.CONTROL_RADIUS}px; padding: {Metrics.MENU_PADDING}px; }}"
            f"QMenu::item {{ padding: {Metrics.MENU_ITEM_PADDING_Y}px {Metrics.MENU_ITEM_PADDING_X}px; }}"
            f"QMenu::item:selected {{ background: {Colors.SURFACE_ALT}; color: {Colors.CYAN}; }}"
        )
        for text in self._alternate:
            menu.addAction(text, lambda value=text: self.suggestion_clicked.emit(value))
        menu.exec(self._more.mapToGlobal(self._more.rect().topLeft()))


class ComingSoonPanel(QDialog):
    """A small slide-over panel for navigation cards without an existing feature."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Widget | Qt.WindowType.FramelessWindowHint)
        self._name = ""
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"QDialog {{ background: {Colors.SURFACE}; border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; "
            f"border-radius: {Metrics.PANEL_RADIUS}px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(Metrics.DIALOG_PADDING, Metrics.DIALOG_PADDING, Metrics.DIALOG_PADDING, Metrics.DIALOG_PADDING)
        head = QHBoxLayout()
        self._title = QLabel(self)
        self._title.setFont(app_font(Metrics.DIALOG_TITLE_PX, weight=QFont.Weight.Bold))
        self._title.setStyleSheet(f"color: {Colors.CYAN};")
        head.addWidget(self._title, stretch=1)
        close_button = QPushButton(tr_key("nav.close"), self)
        close_button.setFont(app_font(Metrics.SMALL_PX))
        close_button.setStyleSheet(f"color: {Colors.CYAN}; background: transparent; border: none;")
        close_button.clicked.connect(self.close)
        head.addWidget(close_button)
        layout.addLayout(head)
        message = QLabel(tr_key("nav.coming_body"), self)
        message.setFont(app_font(Metrics.BODY_PX))
        message.setStyleSheet(f"color: {Colors.ICE_BLUE};")
        layout.addWidget(message, alignment=Qt.AlignmentFlag.AlignTop)

    def open_for(self, name: str) -> None:
        self._name = name
        self._title.setText(tr_key("nav.coming_title", name=name))
        parent = self.parentWidget()
        if parent is None:
            self.show()
            return
        width = min(Metrics.DIALOG_WIDTH, parent.width() - Metrics.OUTER_MARGIN * 2)
        height = min(parent.height() - Metrics.OUTER_MARGIN * 2, Metrics.COMING_PANEL_HEIGHT)
        target = parent.rect().adjusted(
            parent.width() - width - Metrics.OUTER_MARGIN,
            Metrics.TITLEBAR_HEIGHT + Metrics.OUTER_MARGIN,
            -Metrics.OUTER_MARGIN,
            -Metrics.OUTER_MARGIN,
        )
        final_rect = target if target.height() <= height else target.adjusted(0, 0, 0, height - target.height())
        self.setGeometry(final_rect.translated(width, 0))
        self.show()
        self.raise_()
        from PySide6.QtCore import QPropertyAnimation

        self._slide = QPropertyAnimation(self, b"geometry", self)
        self._slide.setDuration(Metrics.SLIDE_DURATION_MS)
        self._slide.setStartValue(self.geometry())
        self._slide.setEndValue(final_rect)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.start()


