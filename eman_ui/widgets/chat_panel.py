"""Right-hand Chat & Notes tabbed panel with 3D glass HUD aesthetic."""

from __future__ import annotations

import math
from collections import OrderedDict
from datetime import datetime

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Property,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_icon
from widgets.notes_panel import NotesPanel

# Bounded LRU cache for rendered 3D bubble backgrounds to keep 200+ messages at 60 FPS
_BUBBLE_CACHE: OrderedDict[tuple[int, int, bool, bool, bool], QPixmap] = OrderedDict()
_BUBBLE_CACHE_MAX = 120


def _get_cached_bubble_pixmap(
    w: int, h: int, is_user: bool, is_error: bool, reduced: bool
) -> QPixmap:
    key = (w, h, is_user, is_error, reduced)
    cached = _BUBBLE_CACHE.get(key)
    if cached is not None:
        _BUBBLE_CACHE.move_to_end(key)
        return cached

    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    radius = 18.0
    card_rect = QRectF(2.0, 2.0, max(10.0, w - 4.0), max(10.0, h - 7.0))

    if not reduced:
        # Soft drop shadow underneath
        for step, alpha in ((3.5, 45), (2.0, 85)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(Colors.BG_DARK, alpha))
            p.drawRoundedRect(card_rect.translated(0.0, step), radius, radius)

    # Gradient fill: teal/cyan for user, dark glass for Eman, red tint for error
    grad = QLinearGradient(card_rect.topLeft(), card_rect.bottomRight())
    if is_error:
        grad.setColorAt(0.0, qcolor(Colors.RED, 52))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE, 232))
        border_col = Colors.RED
    elif is_user:
        grad.setColorAt(0.0, qcolor(Colors.TEAL, 58))
        grad.setColorAt(0.55, qcolor(Colors.CYAN, 38))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE_ALT, 236))
        border_col = Colors.CYAN
    else:
        grad.setColorAt(0.0, qcolor(Colors.SURFACE_ALT, 238))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE, 224))
        border_col = Colors.CYAN

    p.setBrush(grad)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(card_rect, radius, radius)

    # Outer faint glow + crisp border
    if not reduced:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcolor(border_col, 42 if is_user else 28), 3.2))
        p.drawRoundedRect(card_rect, radius, radius)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(qcolor(border_col, 165 if is_user else 95), 1.2))
    p.drawRoundedRect(card_rect, radius, radius)

    # Top-edge specular highlight
    p.setPen(QPen(qcolor(Colors.TEXT, 48 if is_user else 30), 1.0))
    p.drawLine(
        QPointF(card_rect.left() + radius, card_rect.top() + 1.0),
        QPointF(card_rect.right() - radius, card_rect.top() + 1.0),
    )
    p.end()

    _BUBBLE_CACHE[key] = pm
    if len(_BUBBLE_CACHE) > _BUBBLE_CACHE_MAX:
        _BUBBLE_CACHE.popitem(last=False)
    return pm


