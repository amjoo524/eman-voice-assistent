"""Terminal-style rich text Chat/Notes panel with the legacy ChatPanel API."""

from __future__ import annotations

import html
import re
import unicodedata
from collections import deque
from datetime import datetime
from typing import Iterable

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QPainter, QPen, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QFrame,
    QScrollBar,
    QSizePolicy,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from core.strings_en import tr_key
from theme.theme import Colors, Fonts, Metrics, chamfer_path, hud_font, qcolor
from widgets.chat_history_popover import ChatHistoryPopover
from widgets.eman_console import EmanConsole
from widgets.icons import svg_icon
from widgets.notes_panel import NotesPanel
from widgets.panels import Card, Pill


class TerminalChatPanel(Card):
    """Rich-text conversation view. Public signals/methods match widgets.chat_panel.ChatPanel."""

    send_text = Signal(str)
    mic_tapped = Signal()
    replay_requested = Signal(str)
    cancel_requested = Signal()
    retry_requested = Signal()
    clear_chat_requested = Signal()
    new_chat_requested = Signal()
    history_requested = Signal()
    expand_toggled = Signal(bool)
    collapse_toggled = Signal(bool)
    console_toggled = Signal(bool)

    _LTR_RUN = re.compile(r"[A-Za-z0-9]+(?:[.,:%/-][A-Za-z0-9]+)*%?")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, chamfered=True, rounded=False, fill_color=Colors.CHAT_BODY)
        self.setObjectName("chatPanel")
        self.setMinimumWidth(Metrics.CHAT_PANEL_MIN_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._active_tab = 0
        self._reduced_effects = False
        self._entries: list[dict[str, object]] = []
        self._history: deque[str] = deque(maxlen=Metrics.CHAT_INPUT_HISTORY_MAX)
        self._history_index = 0
        self._history_draft = ""
        self._font_px = Metrics.CHAT_DEFAULT_PX
        self._replay_enabled = False
        self._thinking_frame = 0
        self._thinking_elapsed = 0
        self._restore_queue: list[object] = []
        self._restore_index = 0
        self._streaming_index: int | None = None
        self._stream_start_pos: int | None = None
        self._console_open = False
        self._expanded = False
        self._collapsed = False
        self._has_unread_while_collapsed = False
        self._is_waiting = False

        root = QVBoxLayout(self)
        root.setContentsMargins(Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET)
        root.setSpacing(0)

        tab_bar = QWidget(self)
        tab_bar.setFixedHeight(44)
        tab_bar.setObjectName("chatHeaderBar")
        tab_bar.setStyleSheet(
            f"QWidget#chatHeaderBar {{ background: {Colors.CHAT_HEADER}; "
            f"border-bottom: 1px solid {Colors.BORDER_DIM}; }}"
        )
        tab_layout = QHBoxLayout(tab_bar)
        tab_layout.setContentsMargins(14, 0, 10, 0)
        tab_layout.setSpacing(8)
        self._chat_tab = self._make_tab("tab.chat", "chat", tab_bar)
        divider = QFrame(tab_bar)
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setFixedHeight(14)
        divider.setStyleSheet(f"color: {Colors.BORDER_DIM}; background: {Colors.BORDER_DIM};")
        self._notes_tab = self._make_tab("tab.notes", "note", tab_bar)
        tab_layout.addWidget(self._chat_tab)
        tab_layout.addWidget(divider)
        tab_layout.addWidget(self._notes_tab)
        tab_layout.addStretch(1)

        self._new_btn = self._make_header_icon_btn("plus", "chat.v3.new_chat", tab_bar)
        self._new_btn.clicked.connect(self.new_chat_requested.emit)
        self._history_btn = self._make_header_icon_btn("history", "chat.v3.history", tab_bar)
        self._history_btn.clicked.connect(self.history_requested.emit)
        self._console_btn = self._make_header_icon_btn("terminal", "chat.v3.console", tab_bar)
        self._console_btn.clicked.connect(self.toggle_console)

        hdr_div2 = QFrame(tab_bar)
        hdr_div2.setFrameShape(QFrame.Shape.VLine)
        hdr_div2.setFixedHeight(14)
        hdr_div2.setStyleSheet(f"color: {Colors.BORDER_DIM}; background: {Colors.BORDER_DIM};")

        self._expand_btn = self._make_header_icon_btn("expand", "chat.v3.expand", tab_bar)
        self._expand_btn.clicked.connect(self.toggle_expand)
        self._collapse_btn = self._make_header_icon_btn("panel_right", "chat.v3.collapse_rail", tab_bar)
        self._collapse_btn.clicked.connect(self.toggle_collapsed)

        for btn in (self._new_btn, self._history_btn, self._console_btn, hdr_div2, self._expand_btn, self._collapse_btn):
            tab_layout.addWidget(btn)
        # Hidden compatibility button for existing v2 widget tests (clear_chat_requested).
        self._clear_btn = QPushButton(tab_bar)
        self._clear_btn.setVisible(False)
        self._clear_btn.clicked.connect(self.clear_chat_requested.emit)
        self._tab_bar = tab_bar
        root.addWidget(tab_bar)

        # Collapsed thin rail (44px)
        self._rail = QWidget(self)
        self._rail.setVisible(False)
        rail_layout = QVBoxLayout(self._rail)
        rail_layout.setContentsMargins(6, 10, 6, 10)
        rail_layout.setSpacing(10)
        self._rail_toggle_btn = self._make_header_icon_btn("panel_right", "chat.v3.expand_rail", self._rail)
        self._rail_toggle_btn.clicked.connect(self.toggle_collapsed)
        rail_layout.addWidget(self._rail_toggle_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        self._rail_dot = QLabel(self._rail)
        self._rail_dot.setFixedSize(8, 8)
        self._rail_dot.setStyleSheet(f"background: {Colors.CYAN}; border-radius: 4px;")
        self._rail_dot.setVisible(False)
        rail_layout.addWidget(self._rail_dot, alignment=Qt.AlignmentFlag.AlignHCenter)
        rail_layout.addStretch(1)
        root.addWidget(self._rail)

        self._stack = QStackedWidget(self)
        self._page_container = QWidget(self._stack)
        page_layout = QVBoxLayout(self._page_container)
        page_layout.setContentsMargins(Metrics.CHAT_CONTENT_PADDING_X, Metrics.CHAT_CONTENT_PADDING_Y, Metrics.CHAT_CONTENT_PADDING_X, Metrics.CHAT_CONTENT_PADDING_Y)
        page_layout.setSpacing(Metrics.CHAT_CONTENT_GAP)

        self._browser = QTextBrowser(self._page_container)
        self._browser.setOpenLinks(False)
        self._browser.setOpenExternalLinks(False)
        self._browser.setFrameShape(QFrame.Shape.NoFrame)
        self._browser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._browser.customContextMenuRequested.connect(self._show_context_menu)
        self._browser.anchorClicked.connect(self._on_anchor_clicked)
        self._browser.setFont(hud_font(self._font_px))
        self._browser.document().setDocumentMargin(Metrics.CHAT_DOCUMENT_MARGIN)
        self._browser.setStyleSheet(
            f"QTextBrowser {{ background: transparent; border: none; color: {Colors.TEXT}; "
            f"selection-background-color: {Colors.GLOW}; }}"
            f"QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 2px 4px 0; border: none; }}"
            f"QScrollBar::handle:vertical {{ background: rgba(21, 80, 106, 0.85); min-height: 32px; border-radius: 4px; border: none; }}"
            f"QScrollBar::handle:vertical:hover {{ background: {Colors.CYAN}; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; width: 0px; border: none; background: transparent; }}"
            f"QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; border: none; }}"
        )
        self._body_stack = QStackedWidget(self._page_container)
        self._empty_state = QWidget(self._body_stack)
        empty_layout = QVBoxLayout(self._empty_state)
        empty_layout.setContentsMargins(18, 28, 18, 18)
        empty_layout.setSpacing(8)
        empty_layout.addStretch(1)
        bot_lbl = QLabel(self._empty_state)
        bot_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bot_lbl.setPixmap(svg_icon("bot", Colors.CHAT_PLACEHOLDER, size=28).pixmap(28, 28))
        empty_layout.addWidget(bot_lbl)
        empty_title = QLabel(tr_key("chat.v3.empty_title"), self._empty_state)
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title.setFont(hud_font(13))
        empty_title.setStyleSheet(
            f"color: {Colors.MUTED}; font-weight: 700; letter-spacing: 1.8px; background: transparent;"
        )
        empty_layout.addWidget(empty_title)
        empty_sub = QLabel(tr_key("chat.v3.empty_subtitle"), self._empty_state)
        empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_sub.setWordWrap(True)
        empty_sub.setFont(hud_font(12))
        empty_sub.setStyleSheet(f"color: {Colors.CHAT_PLACEHOLDER}; background: transparent;")
        empty_layout.addWidget(empty_sub)
        empty_layout.addStretch(2)

        self._body_stack.addWidget(self._empty_state)
        self._body_stack.addWidget(self._browser)
        page_layout.addWidget(self._body_stack, stretch=1)

        self._new_output = QPushButton(tr_key("chat.new_output"), self._page_container)
        self._new_output.setFont(hud_font(Metrics.META_PX))
        self._new_output.setCursor(Qt.CursorShape.PointingHandCursor)
        self._new_output.setStyleSheet(self._minor_button_style())
        self._new_output.clicked.connect(self._scroll_to_bottom)
        self._new_output.setVisible(False)
        page_layout.addWidget(self._new_output, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._thinking_line = QLabel(self._page_container)
        self._thinking_line.setFont(hud_font(Metrics.META_PX))
        self._thinking_line.setStyleSheet(f"color: {Colors.CYAN};")
        self._thinking_line.setVisible(False)
        thinking_row = QWidget(self._page_container)
        thinking_layout = QHBoxLayout(thinking_row)
        thinking_layout.setContentsMargins(Metrics.THINKING_ROW_PADDING_X, 0, Metrics.THINKING_ROW_PADDING_X, 0)
        thinking_layout.setSpacing(Metrics.THINKING_ROW_GAP)
        thinking_layout.addWidget(self._thinking_line, stretch=1)
        self._thinking_cancel = QPushButton(tr_key("chat.stop"), thinking_row)
        self._thinking_cancel.setToolTip(tr_key("brain.cancel"))
        self._thinking_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self._thinking_cancel.setFont(hud_font(Metrics.META_PX))
        self._thinking_cancel.setStyleSheet(
            f"QPushButton {{ color:{Colors.RED}; background:{Colors.SURFACE_ALT}; border:{Metrics.PANEL_BORDER}px solid {Colors.RED}; "
            f"border-radius:{Metrics.CONTROL_RADIUS}px; padding:{Metrics.CONTROL_PADDING_Y}px {Metrics.CONTROL_PADDING_X}px; }}"
        )
        self._thinking_cancel.clicked.connect(self.cancel_requested.emit)
        self._thinking_cancel.setVisible(False)
        thinking_layout.addWidget(self._thinking_cancel)
        self._thinking_retry = QPushButton(tr_key("brain.retry"), thinking_row)
        self._thinking_retry.setFont(hud_font(Metrics.META_PX))
        self._thinking_retry.setStyleSheet(self._minor_button_style())
        self._thinking_retry.clicked.connect(self.retry_requested.emit)
        self._thinking_retry.setVisible(False)
        thinking_layout.addWidget(self._thinking_retry)
        page_layout.addWidget(thinking_row)
        self._thinking_timer = QTimer(self)
        self._thinking_timer.setInterval(Metrics.THINKING_TICK_MS)
        self._thinking_timer.timeout.connect(self._tick_thinking)

        self._stack.addWidget(self._page_container)
        self.notes_panel = NotesPanel(self._stack)
        self.notes_panel.setStyleSheet(
            f"background: {Colors.CHAT_BODY}; color: {Colors.TEXT}; font-family: '{Fonts.MONO}'; "
            f"font-size: {Metrics.CHAT_DEFAULT_PX}px; border: none;"
        )
        self._stack.addWidget(self.notes_panel)
        self.console_widget = EmanConsole(parent=self._stack)
        self._stack.addWidget(self.console_widget)
        root.addWidget(self._stack, stretch=1)

        self.history_popover = ChatHistoryPopover(self)
        self.history_popover.closed.connect(self._on_history_closed)

        input_wrap = QWidget(self)
        self._input_wrap = input_wrap
        wrap_layout = QVBoxLayout(input_wrap)
        wrap_layout.setContentsMargins(12, 4, 12, 12)
        wrap_layout.setSpacing(0)

        input_row = QWidget(input_wrap)
        input_row.setFixedHeight(46)
        input_row.setObjectName("chatInputRow")
        input_row.setStyleSheet(
            f"QWidget#chatInputRow {{ background: {Colors.CHAT_INPUT_BG}; border: 1px solid {Colors.CHAT_INPUT_BORDER}; "
            f"border-radius: {Metrics.CHAT_INPUT_RADIUS}px; }}"
        )
        input_layout = QHBoxLayout(input_row)
        input_layout.setContentsMargins(14, 0, 8, 0)
        input_layout.setSpacing(6)
        self._input = QLineEdit(input_row)
        self._input.setFont(hud_font(14))
        self._input.setPlaceholderText(tr_key("chat.input.placeholder"))
        self._input.setStyleSheet(
            f"QLineEdit {{ color: {Colors.TEXT}; background: transparent; border: none; selection-background-color: {Colors.GLOW}; }}"
        )
        self._input.returnPressed.connect(self._on_submit)
        self._input.textChanged.connect(self._sync_send_button)
        self._input.installEventFilter(self)
        input_layout.addWidget(self._input, stretch=1)
        self._mic_btn = QPushButton(input_row)
        self._mic_btn.setFixedSize(30, 30)
        self._mic_btn.setToolTip(tr_key("perm.mic.title"))
        self._mic_btn.setAccessibleName(tr_key("perm.mic.title"))
        self._mic_btn.setIcon(svg_icon("mic", Colors.CHAT_PLACEHOLDER, size=16))
        self._mic_btn.setIconSize(QSize(16, 16))
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setStyleSheet(self._action_style())
        self._mic_btn.clicked.connect(self.mic_tapped.emit)
        input_layout.addWidget(self._mic_btn)

        self._attach_btn = QPushButton(input_row)
        self._attach_btn.setFixedSize(30, 30)
        self._attach_btn.setEnabled(False)
        self._attach_btn.setToolTip(tr_key("chat.v3.attach_soon"))
        self._attach_btn.setAccessibleName(tr_key("chat.v3.attach_soon"))
        self._attach_btn.setIcon(svg_icon("paperclip", Colors.CHAT_PLACEHOLDER, size=16))
        self._attach_btn.setIconSize(QSize(16, 16))
        self._attach_btn.setStyleSheet("QPushButton { background: transparent; border: none; opacity: 0.45; }")
        input_layout.addWidget(self._attach_btn)

        self._send_btn = QPushButton(input_row)
        self._send_btn.setFixedSize(32, 32)
        self._send_btn.setToolTip(tr_key("chat.send.tooltip"))
        self._send_btn.setAccessibleName(tr_key("chat.send.tooltip"))
        self._send_btn.setIcon(svg_icon("arrow_up", Colors.TEXT, size=16))
        self._send_btn.setIconSize(QSize(16, 16))
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.clicked.connect(self._on_send_or_stop)
        input_layout.addWidget(self._send_btn)
        wrap_layout.addWidget(input_row)
        root.addWidget(input_wrap)

        self._browser.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self._install_shortcuts()
        self.set_tab(0)
        self._sync_send_button()
        self._sync_empty_state()

    def _make_tab(self, key: str, icon_name: str, parent: QWidget) -> QPushButton:
        _ = icon_name
        button = QPushButton(tr_key(key).upper(), parent)
        button.setFont(hud_font(12))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedHeight(42)
        button.setStyleSheet(
            f"QPushButton {{ color: {Colors.MUTED}; background: transparent; border: none; "
            f"letter-spacing: 1.5px; font-weight: 700; padding: 0 4px; }}"
            f"QPushButton:hover {{ color: {Colors.TEXT}; }}"
        )
        button.clicked.connect(lambda: self.set_tab(0 if key == "tab.chat" else 1))
        return button

    @staticmethod
    def _minor_button_style() -> str:
        return (
            f"QPushButton {{ color: {Colors.CYAN}; background: {Colors.SURFACE_ALT}; "
            f"border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; border-radius: {Metrics.PILL_RADIUS}px; "
            f"padding: {Metrics.CONTROL_PADDING_Y}px {Metrics.CONTROL_PADDING_X}px; }}"
        )

    @staticmethod
    def _action_style() -> str:
        return (
            f"QPushButton {{ color: {Colors.CYAN}; background: transparent; border: {Metrics.PANEL_BORDER}px solid transparent; "
            f"border-radius: {Metrics.PILL_RADIUS}px; }}"
            f"QPushButton:hover {{ background: {Colors.SURFACE_ALT}; border-color: {Colors.CYAN}; }}"
            f"QPushButton:focus {{ border-color: {Colors.ICE_BLUE}; }}"
        )

    def _install_shortcuts(self) -> None:
        for sequence, callback in (
            ("Ctrl+L", self.clear_messages),
            ("Ctrl++", lambda: self._change_font_size(Metrics.CHAT_FONT_STEP)),
            ("Ctrl+-", lambda: self._change_font_size(-Metrics.CHAT_FONT_STEP)),
            ("End", self._scroll_to_bottom),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def eventFilter(self, watched: object, event: object) -> bool:  # noqa: N802
        if watched is self._input and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if isinstance(key_event, QKeyEvent):
                if key_event.key() == Qt.Key.Key_Escape:
                    self._input.clear()
                    return True
                if key_event.key() == Qt.Key.Key_Up:
                    self._recall_history(-1)
                    return True
                if key_event.key() == Qt.Key.Key_Down:
                    self._recall_history(1)
                    return True
        return super().eventFilter(watched, event)

    def _recall_history(self, offset: int) -> None:
        if not self._history:
            return
        if self._history_index == len(self._history):
            self._history_draft = self._input.text()
        self._history_index = max(0, min(len(self._history), self._history_index + offset))
        if self._history_index == len(self._history):
            self._input.setText(self._history_draft)
        else:
            self._input.setText(list(self._history)[self._history_index])
        self._input.setCursorPosition(len(self._input.text()))

    def _change_font_size(self, delta: int) -> None:
        self._font_px = max(Metrics.CHAT_MIN_PX, min(Metrics.CHAT_MAX_PX, self._font_px + delta))
        self._browser.setFont(hud_font(self._font_px))
        self._input.setFont(hud_font(self._font_px))
        self._render_entries()

    @staticmethod
    def _rtl(text: str) -> bool:
        for char in text:
            direction = unicodedata.bidirectional(char)
            if direction in {"R", "AL"}:
                return True
            if direction == "L":
                return False
        return False

    @classmethod
    def _mixed_html(cls, text: str) -> str:
        # Format fenced ```code``` blocks, inline `code`, **bold**, and URLs while keeping RTL/LTR runs clean.
        fenced_parts = re.split(r"(```[\s\S]*?```)", text)
        out: list[str] = []
        for fpart in fenced_parts:
            if fpart.startswith("```") and fpart.endswith("```") and len(fpart) >= 6:
                inner = fpart[3:-3]
                if "\n" in inner:
                    first_nl = inner.find("\n")
                    lang_hint = inner[:first_nl].strip()
                    if lang_hint.isalnum() and len(lang_hint) <= 16:
                        inner = inner[first_nl + 1 :]
                code_escaped = html.escape(inner.strip("\r\n")).replace("\n", "<br/>")
                out.append(
                    f'<pre dir="ltr" style="background-color:rgba(1,12,23,0.9);color:{Colors.CYAN};'
                    f'border:1px solid {Colors.BORDER_DIM};padding:8px 10px;margin:6px 0;'
                    f'white-space:pre-wrap;font-family:&quot;{Fonts.MONO}&quot;;">{code_escaped}</pre>'
                )
                continue
            segments = re.split(r"(`[^`\n]+`|\*\*[^*\n]+\*\*|https?://[^\s<>\"]+)", fpart)
            for seg in segments:
                if not seg:
                    continue
                if seg.startswith("`") and seg.endswith("`") and len(seg) >= 2:
                    code_txt = html.escape(seg[1:-1])
                    out.append(
                        f'<code dir="ltr" style="background-color:rgba(0,225,238,0.12);'
                        f'color:{Colors.CYAN};padding:1px 4px;border-radius:4px;">{code_txt}</code>'
                    )
                    continue
                if seg.startswith("**") and seg.endswith("**") and len(seg) >= 4:
                    out.append(f"<b>{html.escape(seg[2:-2])}</b>")
                    continue
                if seg.startswith(("http://", "https://")):
                    safe_url = html.escape(seg)
                    out.append(f'<a href="{safe_url}" style="color:{Colors.CYAN};">{safe_url}</a>')
                    continue
                last = 0
                for match in cls._LTR_RUN.finditer(seg):
                    out.append(html.escape(seg[last:match.start()]).replace("\n", "<br/>"))
                    out.append(f'<span dir="ltr">{html.escape(match.group(0))}</span>')
                    last = match.end()
                out.append(html.escape(seg[last:]).replace("\n", "<br/>"))
        return "".join(out)

    def _render_entry(self, entry: dict[str, object], index: int) -> str:
        sender = str(entry.get("sender", "eman"))
        text = str(entry.get("text", ""))
        language = str(entry.get("language", "English"))
        rtl = self._rtl(text)
        text_html = self._mixed_html(text)
        is_error = bool(entry.get("is_error", False))
        body_color = Colors.RED if is_error else Colors.TEXT

        if sender == "user":
            prefix = f'<span style="color:{Colors.GREEN};font-weight:700">{tr_key("chat.user_prefix")}</span>'
            source = tr_key("chat.meta.voice" if entry.get("input_source") == "voice" else "chat.meta.typed")
            meta = f'{tr_key("chat.meta.prefix")}{html.escape(source)} · {html.escape(language)} · {html.escape(str(entry.get("time", "")))}'
            card_bg = "rgba(3, 27, 42, 0.55)"
            accent = Colors.GREEN
        elif sender in {"system", "notes"}:
            prefix = f'<span style="color:{Colors.MUTED}">{tr_key("chat.system_prefix")}</span>'
            meta = ""
            card_bg = "rgba(0, 17, 30, 0.35)"
            accent = Colors.BORDER_DIM
        elif is_error:
            prefix = f'<span style="color:{Colors.RED};font-weight:700">{tr_key("chat.error_prefix")}</span>'
            meta = ""
            card_bg = "rgba(255, 77, 91, 0.12)"
            accent = Colors.RED
        else:
            prefix = f'<span style="color:{Colors.CYAN};font-weight:700">{tr_key("chat.eman_prefix")}</span>'
            source = str(entry.get("source", ""))
            seconds = entry.get("seconds")
            meta_text = " · ".join(
                value for value in (
                    source,
                    f"{float(seconds):.1f}s" if seconds is not None else "",
                    language,
                    str(entry.get("time", "")),
                ) if value
            )
            meta = html.escape(meta_text)
            if self._replay_enabled and bool(entry.get("replay_enabled", True)):
                meta += f' · <a href="eman-replay:{index}" style="color:{Colors.CYAN};text-decoration:none;">[replay]</a>'
            meta = f'{tr_key("chat.meta.prefix")}{meta}' if meta_text else ""
            card_bg = "rgba(0, 17, 30, 0.72)"
            accent = Colors.CYAN

        if (sender == "user" or sender == "eman") and not rtl:
            body_html = f'{prefix} &nbsp; <span style="color:{body_color}">{text_html}</span>'
        else:
            font_family = Fonts.URDU if rtl else (Fonts.HINDI if any("\u0900" <= char <= "\u097F" for char in text) else Fonts.MONO)
            body_html = (
                f'{prefix}<br/><span dir="{"rtl" if rtl else "ltr"}" '
                f'style="display:block;width:100%;text-align:{"right" if rtl else "left"};'
                f'direction:{"rtl" if rtl else "ltr"};font-family:&quot;{font_family}&quot;;color:{body_color}">{text_html}</span>'
            )

        meta_html = (
            f'<div style="margin-top:4px;color:{Colors.MUTED};font-size:{Metrics.META_PX}px">{meta}</div>'
            if meta else ""
        )
        return (
            f'<table width="100%" cellspacing="0" cellpadding="0" style="margin:6px 0 8px 0;">'
            f'<tr><td style="background-color:{card_bg};border-left:2px solid {accent};'
            f'padding:8px 12px;line-height:{Metrics.CHAT_LINE_HEIGHT};word-wrap:break-word;">'
            f'{body_html}{meta_html}</td></tr></table>'
        )

    def _append_entry(self, entry: dict[str, object], *, scroll: bool = True) -> None:
        scrollbar = self._browser.verticalScrollBar()
        was_at_bottom = scrollbar.maximum() - scrollbar.value() <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD
        was_empty = not self._entries
        self._entries.append(entry)
        if was_empty or len(self._entries) > Metrics.CHAT_HISTORY_LIVE:
            self._entries = self._entries[-Metrics.CHAT_HISTORY_LIVE:]
            self._render_entries()
        else:
            cursor = self._browser.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            if not self._browser.document().isEmpty():
                cursor.insertBlock()
            cursor.insertHtml(self._render_entry(entry, len(self._entries) - 1))
            self._browser.setTextCursor(cursor)
        self._sync_empty_state()
        if self._collapsed and entry.get("sender") == "eman":
            self._has_unread_while_collapsed = True
            self._rail_dot.setVisible(True)
        if scroll and was_at_bottom:
            QTimer.singleShot(0, self._scroll_to_bottom)
        elif scroll:
            self._new_output.setVisible(True)

    def _render_entries(self) -> None:
        self._stream_start_pos = None
        self._sync_empty_state()
        if not self._entries:
            self._browser.clear()
            return
        html_doc = "".join(self._render_entry(entry, index) for index, entry in enumerate(self._entries))
        self._browser.setHtml(html_doc)

    def _replace_streaming_block(self, entry: dict[str, object], index: int, *, preserve_scroll: bool = True) -> None:
        """Update only the active streaming entry in-place without rebuilding the whole document."""
        scrollbar = self._browser.verticalScrollBar()
        old_val = scrollbar.value()
        old_max = scrollbar.maximum()
        was_at_bottom = (old_max - old_val) <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD

        doc = self._browser.document()
        was_blocked = scrollbar.signalsBlocked()
        scrollbar.blockSignals(True)
        try:
            cursor = QTextCursor(doc)
            cursor.beginEditBlock()
            try:
                if self._stream_start_pos is None or self._stream_start_pos > max(0, doc.characterCount() - 1):
                    cursor.movePosition(QTextCursor.MoveOperation.End)
                    if not doc.isEmpty():
                        cursor.insertBlock()
                    self._stream_start_pos = cursor.position()
                else:
                    cursor.setPosition(self._stream_start_pos)
                    cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                cursor.insertHtml(self._render_entry(entry, index))
            finally:
                cursor.endEditBlock()

            if preserve_scroll and was_at_bottom:
                scrollbar.setValue(scrollbar.maximum())
                self._new_output.setVisible(False)
            elif preserve_scroll:
                scrollbar.setValue(min(old_val, scrollbar.maximum()))
                self._new_output.setVisible(True)
        finally:
            scrollbar.blockSignals(was_blocked)

    def begin_streaming_message(self, language: str, source: str | None = None) -> None:
        """Create a live placeholder entry that updates incrementally as chunks arrive."""
        self.discard_streaming_message()
        self._entries.append({
            "sender": "eman",
            "text": "",
            "language": language,
            "is_error": False,
            "input_source": "typed",
            "source": source or "",
            "seconds": None,
            "time": datetime.now().strftime(Metrics.CHAT_TIME_FORMAT),
            "replay_enabled": False,
        })
        self._streaming_index = len(self._entries) - 1
        self._stream_start_pos = None

    def append_streaming_chunk(self, chunk: str) -> None:
        """Append an incremental text chunk to the active streaming entry."""
        if self._streaming_index is None or not chunk:
            return
        if self._streaming_index >= len(self._entries):
            self._streaming_index = None
            self._stream_start_pos = None
            return
        entry = self._entries[self._streaming_index]
        raw = str(entry.get("raw_stream", "")) + chunk
        entry["raw_stream"] = raw
        # Hide any trailing [[ACTION:...]] tag while streaming.
        visible = raw.split("[[ACTION:", 1)[0].rstrip()
        if visible == entry.get("text"):
            return
        entry["text"] = visible
        self._thinking_line.setVisible(False)
        self._thinking_timer.stop()
        self._replace_streaming_block(entry, self._streaming_index, preserve_scroll=True)

    def finish_streaming_message(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        source: str | None = None,
        seconds: float | None = None,
        replay_enabled: bool = True,
    ) -> None:
        """Finalize the active streaming entry or append a normal message if none is active."""
        if self._streaming_index is None or self._streaming_index >= len(self._entries):
            self._stream_start_pos = None
            self.add_message(
                sender, text, language, is_online,
                source=source, seconds=seconds, replay_enabled=replay_enabled,
            )
            return
        self._thinking_line.setVisible(False)
        self._thinking_timer.stop()
        idx = self._streaming_index
        entry = self._entries[idx]
        entry.update({
            "sender": sender,
            "text": text,
            "language": language,
            "is_error": False,
            "source": source or "",
            "seconds": seconds,
            "time": datetime.now().strftime(Metrics.CHAT_TIME_FORMAT),
            "replay_enabled": replay_enabled,
        })
        entry.pop("raw_stream", None)
        self._streaming_index = None
        self._replace_streaming_block(entry, idx, preserve_scroll=True)
        self._stream_start_pos = None

    def discard_streaming_message(self) -> None:
        """Remove an incomplete streaming entry (e.g. on cancel or error)."""
        if self._streaming_index is None:
            self._stream_start_pos = None
            return
        idx = self._streaming_index
        start_pos = self._stream_start_pos
        self._streaming_index = None
        self._stream_start_pos = None
        if 0 <= idx < len(self._entries):
            self._entries.pop(idx)
            doc = self._browser.document()
            if start_pos is not None and 0 <= start_pos < doc.characterCount():
                scrollbar = self._browser.verticalScrollBar()
                old_val = scrollbar.value()
                was_blocked = scrollbar.signalsBlocked()
                scrollbar.blockSignals(True)
                try:
                    cursor = QTextCursor(doc)
                    cursor.setPosition(start_pos)
                    cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                    scrollbar.setValue(min(old_val, scrollbar.maximum()))
                finally:
                    scrollbar.blockSignals(was_blocked)
            else:
                self._render_entries()

    def add_message(
        self,
        sender: str,
        text: str,
        language: str,
        is_online: bool,
        raw_text: str | None = None,
        is_error: bool = False,
        animate: bool = True,
        input_source: str = "typed",
        source: str | None = None,
        seconds: float | None = None,
        replay_enabled: bool = True,
    ) -> None:
        _ = (raw_text, is_online, animate)
        self._thinking_line.setVisible(False)
        self._thinking_timer.stop()
        self._append_entry({
            "sender": sender,
            "text": text,
            "language": language,
            "is_error": is_error,
            "input_source": input_source if input_source in {"typed", "voice"} else "typed",
            "source": source or "",
            "seconds": seconds,
            "time": datetime.now().strftime(Metrics.CHAT_TIME_FORMAT),
            "replay_enabled": replay_enabled,
        })

    def load_history(self, messages: Iterable[object]) -> None:
        self.clear_messages()
        self._restore_queue = list(messages)[-Metrics.CHAT_HISTORY_RESTORE:]
        self._restore_index = 0
        self._restore_batch()

    def _restore_batch(self) -> None:
        stop = min(self._restore_index + Metrics.CHAT_RESTORE_BATCH, len(self._restore_queue))
        while self._restore_index < stop:
            msg = self._restore_queue[self._restore_index]
            self._restore_index += 1
            self._append_entry({
                "sender": getattr(msg, "sender", "eman"),
                "text": getattr(msg, "text", ""),
                "language": getattr(msg, "language", "English"),
                "is_online": getattr(msg, "is_online", False),
                "input_source": getattr(msg, "input_source", "typed"),
                "time": "",
                "animate": False,
            }, scroll=False)
        if self._restore_index < len(self._restore_queue):
            QTimer.singleShot(Metrics.CHAT_RESTORE_DELAY_MS, self._restore_batch)
        else:
            self._scroll_to_bottom()

    def set_replay_enabled(self, enabled: bool) -> None:
        self._replay_enabled = enabled
        self._render_entries()

    def _on_anchor_clicked(self, url: QUrl) -> None:
        value = url.toString()
        if value.startswith("eman-replay:"):
            try:
                index = int(value.partition(":")[2])
                text = str(self._entries[index].get("text", ""))
            except (ValueError, IndexError):
                return
            if self._replay_enabled:
                self.replay_requested.emit(text)

    def _show_context_menu(self, position: object) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background:{Colors.SURFACE}; color:{Colors.TEXT}; border:{Metrics.PANEL_BORDER}px solid {Colors.CYAN}; "
            f"border-radius:{Metrics.CONTROL_RADIUS}px; padding:{Metrics.MENU_PADDING}px; }}"
            f"QMenu::item {{ padding:{Metrics.MENU_ITEM_PADDING_Y}px {Metrics.MENU_ITEM_PADDING_X}px; }}"
            f"QMenu::item:selected {{ background:{Colors.SURFACE_ALT}; color:{Colors.CYAN}; }}"
        )
        copy_action = menu.addAction(tr_key("chat.context.copy"))
        select_action = menu.addAction(tr_key("chat.context.select_all"))
        last_action = menu.addAction(tr_key("chat.context.copy_last"))
        chosen = menu.exec(self._browser.mapToGlobal(position))
        if chosen == copy_action:
            self._browser.copy()
        elif chosen == select_action:
            self._browser.selectAll()
        elif chosen == last_action:
            for entry in reversed(self._entries):
                if entry.get("sender") == "eman":
                    from PySide6.QtWidgets import QApplication

                    QApplication.clipboard().setText(str(entry.get("text", "")))
                    break

    def set_reduced_effects(self, reduced: bool) -> None:
        self._reduced_effects = reduced

    def set_listening(self, listening: bool) -> None:
        color = Colors.GREEN if listening else Colors.CYAN
        self._mic_btn.setIcon(svg_icon("mic", color, size=Metrics.CHAT_ACTION_ICON_PX))
        self._mic_btn.setStyleSheet(
            self._action_style() if not listening else
            f"QPushButton {{ color:{Colors.GREEN}; background:{Colors.SURFACE_ALT}; border:{Metrics.PANEL_BORDER}px solid {Colors.GREEN}; border-radius:{Metrics.PILL_RADIUS}px; }}"
        )

    def _make_header_icon_btn(self, icon_name: str, tooltip_key: str, parent: QWidget) -> QPushButton:
        btn = QPushButton(parent)
        btn.setFixedSize(26, 26)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        tip = tr_key(tooltip_key)
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setIcon(svg_icon(icon_name, Colors.MUTED, size=15))
        btn.setIconSize(QSize(15, 15))
        btn.setStyleSheet(self._header_btn_style(False))
        return btn

    @staticmethod
    def _header_btn_style(active: bool) -> str:
        bg = "rgba(0, 225, 238, 0.16)" if active else "transparent"
        border = Colors.CYAN if active else "transparent"
        return (
            f"QPushButton {{ background: {bg}; border: 1px solid {border}; border-radius: 6px; }}"
            f"QPushButton:hover {{ background: rgba(255, 255, 255, 0.08); }}"
            f"QPushButton:pressed {{ background: rgba(0, 225, 238, 0.22); }}"
            f"QPushButton:focus {{ border: 1px solid {Colors.ICE_BLUE}; }}"
        )

    def _sync_empty_state(self) -> None:
        if hasattr(self, "_body_stack"):
            self._body_stack.setCurrentIndex(1 if self._entries else 0)

    def _sync_send_button(self) -> None:
        if not hasattr(self, "_send_btn"):
            return
        if self._is_waiting:
            self._send_btn.setEnabled(True)
            self._send_btn.setToolTip(tr_key("chat.v3.stop_tooltip"))
            self._send_btn.setIcon(svg_icon("x", Colors.RED, size=15))
            self._send_btn.setStyleSheet(
                f"QPushButton {{ background: rgba(255, 77, 91, 0.2); border: 1px solid {Colors.RED}; border-radius: 8px; }}"
                f"QPushButton:hover {{ background: rgba(255, 77, 91, 0.35); }}"
            )
            return
        has_text = bool(self._input.text().strip())
        self._send_btn.setEnabled(has_text)
        self._send_btn.setToolTip(tr_key("chat.send.tooltip"))
        self._send_btn.setIcon(svg_icon("arrow_up", Colors.TEXT if has_text else Colors.CHAT_PLACEHOLDER, size=16))
        bg = Colors.CYAN if has_text else Colors.CHAT_SEND_BG
        self._send_btn.setStyleSheet(
            f"QPushButton {{ background: {bg}; border: none; border-radius: 8px; }}"
            f"QPushButton:hover {{ background: {Colors.TEAL if has_text else Colors.CHAT_SEND_BG}; }}"
            f"QPushButton:disabled {{ background: {Colors.CHAT_SEND_BG}; opacity: 0.5; }}"
        )

    def _on_send_or_stop(self) -> None:
        if self._is_waiting:
            self.cancel_requested.emit()
        else:
            self._on_submit()

    def _on_history_closed(self) -> None:
        self._history_btn.setStyleSheet(self._header_btn_style(False))
        self._history_btn.setIcon(svg_icon("history", Colors.MUTED, size=15))

    def toggle_console(self) -> None:
        self._console_open = not self._console_open
        self._console_btn.setStyleSheet(self._header_btn_style(self._console_open))
        self._console_btn.setIcon(svg_icon("terminal", Colors.CYAN if self._console_open else Colors.MUTED, size=15))
        if self._console_open:
            self._stack.setCurrentWidget(self.console_widget)
            self._input_wrap.setVisible(False)
        else:
            self._stack.setCurrentIndex(self._active_tab)
            self._input_wrap.setVisible(True)
        self.console_toggled.emit(self._console_open)

    def toggle_expand(self) -> None:
        self.set_expanded(not self._expanded)
        self.expand_toggled.emit(self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._expand_btn.setStyleSheet(self._header_btn_style(expanded))
        self._expand_btn.setIcon(svg_icon("expand", Colors.CYAN if expanded else Colors.MUTED, size=15))

    def toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)
        self.collapse_toggled.emit(self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self._tab_bar.setVisible(not collapsed)
        self._stack.setVisible(not collapsed)
        self._input_wrap.setVisible(not collapsed and not self._console_open)
        self._rail.setVisible(collapsed)
        if collapsed:
            self.setMinimumWidth(Metrics.CHAT_RAIL_WIDTH)
            self.setMaximumWidth(Metrics.CHAT_RAIL_WIDTH)
        else:
            self.setMinimumWidth(Metrics.CHAT_PANEL_MIN_WIDTH)
            self.setMaximumWidth(16777215)
            self._has_unread_while_collapsed = False
            self._rail_dot.setVisible(False)

    def handle_escape(self) -> bool:
        """Close popover/console/expanded view first; return True if handled."""
        if self.history_popover.isVisible():
            self.history_popover.close_popover()
            return True
        if self._console_open:
            self.toggle_console()
            return True
        if self._expanded:
            self.toggle_expand()
            return True
        return False

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "history_popover") and self.history_popover.isVisible():
            self.history_popover.setGeometry(10, 48, max(240, self.width() - 20), max(220, self.height() - 108))

    def closeEvent(self, event: object) -> None:  # noqa: N802
        if hasattr(self, "console_widget"):
            self.console_widget.shutdown()
        super().closeEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Thin cyan accent line on top edge near the left (matching reference)
        painter.setPen(QPen(qcolor(Colors.CYAN, 230), 2.0))
        painter.drawLine(QPointF(24.0, 2.0), QPointF(min(96.0, self.width() - 24.0), 2.0))
        painter.end()

    def set_thinking_active(self, active: bool) -> None:
        self._is_waiting = active
        self._sync_send_button()
        self._thinking_line.setVisible(active)
        self._thinking_cancel.setVisible(active)
        if active:
            self._thinking_elapsed = 0
            self._thinking_frame = 0
            self._refresh_thinking_text()
            if not self._reduced_effects:
                self._thinking_timer.start()
        else:
            self._thinking_timer.stop()
            self._thinking_retry.setVisible(False)

    def set_still_thinking(self, visible: bool) -> None:
        self.set_thinking_active(visible)

    def set_thinking_elapsed(self, seconds: int, active: bool, can_recover: bool = False) -> None:
        self._is_waiting = active
        self._sync_send_button()
        if not active:
            self.set_thinking_active(False)
            self._thinking_cancel.setVisible(False)
            self._thinking_retry.setVisible(False)
            return
        self._thinking_elapsed = max(0, seconds)
        self._thinking_line.setVisible(True)
        self._thinking_cancel.setVisible(True)
        self._thinking_retry.setVisible(can_recover)
        self._refresh_thinking_text()
        if not self._reduced_effects and not self._thinking_timer.isActive():
            self._thinking_timer.start()

    def _tick_thinking(self) -> None:
        if not self._thinking_line.isVisible():
            self._thinking_timer.stop()
            return
        self._thinking_frame = (self._thinking_frame + 1) % len(Metrics.THINKING_FRAMES)
        self._refresh_thinking_text()

    def _refresh_thinking_text(self) -> None:
        spinner = Metrics.THINKING_FRAMES[self._thinking_frame]
        text = tr_key("chat.thinking_line", spinner=spinner)
        if self._thinking_elapsed >= Metrics.THINKING_SLOW_HINT_SECONDS:
            text += f" · {tr_key('chat.thinking_elapsed', seconds=self._thinking_elapsed)}"
        self._thinking_line.setText(text)

    def set_tab(self, index: int) -> None:
        self._active_tab = 1 if index else 0
        if self._console_open:
            self._console_open = False
            self._console_btn.setStyleSheet(self._header_btn_style(False))
            self._console_btn.setIcon(svg_icon("terminal", Colors.MUTED, size=15))
            self._input_wrap.setVisible(not self._collapsed)
        self._stack.setCurrentIndex(self._active_tab)
        for current, button in enumerate((self._chat_tab, self._notes_tab)):
            active = current == self._active_tab
            button.setStyleSheet(
                f"QPushButton {{ color:{Colors.CYAN if active else Colors.MUTED}; background:transparent; border:none; "
                f"letter-spacing:1.5px; font-weight:700; padding:0 4px; }}"
                f"QPushButton:hover {{ color:{Colors.CYAN}; }}"
            )

    def clear_messages(self) -> None:
        self._streaming_index = None
        self._stream_start_pos = None
        self._restore_queue.clear()
        self._restore_index = 0
        self._thinking_line.setVisible(False)
        self._thinking_timer.stop()
        self._thinking_cancel.setVisible(False)
        self._thinking_retry.setVisible(False)
        self._entries.clear()
        self._render_entries()
        self._new_output.setVisible(False)

    def _on_scroll_changed(self, value: int) -> None:
        scrollbar = self._browser.verticalScrollBar()
        at_bottom = scrollbar.maximum() - value <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD
        self._new_output.setVisible(bool(self._entries) and not at_bottom)

    def _scroll_to_bottom(self) -> None:
        scrollbar: QScrollBar = self._browser.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        self._new_output.setVisible(False)

    def _on_submit(self) -> None:
        text = self._input.text().strip()
        if not text:
            return
        self._history.append(text)
        self._history_index = len(self._history)
        self._history_draft = ""
        self._input.clear()
        self.send_text.emit(text)

