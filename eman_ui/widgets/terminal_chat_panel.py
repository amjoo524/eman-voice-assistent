"""Terminal-style rich text Chat/Notes panel with the legacy ChatPanel API."""

from __future__ import annotations

import html
import re
import unicodedata
from collections import deque
from datetime import datetime
from typing import Iterable

from PySide6.QtCore import QEvent, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut, QTextCursor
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
from theme.theme import Colors, Fonts, Metrics, hud_font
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

    _LTR_RUN = re.compile(r"[A-Za-z0-9]+(?:[.,:%/-][A-Za-z0-9]+)*%?")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, chamfered=True, rounded=False)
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

        root = QVBoxLayout(self)
        root.setContentsMargins(Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET, Metrics.CHAT_PANEL_INSET)
        root.setSpacing(0)

        tab_bar = QWidget(self)
        tab_bar.setFixedHeight(Metrics.CHAT_TAB_HEIGHT)
        tab_layout = QHBoxLayout(tab_bar)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.setSpacing(Metrics.CHAT_TAB_GAP)
        self._chat_tab = self._make_tab("tab.chat", "chat", tab_bar)
        self._notes_tab = self._make_tab("tab.notes", "note", tab_bar)
        tab_layout.addWidget(self._chat_tab, stretch=1)
        tab_layout.addWidget(self._notes_tab, stretch=1)
        root.addWidget(tab_bar)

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
            f"QScrollBar:vertical {{ background: {Colors.BG_DARK}; width: {Metrics.SCROLLBAR_WIDTH}px; margin: 0; }}"
            f"QScrollBar::handle:vertical {{ background: {Colors.BORDER_DIM}; min-height: {Metrics.SCROLLBAR_MIN_HANDLE}px; border-radius: {Metrics.SCROLLBAR_RADIUS}px; }}"
            f"QScrollBar::handle:vertical:hover {{ background: {Colors.CYAN}; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}"
        )
        page_layout.addWidget(self._browser, stretch=1)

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
        self._thinking_cancel = QPushButton(tr_key("brain.cancel"), thinking_row)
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
            f"background: {Colors.SURFACE}; color: {Colors.TEXT}; font-family: '{Fonts.MONO}'; "
            f"font-size: {Metrics.CHAT_DEFAULT_PX}px; border: none;"
        )
        self._stack.addWidget(self.notes_panel)
        root.addWidget(self._stack, stretch=1)

        input_row = QWidget(self)
        input_row.setFixedHeight(Metrics.CHAT_INPUT_HEIGHT)
        input_row.setObjectName("chatInputRow")
        input_row.setStyleSheet(
            f"QWidget#chatInputRow {{ background: {Colors.SURFACE}; border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN}; "
            f"border-radius: {Metrics.PILL_RADIUS}px; }}"
        )
        input_layout = QHBoxLayout(input_row)
        input_layout.setContentsMargins(Metrics.CHAT_INPUT_PADDING_X, 0, Metrics.CHAT_INPUT_PADDING_X, 0)
        input_layout.setSpacing(Metrics.CHAT_INPUT_GAP)
        prompt = QLabel(tr_key("chat.input.prompt"), input_row)
        prompt.setFont(hud_font(Metrics.CHAT_INPUT_FONT_PX))
        prompt.setStyleSheet(f"color: {Colors.CYAN}; border: none;")
        input_layout.addWidget(prompt)
        self._input = QLineEdit(input_row)
        self._input.setFont(hud_font(self._font_px))
        self._input.setPlaceholderText(tr_key("chat.input.placeholder"))
        self._input.setStyleSheet(
            f"QLineEdit {{ color: {Colors.TEXT}; background: transparent; border: none; selection-background-color: {Colors.GLOW}; }}"
        )
        self._input.returnPressed.connect(self._on_submit)
        self._input.installEventFilter(self)
        input_layout.addWidget(self._input, stretch=1)
        self._mic_btn = QPushButton(input_row)
        self._mic_btn.setFixedSize(Metrics.CHAT_ACTION_BUTTON_SIZE, Metrics.CHAT_ACTION_BUTTON_SIZE)
        self._mic_btn.setToolTip(tr_key("perm.mic.title"))
        self._mic_btn.setIcon(svg_icon("mic", Colors.CYAN, size=Metrics.CHAT_ACTION_ICON_PX))
        self._mic_btn.setIconSize(self._mic_btn.size() * Metrics.CHAT_ICON_SCALE)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setStyleSheet(self._action_style())
        self._mic_btn.clicked.connect(self.mic_tapped.emit)
        input_layout.addWidget(self._mic_btn)
        self._send_btn = QPushButton(input_row)
        self._send_btn.setFixedSize(Metrics.CHAT_ACTION_BUTTON_SIZE, Metrics.CHAT_ACTION_BUTTON_SIZE)
        self._send_btn.setToolTip(tr_key("chat.send.tooltip"))
        self._send_btn.setIcon(svg_icon("send", Colors.CYAN, size=Metrics.CHAT_ACTION_ICON_PX))
        self._send_btn.setIconSize(self._send_btn.size() * Metrics.CHAT_ICON_SCALE)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setStyleSheet(self._action_style())
        self._send_btn.clicked.connect(self._on_submit)
        input_layout.addWidget(self._send_btn)
        root.addWidget(input_row)

        self._browser.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)
        self._install_shortcuts()
        self.set_tab(0)
        self.add_message("user", "How far along is the project?", "English", True, animate=False)
        self.add_message("eman", "The project is 70% complete.", "English", True, animate=False, source="mock")

    def _make_tab(self, key: str, icon_name: str, parent: QWidget) -> QPushButton:
        button = QPushButton(tr_key(key), parent)
        button.setIcon(svg_icon(icon_name, Colors.MUTED, size=Metrics.CHAT_TAB_ICON_PX))
        button.setFont(hud_font(Metrics.CHAT_TAB_FONT_PX))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(Metrics.CHAT_TAB_HEIGHT)
        button.setStyleSheet(
            f"QPushButton {{ color: {Colors.MUTED}; background: transparent; border: none; "
            f"border-bottom: {Metrics.CHAT_TAB_IDLE_BORDER}px solid {Colors.BORDER_DIM}; }}"
            f"QPushButton:hover {{ color: {Colors.TEXT}; }}"
            f"QPushButton:focus {{ border-bottom: {Metrics.CHAT_TAB_ACTIVE_BORDER}px solid {Colors.CYAN}; }}"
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
        parts: list[str] = []
        last = 0
        for match in cls._LTR_RUN.finditer(text):
            parts.append(html.escape(text[last:match.start()]).replace("\n", "<br/>"))
            parts.append(f'<span dir="ltr">{html.escape(match.group(0))}</span>')
            last = match.end()
        parts.append(html.escape(text[last:]).replace("\n", "<br/>"))
        return "".join(parts)

    def _render_entry(self, entry: dict[str, object], index: int) -> str:
        sender = str(entry.get("sender", "eman"))
        text = str(entry.get("text", ""))
        language = str(entry.get("language", "English"))
        rtl = self._rtl(text)
        text_html = self._mixed_html(text)
        body_color = Colors.RED if bool(entry.get("is_error", False)) else Colors.TEXT
        if sender == "user":
            prefix = f'<span style="color:{Colors.GREEN};font-weight:700">{tr_key("chat.user_prefix")}</span>'
            source = tr_key("chat.meta.voice" if entry.get("input_source") == "voice" else "chat.meta.typed")
            meta = f'{tr_key("chat.meta.prefix")}{html.escape(source)} · {html.escape(language)} · {html.escape(str(entry.get("time", "")))}'
        elif sender in {"system", "notes"}:
            prefix = f'<span style="color:{Colors.MUTED}">{tr_key("chat.system_prefix")}</span>'
            meta = ""
        elif bool(entry.get("is_error", False)):
            prefix = f'<span style="color:{Colors.RED};font-weight:700">{tr_key("chat.error_prefix")}</span>'
            meta = ""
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
                meta += f' · <a href="eman-replay:{index}" style="color:{Colors.CYAN}">[replay]</a>'
            meta = f'{tr_key("chat.meta.prefix")}{meta}' if meta_text else ""

        if sender == "user" and not rtl or sender == "eman" and not rtl:
            lead = f"{prefix} &nbsp; <span style=\"color:{body_color}\">{text_html}</span>"
            block = f'<p dir="ltr" style="margin:{Metrics.CHAT_BLOCK_GAP_PX}px 0 {Metrics.CHAT_LINE_GAP_PX}px 0;line-height:{Metrics.CHAT_LINE_HEIGHT};">{lead}'
        else:
            block = f'<p dir="ltr" style="margin:{Metrics.CHAT_BLOCK_GAP_PX}px 0 {Metrics.CHAT_LINE_GAP_PX}px 0;line-height:{Metrics.CHAT_LINE_HEIGHT};">{prefix}'
            font_family = Fonts.URDU if rtl else (Fonts.HINDI if any("\u0900" <= char <= "\u097F" for char in text) else Fonts.MONO)
            block += f'<br/><span dir="{ "rtl" if rtl else "ltr" }" style="display:block;width:100%;text-align:{ "right" if rtl else "left" };direction:{ "rtl" if rtl else "ltr" };font-family:&quot;{font_family}&quot;;color:{body_color}">{text_html}</span>'
        if meta:
            block += f'<br/><span style="color:{Colors.MUTED};font-size:{Metrics.META_PX}px">{meta}</span>'
        return block + "</p>"

    def _append_entry(self, entry: dict[str, object], *, scroll: bool = True) -> None:
        scrollbar = self._browser.verticalScrollBar()
        was_at_bottom = scrollbar.maximum() - scrollbar.value() <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD
        self._entries.append(entry)
        if len(self._entries) > Metrics.CHAT_HISTORY_LIVE:
            self._entries = self._entries[-Metrics.CHAT_HISTORY_LIVE:]
            self._render_entries()
        else:
            cursor = self._browser.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            if not self._browser.document().isEmpty():
                cursor.insertBlock()
            cursor.insertHtml(self._render_entry(entry, len(self._entries) - 1))
            self._browser.setTextCursor(cursor)
        if scroll and was_at_bottom:
            QTimer.singleShot(0, self._scroll_to_bottom)
        elif scroll:
            self._new_output.setVisible(True)

    def _render_entries(self) -> None:
        html_doc = "".join(self._render_entry(entry, index) for index, entry in enumerate(self._entries))
        self._browser.setHtml(html_doc)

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

    def append_streaming_chunk(self, chunk: str) -> None:
        """Append an incremental text chunk to the active streaming entry."""
        if self._streaming_index is None or not chunk:
            return
        if self._streaming_index >= len(self._entries):
            self._streaming_index = None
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
        scrollbar = self._browser.verticalScrollBar()
        was_at_bottom = scrollbar.maximum() - scrollbar.value() <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD
        self._render_entries()
        if was_at_bottom:
            QTimer.singleShot(0, self._scroll_to_bottom)
        else:
            self._new_output.setVisible(True)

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
            self.add_message(
                sender, text, language, is_online,
                source=source, seconds=seconds, replay_enabled=replay_enabled,
            )
            return
        self._thinking_line.setVisible(False)
        self._thinking_timer.stop()
        entry = self._entries[self._streaming_index]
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
        scrollbar = self._browser.verticalScrollBar()
        was_at_bottom = scrollbar.maximum() - scrollbar.value() <= Metrics.CHAT_SCROLL_BOTTOM_THRESHOLD
        self._render_entries()
        if was_at_bottom:
            QTimer.singleShot(0, self._scroll_to_bottom)
        else:
            self._new_output.setVisible(True)

    def discard_streaming_message(self) -> None:
        """Remove an incomplete streaming entry (e.g. on cancel or error)."""
        if self._streaming_index is None:
            return
        idx = self._streaming_index
        self._streaming_index = None
        if 0 <= idx < len(self._entries):
            self._entries.pop(idx)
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

    def set_thinking_active(self, active: bool) -> None:
        self._thinking_line.setVisible(active)
        if active:
            self._thinking_elapsed = 0
            self._thinking_frame = 0
            self._refresh_thinking_text()
            if not self._reduced_effects:
                self._thinking_timer.start()
        else:
            self._thinking_timer.stop()
            self._thinking_cancel.setVisible(False)
            self._thinking_retry.setVisible(False)

    def set_still_thinking(self, visible: bool) -> None:
        self.set_thinking_active(visible)

    def set_thinking_elapsed(self, seconds: int, active: bool, can_recover: bool = False) -> None:
        if not active:
            self.set_thinking_active(False)
            self._thinking_cancel.setVisible(False)
            self._thinking_retry.setVisible(False)
            return
        self._thinking_elapsed = max(0, seconds)
        self._thinking_line.setVisible(True)
        self._thinking_cancel.setVisible(can_recover)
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
        self._stack.setCurrentIndex(self._active_tab)
        for current, button in enumerate((self._chat_tab, self._notes_tab)):
            active = current == self._active_tab
            button.setStyleSheet(
                f"QPushButton {{ color:{Colors.CYAN if active else Colors.MUTED}; background:transparent; border:none; "
                f"border-bottom:{Metrics.CHAT_TAB_ACTIVE_BORDER if active else Metrics.CHAT_TAB_IDLE_BORDER}px solid {Colors.CYAN if active else Colors.BORDER_DIM}; }}"
                f"QPushButton:hover {{ color:{Colors.CYAN}; }}"
            )
            button.setIcon(svg_icon("chat" if current == 0 else "note", Colors.CYAN if active else Colors.MUTED, size=Metrics.CHAT_TAB_ICON_PX))

    def clear_messages(self) -> None:
        self._entries.clear()
        self._browser.clear()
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