class _HoverIconButton(QPushButton):
    """Small circular icon button that glows and lifts slightly on hover."""

    def __init__(self, icon_name: str, accent: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._accent = accent
        self._hovered = False
        self.setFixedSize(26, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setIcon(svg_icon(icon_name, Colors.MUTED, size=14))
        self.setIconSize(QSize(14, 14))
        self.setStyleSheet("border: none; background: transparent;")

    def enterEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = True
        self.setIcon(svg_icon(self._icon_name, self._accent, size=14))
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = False
        self.setIcon(svg_icon(self._icon_name, Colors.MUTED, size=14))
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        y_off = -1.5 if self._hovered else 0.0
        rect = QRectF(2.0, 2.0 + y_off, self.width() - 4.0, self.height() - 4.0)
        if self._hovered:
            painter.setBrush(qcolor(self._accent, 38))
            painter.setPen(QPen(qcolor(self._accent, 180), 1.1))
        else:
            painter.setBrush(qcolor(Colors.BG_DARK, 120))
            painter.setPen(QPen(qcolor(Colors.BORDER_DIM, 160), 1.0))
        painter.drawEllipse(rect)
        painter.end()


        super().paintEvent(event)


class _MessageBubble(QWidget):
    """3D raised rounded message bubble with avatar, name chip, timestamp, tags, and hover actions."""

    replay_clicked = Signal(str)
    edit_clicked = Signal(str)
    retry_clicked = Signal()

    def __init__(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        raw_text: str | None = None,
        is_error: bool = False,
        reduced_effects: bool = False,
        animate: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._is_user = sender == "user"
        self._is_error = is_error
        self._reduced = reduced_effects
        self._raw_text = raw_text if raw_text is not None else text
        self._accent = Colors.RED if is_error else (Colors.CYAN if self._is_user else Colors.PURPLE)
        self._slide_offset = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        if self._is_user:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(tr_key("chat.tap_to_edit"))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 14)
        outer.setSpacing(10)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Raised circular avatar badge
        badge = QPushButton(self)
        badge.setFixedSize(34, 34)
        badge.setIcon(svg_icon("mic" if self._is_user else "speaker", Colors.TEXT, size=17))
        badge.setIconSize(QSize(17, 17))
        badge.setStyleSheet(
            f"QPushButton {{"
            f"  background: qradialgradient(cx:0.35, cy:0.35, radius:0.8, "
            f"    stop:0 {Colors.TEXT}, stop:0.3 {self._accent}, stop:1 {Colors.SURFACE});"
            f"  border: 1.5px solid {Colors.TEXT};"
            f"  border-radius: 17px;"
            f"}}"
        )
        if not self._is_user:
            badge.setCursor(Qt.CursorShape.PointingHandCursor)
            badge.setToolTip(tr_key("chat.replay.tooltip"))
            badge.clicked.connect(lambda: self.replay_clicked.emit(self._raw_text))
        outer.addWidget(badge, alignment=Qt.AlignmentFlag.AlignTop)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(5)

        # Header row: Name chip + timestamp + hover Copy/Replay actions
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)

        sender_name = tr_key("chat.sender.you") if self._is_user else tr_key("chat.sender.eman")
        name_chip = QLabel(sender_name, self)
        name_chip.setFont(app_font(12))
        name_chip.setStyleSheet(
            f"color: {self._accent}; background-color: rgba(15, 22, 38, 170); "
            f"border: 1px solid rgba(34, 211, 238, 0.35); border-radius: 8px; padding: 1px 7px;"
        )
        hdr.addWidget(name_chip)

        ts_lbl = QLabel(datetime.now().strftime("%H:%M"), self)
        ts_lbl.setFont(app_font(11))
        ts_lbl.setStyleSheet(f"color: {Colors.MUTED}; background: transparent;")
        hdr.addWidget(ts_lbl)

        hdr.addStretch(1)

        copy_btn = _HoverIconButton("copy", Colors.CYAN, tr_key("chat.copy.tooltip"), self)
        copy_btn.clicked.connect(lambda: self._copy_text(copy_btn))
        hdr.addWidget(copy_btn)

        if not self._is_user:
            rep_btn = _HoverIconButton("speaker", Colors.PURPLE, tr_key("chat.replay.tooltip"), self)
            rep_btn.clicked.connect(lambda: self.replay_clicked.emit(self._raw_text))
            hdr.addWidget(rep_btn)

        col.addLayout(hdr)

        # Message body (full word wrap, RTL auto-detection, >= 4.5:1 contrast)
        body = QLabel(text, self)
        body.setWordWrap(True)
        body.setFont(app_font(15))
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        has_rtl = any("\u0600" <= ch <= "\u06FF" for ch in text)
        body.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if has_rtl else Qt.LayoutDirection.LeftToRight
        )
        body.setAlignment(
            (Qt.AlignmentFlag.AlignRight if has_rtl else Qt.AlignmentFlag.AlignLeft)
            | Qt.AlignmentFlag.AlignTop
        )
        body.setStyleSheet(f"color: {Colors.TEXT}; background: transparent;")
        col.addWidget(body)

        # Footer tags: Language · Online/Offline
        mode_tag = tr_key("chat.tag.online") if is_online else tr_key("chat.tag.offline")
        tags_lbl = QLabel(f"{language} · {mode_tag}", self)
        tags_lbl.setFont(app_font(11))
        tags_lbl.setStyleSheet(f"color: {Colors.MUTED}; background: transparent;")
        col.addWidget(tags_lbl)

        if self._is_error:
            retry_btn = QPushButton(tr_key("brain.retry"), self)
            retry_btn.setFixedHeight(26)
            retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            retry_btn.setFont(app_font(12))
            retry_btn.setStyleSheet(
                f"QPushButton {{ background-color: rgba(239, 68, 68, 0.22); color: {Colors.TEXT}; "
                f"border: 1px solid {Colors.RED}; border-radius: 6px; padding: 0 10px; }}"
                f"QPushButton:hover {{ background-color: rgba(239, 68, 68, 0.38); }}"
            )
            retry_btn.clicked.connect(self.retry_clicked.emit)
            col.addWidget(retry_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        outer.addLayout(col, stretch=1)

        if animate and not self._reduced:
            self._run_entrance_anim()

    def set_reduced_effects(self, reduced: bool) -> None:
        if self._reduced != reduced:
            self._reduced = reduced
            self.update()

    def _copy_text(self, btn: _HoverIconButton) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._raw_text)
        btn.setToolTip(tr_key("chat.copied"))

    def _get_slide(self) -> float:
        return self._slide_offset

    def _set_slide(self, val: float) -> None:
        self._slide_offset = val
        self.update()

    slideOffset = Property(float, _get_slide, _set_slide)

    def _run_entrance_anim(self) -> None:
        eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(eff)
        self._fade_anim = QPropertyAnimation(eff, b"opacity", self)
        self._fade_anim.setDuration(180)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.finished.connect(lambda: self.setGraphicsEffect(None))
        self._fade_anim.start()

        self._slide_anim = QPropertyAnimation(self, b"slideOffset", self)
        self._slide_anim.setDuration(180)
        self._slide_anim.setStartValue(12.0)
        self._slide_anim.setEndValue(0.0)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide_anim.start()

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802
        if self._is_user:
            self.edit_clicked.emit(self._raw_text)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        w, h = self.width(), self.height()
        if w <= 8 or h <= 8:
            return
        pm = _get_cached_bubble_pixmap(w, h, self._is_user, self._is_error, self._reduced)
        painter = QPainter(self)
        painter.drawPixmap(0, int(round(self._slide_offset)), pm)
        painter.end()


