"""In-panel Chat History popover with search, Today/Yesterday/Earlier grouping, rename, and inline delete."""

from __future__ import annotations

import datetime as dt
from typing import Iterable

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.session_store import ChatSession
from core.strings_en import tr_key
from theme.theme import Colors, hud_font
from widgets.icons import svg_icon


class ChatHistoryPopover(QFrame):
    """Overlay popover inside ChatPanel for searching, opening, renaming, and deleting sessions."""

    session_selected = Signal(str)
    session_renamed = Signal(str, str)
    session_deleted = Signal(str)
    search_changed = Signal(str)
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chatHistoryPopover")
        self.setStyleSheet(
            f"QFrame#chatHistoryPopover {{ background: {Colors.CHAT_HEADER}; "
            f"border: 1px solid {Colors.BORDER_DIM}; border-radius: 12px; }}"
        )
        self._active_id = ""
        self._sessions: list[ChatSession] = []
        self._pending_delete_id: str | None = None
        self._pending_rename_id: str | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Top row: Search box + Close
        top = QHBoxLayout()
        top.setSpacing(6)
        search_wrap = QWidget(self)
        search_wrap.setStyleSheet(
            f"background: {Colors.CHAT_INPUT_BG}; border: 1px solid {Colors.CHAT_INPUT_BORDER}; border-radius: 8px;"
        )
        sw_layout = QHBoxLayout(search_wrap)
        sw_layout.setContentsMargins(8, 4, 8, 4)
        sw_layout.setSpacing(6)
        s_icon = QLabel(search_wrap)
        s_icon.setPixmap(svg_icon("search", Colors.CHAT_PLACEHOLDER, size=14).pixmap(14, 14))
        sw_layout.addWidget(s_icon)
        self._search = QLineEdit(search_wrap)
        self._search.setFont(hud_font(12))
        self._search.setPlaceholderText(tr_key("chat.v3.history_search"))
        self._search.setStyleSheet(f"QLineEdit {{ color: {Colors.TEXT}; background: transparent; border: none; }}")
        self._search.textChanged.connect(self.search_changed.emit)
        self._search.installEventFilter(self)
        sw_layout.addWidget(self._search, stretch=1)
        top.addWidget(search_wrap, stretch=1)

        close_btn = QPushButton(self)
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setIcon(svg_icon("x", Colors.MUTED, size=15))
        close_btn.setAccessibleName(tr_key("nav.close"))
        close_btn.setStyleSheet("QPushButton { background: transparent; border: none; } QPushButton:hover { background: rgba(255,255,255,0.08); border-radius: 6px; }")
        close_btn.clicked.connect(self.close_popover)
        top.addWidget(close_btn)
        root.addLayout(top)

        # Inline rename bar (shown on F2 or double-click)
        self._rename_bar = QWidget(self)
        self._rename_bar.setVisible(False)
        ren_layout = QHBoxLayout(self._rename_bar)
        ren_layout.setContentsMargins(0, 0, 0, 0)
        ren_layout.setSpacing(6)
        self._rename_input = QLineEdit(self._rename_bar)
        self._rename_input.setFont(hud_font(12))
        self._rename_input.setStyleSheet(
            f"QLineEdit {{ color: {Colors.TEXT}; background: {Colors.CHAT_INPUT_BG}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 6px; padding: 4px 8px; }}"
        )
        self._rename_input.returnPressed.connect(self._commit_rename)
        ren_layout.addWidget(self._rename_input, stretch=1)
        ren_ok = QPushButton("OK", self._rename_bar)
        ren_ok.setFixedHeight(26)
        ren_ok.clicked.connect(self._commit_rename)
        ren_layout.addWidget(ren_ok)
        root.addWidget(self._rename_bar)

        # Inline delete confirmation bar
        self._confirm_bar = QWidget(self)
        self._confirm_bar.setVisible(False)
        self._confirm_bar.setStyleSheet(
            f"background: rgba(255, 77, 91, 0.14); border: 1px solid {Colors.RED}; border-radius: 8px;"
        )
        cb_layout = QHBoxLayout(self._confirm_bar)
        cb_layout.setContentsMargins(8, 6, 8, 6)
        cb_layout.setSpacing(6)
        self._confirm_lbl = QLabel(tr_key("chat.v3.delete_confirm"), self._confirm_bar)
        self._confirm_lbl.setFont(hud_font(12))
        self._confirm_lbl.setStyleSheet(f"color: {Colors.TEXT}; border: none; background: transparent;")
        cb_layout.addWidget(self._confirm_lbl, stretch=1)
        self._yes_btn = QPushButton(tr_key("chat.v3.yes"), self._confirm_bar)
        self._yes_btn.setFixedHeight(24)
        self._yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._yes_btn.setStyleSheet(
            f"QPushButton {{ color: {Colors.TEXT}; background: {Colors.RED}; border: none; border-radius: 5px; padding: 0 10px; }}"
        )
        self._yes_btn.clicked.connect(self._confirm_delete)
        cb_layout.addWidget(self._yes_btn)
        self._no_btn = QPushButton(tr_key("chat.v3.no"), self._confirm_bar)
        self._no_btn.setFixedHeight(24)
        self._no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._no_btn.setStyleSheet(
            f"QPushButton {{ color: {Colors.TEXT}; background: {Colors.CHAT_INPUT_BG}; border: none; border-radius: 5px; padding: 0 10px; }}"
        )
        self._no_btn.clicked.connect(self._cancel_delete)
        cb_layout.addWidget(self._no_btn)
        root.addWidget(self._confirm_bar)

        # Grouped session list
        self._list = QListWidget(self)
        self._list.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; color: {Colors.TEXT}; outline: none; }}"
            f"QListWidget::item {{ border-radius: 6px; padding: 4px; margin: 1px 0; }}"
            f"QListWidget::item:selected {{ background: rgba(0, 225, 238, 0.16); }}"
            f"QListWidget::item:hover {{ background: rgba(255, 255, 255, 0.06); }}"
        )
        self._list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self._list.installEventFilter(self)
        root.addWidget(self._list, stretch=1)

        self.hide()

    def open_popover(self, sessions: Iterable[ChatSession], active_id: str) -> None:
        self._active_id = active_id
        self._pending_delete_id = None
        self._pending_rename_id = None
        self._confirm_bar.setVisible(False)
        self._rename_bar.setVisible(False)
        self._search.clear()
        self.set_sessions(sessions, active_id)
        self.show()
        self.raise_()
        self._search.setFocus()

    def close_popover(self) -> None:
        self._confirm_bar.setVisible(False)
        self._rename_bar.setVisible(False)
        self.hide()
        self.closed.emit()

    @staticmethod
    def _group_label(iso_str: str, today: dt.date) -> str:
        try:
            d = dt.datetime.fromisoformat(iso_str).date()
        except ValueError:
            return tr_key("chat.v3.group_earlier")
        if d == today:
            return tr_key("chat.v3.group_today")
        if d == today - dt.timedelta(days=1):
            return tr_key("chat.v3.group_yesterday")
        return tr_key("chat.v3.group_earlier")

    @staticmethod
    def _short_time(iso_str: str) -> str:
        try:
            return dt.datetime.fromisoformat(iso_str).strftime("%H:%M")
        except ValueError:
            return ""

    def set_sessions(self, sessions: Iterable[ChatSession], active_id: str) -> None:
        self._active_id = active_id
        self._sessions = list(sessions)
        self._list.clear()
        today = dt.date.today()
        last_group = ""

        for sess in self._sessions:
            grp = self._group_label(sess.updated_at, today)
            if grp != last_group:
                last_group = grp
                hdr = QListWidgetItem(grp.upper())
                hdr.setFlags(Qt.ItemFlag.NoItemFlags)
                hdr.setForeground(Qt.GlobalColor.gray)
                hdr.setFont(hud_font(10))
                self._list.addItem(hdr)

            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, sess.id)
            item.setSizeHint(QSize(0, 46))
            self._list.addItem(item)

            row = QWidget(self._list)
            hl = QHBoxLayout(row)
            hl.setContentsMargins(8, 4, 6, 4)
            hl.setSpacing(6)
            col = QVBoxLayout()
            col.setSpacing(1)
            is_active = sess.id == active_id
            title_lbl = QLabel(sess.title, row)
            title_lbl.setFont(hud_font(12))
            title_lbl.setStyleSheet(
                f"color: {Colors.CYAN if is_active else Colors.TEXT}; font-weight: {'700' if is_active else '400'}; background: transparent;"
            )
            sub_lbl = QLabel(f"{self._short_time(sess.updated_at)} · {len(sess.messages)} msgs", row)
            sub_lbl.setFont(hud_font(10))
            sub_lbl.setStyleSheet(f"color: {Colors.CHAT_PLACEHOLDER}; background: transparent;")
            col.addWidget(title_lbl)
            col.addWidget(sub_lbl)
            hl.addLayout(col, stretch=1)

            del_btn = QPushButton(row)
            del_btn.setFixedSize(24, 24)
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setIcon(svg_icon("trash", Colors.MUTED, size=13))
            del_btn.setToolTip("Delete")
            del_btn.setStyleSheet("QPushButton { background: transparent; border: none; } QPushButton:hover { background: rgba(255,77,91,0.2); border-radius: 5px; }")
            del_btn.clicked.connect(lambda _c=False, sid=sess.id: self._request_delete(sid))
            hl.addWidget(del_btn)
            self._list.setItemWidget(item, row)

            if is_active:
                self._list.setCurrentItem(item)

    def _current_session_id(self) -> str:
        item = self._list.currentItem()
        if item is None:
            return ""
        return str(item.data(Qt.ItemDataRole.UserRole) or "")

    def _request_delete(self, session_id: str) -> None:
        if not session_id:
            return
        self._pending_delete_id = session_id
        self._confirm_bar.setVisible(True)

    def _confirm_delete(self) -> None:
        sid = self._pending_delete_id
        self._pending_delete_id = None
        self._confirm_bar.setVisible(False)
        if sid:
            self.session_deleted.emit(sid)

    def _cancel_delete(self) -> None:
        self._pending_delete_id = None
        self._confirm_bar.setVisible(False)

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        sid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if sid:
            self._start_rename(sid)

    def _start_rename(self, session_id: str) -> None:
        sess = next((s for s in self._sessions if s.id == session_id), None)
        if sess is None:
            return
        self._pending_rename_id = session_id
        self._rename_input.setText(sess.title)
        self._rename_bar.setVisible(True)
        self._rename_input.setFocus()
        self._rename_input.selectAll()

    def _commit_rename(self) -> None:
        sid = self._pending_rename_id
        new_title = self._rename_input.text().strip()
        self._pending_rename_id = None
        self._rename_bar.setVisible(False)
        if sid and new_title:
            self.session_renamed.emit(sid, new_title)

    def eventFilter(self, watched: object, event: object) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close_popover()
                return True
            if watched is self._search and key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._list.setFocus()
                return True
            if watched is self._list:
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    sid = self._current_session_id()
                    if sid:
                        self.session_selected.emit(sid)
                        self.close_popover()
                    return True
                if key == Qt.Key.Key_Delete:
                    sid = self._current_session_id()
                    if sid:
                        self._request_delete(sid)
                    return True
                if key == Qt.Key.Key_F2:
                    sid = self._current_session_id()
                    if sid:
                        self._start_rename(sid)
                    return True
        return super().eventFilter(watched, event)