class _ThinkingIndicator(QWidget):
    """Three glowing wave dots shown while Eman is thinking."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(30)
        self._phase = 0.0
        self._reduced = False
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 2, 10, 2)
        row.setSpacing(8)
        self._lbl = QLabel(tr_key("chat.thinking_dots"), self)
        self._lbl.setFont(app_font(12))
        self._lbl.setStyleSheet(f"color: {Colors.CYAN};")
        row.addSpacing(46)
        row.addWidget(self._lbl)
        row.addStretch(1)
        self.hide()

    def set_reduced_effects(self, reduced: bool) -> None:
        self._reduced = reduced
        if reduced and self._timer.isActive():
            self._timer.stop()
            self.update()
        elif not reduced and self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def set_active(self, active: bool) -> None:
        self.setVisible(active)
        if active and not self._reduced:
            self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        self._phase += 0.22
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        base_x = 16.0
        cy = self.height() * 0.5
        for i in range(3):
            wave = 0.0 if self._reduced else math.sin(self._phase - i * 0.8)
            y = cy - wave * 3.5
            alpha = int(175 + 75 * max(0.0, wave))
            painter.setBrush(qcolor(Colors.CYAN, alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(base_x + i * 11.0, y), 3.3, 3.3)
        painter.end()


class _Round3DActionButton(QPushButton):
    """3D raised round button with pressed-in state and optional listening pulse ring."""

    def __init__(self, icon_name: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(38, 38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setIcon(svg_icon(icon_name, Colors.BG_DARK, size=18))
        self.setIconSize(QSize(18, 18))
        self.setStyleSheet("border: none; background: transparent;")
        self._hovered = False
        self._pressed_in = False
        self._pulsing = False
        self._pulse_phase = 0.0
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(45)
        self._pulse_timer.timeout.connect(self._tick_pulse)

    def set_pulsing(self, pulsing: bool) -> None:
        self._pulsing = pulsing
        if pulsing:
            self._pulse_timer.start()
        else:
            self._pulse_timer.stop()
        self.update()

    def _tick_pulse(self) -> None:
        self._pulse_phase += 0.24
        self.update()

    def enterEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: object) -> None:  # noqa: N802
        self._pressed_in = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802
        self._pressed_in = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        inset = 3.0 if self._pressed_in else 2.0
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        c = rect.center()

        if self._pulsing:
            ring_alpha = int(120 + 110 * abs(math.sin(self._pulse_phase)))
            painter.setPen(QPen(qcolor(Colors.CYAN, ring_alpha), 3.0))
            painter.drawEllipse(rect.adjusted(-1.5, -1.5, 1.5, 1.5))

        grad = QRadialGradient(c.x() - 3.0, c.y() - 4.0, rect.width() * 0.65)
        grad.setColorAt(0.0, qcolor(Colors.TEXT, 235))
        grad.setColorAt(0.35, qcolor(Colors.CYAN if (self._hovered or self._pulsing) else Colors.TEAL, 255))
        grad.setColorAt(1.0, qcolor(Colors.TEAL, 235))
        painter.setBrush(grad)
        painter.setPen(QPen(qcolor(Colors.CYAN, 235), 1.4))
        painter.drawEllipse(rect)
        painter.end()
        super().paintEvent(event)


class _InputBar3D(QWidget):
    """3D raised pill input container with inner shadow and cyan focus glow."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(54)
        self._focused = False

    def set_focused(self, focused: bool) -> None:
        self._focused = focused
        self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        r = rect.height() / 2.0

        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, qcolor(Colors.BG_DARK, 245))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE_ALT, 225))
        painter.setBrush(grad)

        if self._focused:
            painter.setPen(QPen(qcolor(Colors.CYAN, 65), 4.0))
            painter.drawRoundedRect(rect, r, r)
        painter.setPen(QPen(qcolor(Colors.CYAN, 225 if self._focused else 120), 1.4))
        painter.drawRoundedRect(rect, r, r)

        # Inner top shadow + bottom highlight
        painter.setPen(QPen(qcolor(Colors.BG_DARK, 180), 1.2))
        painter.drawLine(QPointF(rect.left() + r, rect.top() + 1.5), QPointF(rect.right() - r, rect.top() + 1.5))
        painter.setPen(QPen(qcolor(Colors.TEXT, 24), 1.0))
        painter.drawLine(QPointF(rect.left() + r, rect.bottom() - 1.0), QPointF(rect.right() - r, rect.bottom() - 1.0))
        painter.end()


class _FadedScrollArea(QScrollArea):
    """Scroll area with slim glowing scrollbar and soft top/bottom edge fades."""

    def paintEvent(self, event: object) -> None:  # noqa: N802
        super().paintEvent(event)
        vp = self.viewport()
        w, h = vp.width(), vp.height()
        if h < 40:
            return
        p = QPainter(vp)
        top_g = QLinearGradient(0, 0, 0, 14)
        top_g.setColorAt(0.0, qcolor(Colors.SURFACE, 190))
        top_g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, 14, top_g)

        bot_g = QLinearGradient(0, h - 14, 0, h)
        bot_g.setColorAt(0.0, QColor(0, 0, 0, 0))
        bot_g.setColorAt(1.0, qcolor(Colors.SURFACE, 190))
        p.fillRect(0, h - 14, w, 14, bot_g)
        p.end()


class ChatPanel(QWidget):
    """Chamfered right panel containing Chat and Notes tabs."""

    send_text = Signal(str)
    mic_tapped = Signal()
    replay_requested = Signal(str)
    cancel_requested = Signal()
    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumWidth(310)
        self.setMaximumWidth(370)
        self._active_tab = 0
        self._reduced_effects = False

        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(0)

        # Tab bar
        tab_bar = QWidget(self)
        tab_bar.setFixedHeight(48)
        tab_layout = QHBoxLayout(tab_bar)
        tab_layout.setContentsMargins(4, 2, 4, 0)
        tab_layout.setSpacing(2)

        self._chat_tab = QPushButton(tr_key("tab.chat"), tab_bar)
        self._chat_tab.setIcon(svg_icon("chat", Colors.CYAN, size=18))
        self._chat_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chat_tab.clicked.connect(lambda: self.set_tab(0))

        self._notes_tab = QPushButton(tr_key("tab.notes"), tab_bar)
        self._notes_tab.setIcon(svg_icon("note", Colors.MUTED, size=18))
        self._notes_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self._notes_tab.clicked.connect(lambda: self.set_tab(1))

        tab_layout.addWidget(self._chat_tab, stretch=1)
        tab_layout.addWidget(self._notes_tab, stretch=1)
        root.addWidget(tab_bar)

        # Stacked content
        self._stack = QStackedWidget(self)
        root.addWidget(self._stack, stretch=1)

        # Page 0: Chat
        chat_page = QWidget(self)
        chat_layout = QVBoxLayout(chat_page)
        chat_layout.setContentsMargins(12, 10, 12, 12)
        chat_layout.setSpacing(8)

        self._scroll = _FadedScrollArea(chat_page)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        self._msg_container = QWidget(self._scroll)
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setContentsMargins(2, 6, 6, 6)
        self._msg_layout.setSpacing(10)
        self._msg_layout.addStretch(1)
        self._scroll.setWidget(self._msg_container)
        chat_layout.addWidget(self._scroll, stretch=1)

        # Jump to latest pill (shown when user scrolls up)
        self._jump_btn = QPushButton(tr_key("chat.jump_latest"), chat_page)
        self._jump_btn.setIcon(svg_icon("arrow_down", Colors.CYAN, size=14))
        self._jump_btn.setFixedHeight(26)
        self._jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._jump_btn.setFont(app_font(12))
        self._jump_btn.setStyleSheet(
            f"QPushButton {{ background-color: {Colors.SURFACE_ALT}; color: {Colors.CYAN}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 13px; padding: 0 12px; }}"
        )
        self._jump_btn.setVisible(False)
        self._jump_btn.clicked.connect(self._scroll_to_bottom)
        chat_layout.addWidget(self._jump_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # Glowing 3-dot thinking indicator and elapsed-time / recovery controls
        self._thinking_dots = _ThinkingIndicator(chat_page)
        chat_layout.addWidget(self._thinking_dots)

        self._thinking_bar = QWidget(chat_page)
        self._thinking_bar.setVisible(False)
        tb_layout = QHBoxLayout(self._thinking_bar)
        tb_layout.setContentsMargins(8, 2, 8, 2)
        tb_layout.setSpacing(8)
        self._thinking_label = QLabel(tr_key("brain.thinking_elapsed", seconds=0), self._thinking_bar)
        self._thinking_label.setFont(app_font(13))
        self._thinking_label.setStyleSheet(f"color: {Colors.CYAN};")
        tb_layout.addWidget(self._thinking_label, stretch=1)
        self._thinking_cancel_btn = QPushButton(tr_key("brain.cancel"), self._thinking_bar)
        self._thinking_cancel_btn.setFixedHeight(26)
        self._thinking_cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thinking_cancel_btn.setFont(app_font(12))
        self._thinking_cancel_btn.setStyleSheet(
            f"QPushButton {{ background-color: rgba(239, 68, 68, 0.20); color: {Colors.TEXT}; "
            f"border: 1px solid {Colors.RED}; border-radius: 6px; padding: 0 10px; }}"
        )
        self._thinking_cancel_btn.clicked.connect(self.cancel_requested.emit)
        self._thinking_cancel_btn.setVisible(False)
        tb_layout.addWidget(self._thinking_cancel_btn)
        self._thinking_retry_btn = QPushButton(tr_key("brain.retry"), self._thinking_bar)
        self._thinking_retry_btn.setFixedHeight(26)
        self._thinking_retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thinking_retry_btn.setFont(app_font(12))
        self._thinking_retry_btn.setStyleSheet(
            f"QPushButton {{ background-color: {Colors.SURFACE_ALT}; color: {Colors.CYAN}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 6px; padding: 0 10px; }}"
        )
        self._thinking_retry_btn.clicked.connect(self.retry_requested.emit)
        self._thinking_retry_btn.setVisible(False)
        tb_layout.addWidget(self._thinking_retry_btn)
        chat_layout.addWidget(self._thinking_bar)

        # 3D bottom input pill with Send + Mic buttons
        self._input_box = _InputBar3D(chat_page)
        in_layout = QHBoxLayout(self._input_box)
        in_layout.setContentsMargins(16, 6, 8, 6)
        in_layout.setSpacing(6)

        self._input = QLineEdit(self._input_box)
        self._input.setFont(app_font(14))
        self._input.setPlaceholderText(tr_key("chat.input.placeholder"))
        self._input.setStyleSheet(
            f"border: none; background: transparent; color: {Colors.TEXT};"
        )
        self._input.returnPressed.connect(self._on_submit)
        self._input.installEventFilter(self)
        in_layout.addWidget(self._input, stretch=1)

        self._send_btn = _Round3DActionButton("send", tr_key("chat.send.tooltip"), self._input_box)
        self._send_btn.clicked.connect(self._on_submit)
        in_layout.addWidget(self._send_btn)

        self._mic_btn = _Round3DActionButton("mic", tr_key("perm.mic.title"), self._input_box)
        self._mic_btn.clicked.connect(self.mic_tapped.emit)
        in_layout.addWidget(self._mic_btn)

        chat_layout.addWidget(self._input_box)
        self._stack.addWidget(chat_page)

        # Page 1: Notes
        self.notes_panel = NotesPanel(self)
        self._stack.addWidget(self.notes_panel)

        self.set_tab(0)

        # Initial sample messages matching Image 2
        self.add_message("user", "How far along is the project?", "English", True, animate=False)
        self.add_message("eman", "The project is 70% complete.", "English", True, animate=False)

    def eventFilter(self, watched: object, event: object) -> bool:  # noqa: N802
        if watched is self._input:
            etype = event.type()
            if etype == event.Type.FocusIn:
                self._input_box.set_focused(True)
            elif etype == event.Type.FocusOut:
                self._input_box.set_focused(False)
        return super().eventFilter(watched, event)

    def set_reduced_effects(self, reduced: bool) -> None:
        """Disable heavy shadows/animations in Simple mode or when FPS < 40."""
        if self._reduced_effects == reduced:
            return
        self._reduced_effects = reduced
        self._thinking_dots.set_reduced_effects(reduced)
        for i in range(self._msg_layout.count() - 1):
            item = self._msg_layout.itemAt(i)
            if item and isinstance(item.widget(), _MessageBubble):
                item.widget().set_reduced_effects(reduced)
        self.update()

    def set_listening(self, listening: bool) -> None:
        """Toggle the pulsing ring on the 3D mic button."""
        self._mic_btn.set_pulsing(listening)

    def set_thinking_active(self, active: bool) -> None:
        """Show/hide the 3 glowing thinking dots."""
        self._thinking_dots.set_active(active)

    def set_still_thinking(self, visible: bool) -> None:
        """Compatibility method for existing callers."""
        self._thinking_bar.setVisible(visible)

    def set_thinking_elapsed(self, seconds: int, active: bool, can_recover: bool = False) -> None:
        """Show elapsed thinking time and reveal recovery buttons after 30 seconds."""
        if not active:
            self._thinking_bar.setVisible(False)
            self._thinking_cancel_btn.setVisible(False)
            self._thinking_retry_btn.setVisible(False)
            return
        text_key = "brain.still_working" if seconds >= 8 else "brain.thinking_elapsed"
        self._thinking_label.setText(tr_key(text_key, seconds=seconds))
        self._thinking_bar.setVisible(True)
        self._thinking_cancel_btn.setVisible(can_recover)
        self._thinking_retry_btn.setVisible(can_recover)

    def set_tab(self, index: int) -> None:
        """Switch between Chat (0) and Notes (1) tabs."""
        self._active_tab = index
        self._stack.setCurrentIndex(index)

        active_style = (
            f"QPushButton {{"
            f"  color: {Colors.CYAN};"
            f"  background-color: rgba(34, 211, 238, 0.14);"
            f"  border: none;"
            f"  border-bottom: 2px solid {Colors.CYAN};"
            f"  padding: 8px;"
            f"}}"
        )
        idle_style = (
            f"QPushButton {{"
            f"  color: {Colors.MUTED};"
            f"  background-color: transparent;"
            f"  border: none;"
            f"  border-bottom: 1px solid {Colors.BORDER_DIM};"
            f"  padding: 8px;"
            f"}}"
            f"QPushButton:hover {{ color: {Colors.TEXT}; }}"
        )
        self._chat_tab.setStyleSheet(active_style if index == 0 else idle_style)
        self._notes_tab.setStyleSheet(active_style if index == 1 else idle_style)
        self._chat_tab.setIcon(svg_icon("chat", Colors.CYAN if index == 0 else Colors.MUTED, size=18))
        self._notes_tab.setIcon(svg_icon("note", Colors.CYAN if index == 1 else Colors.MUTED, size=18))

    def clear_messages(self) -> None:
        """Remove all currently displayed message widgets."""
        while self._msg_layout.count() > 1:
            item = self._msg_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

    def add_message(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        raw_text: str | None = None,
        is_error: bool = False,
        animate: bool = True,
    ) -> None:
        """Append a 3D message bubble and scroll to the bottom after layout updates."""
        row = _MessageBubble(
            sender,
            text,
            language,
            is_online,
            raw_text=raw_text,
            is_error=is_error,
            reduced_effects=self._reduced_effects,
            animate=animate,
            parent=self._msg_container,
        )
        row.replay_clicked.connect(self.replay_requested.emit)
        row.edit_clicked.connect(self._populate_for_edit)
        row.retry_clicked.connect(self.retry_requested.emit)
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, row)
        QTimer.singleShot(0, self._scroll_to_bottom)

    def _populate_for_edit(self, raw_text: str) -> None:
        self._input.setText(raw_text)
        self._input.setFocus()
        self._input.selectAll()

    def _on_scroll_changed(self, value: int) -> None:
        bar = self._scroll.verticalScrollBar()
        self._jump_btn.setVisible(bar.maximum() > 20 and (bar.maximum() - value) > 36)

    def _scroll_to_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._jump_btn.setVisible(False)

    def _on_submit(self) -> None:
        txt = self._input.text().strip()
        if txt:
            self._input.clear()
            self.send_text.emit(txt)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        # Layered glass surface
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, qcolor(Colors.SURFACE_ALT, 215))
        grad.setColorAt(1.0, qcolor(Colors.SURFACE, 200))
        painter.fillPath(path, grad)

        # Subtle HUD grid texture inside panel
        if not self._reduced_effects:
            painter.save()
            painter.setClipPath(path)
            painter.setPen(QPen(qcolor(Colors.CYAN, 10), 1.0))
            for gx in range(int(rect.left()), int(rect.right()), 28):
                painter.drawLine(gx, int(rect.top()), gx, int(rect.bottom()))
            for gy in range(int(rect.top()), int(rect.bottom()), 28):
                painter.drawLine(int(rect.left()), gy, int(rect.right()), gy)
            # Soft inner shadow along top edge
            inner_sh = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + 18.0))
            inner_sh.setColorAt(0.0, qcolor(Colors.BG_DARK, 110))
            inner_sh.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 18.0), inner_sh)
            painter.restore()

            painter.setPen(QPen(qcolor(Colors.CYAN, 50), 4.0))
            painter.drawPath(path)

        painter.setPen(QPen(qcolor(Colors.CYAN, 200), 1.5))
        painter.drawPath(path)
        painter.end()


# Preserve the established import path and API while using the v2 terminal-style view.
from widgets.terminal_chat_panel import TerminalChatPanel as ChatPanel
