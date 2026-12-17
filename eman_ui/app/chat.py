"""Chat / History window reproducing the top-right showcase panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from eman_ui.core.mock_backend import MockBackend
from eman_ui.core.settings_store import LANGUAGE_SHORT, SettingsStore
from eman_ui.theme.theme import COLORS
from eman_ui.widgets.chat_bubble import EmanChatBubble, UserChatBubble
from eman_ui.widgets.icon_loader import load_icon, load_pixmap
from eman_ui.widgets.status_chip import StatusChip
from eman_ui.widgets.title_bar import TitleBar


class ChatWindow(QWidget):
    """Chat & History window with grouped sidebar, RTL-aware bubbles, and mic input."""

    replay_requested = Signal(str)

    _INITIAL_GROUPS = [
        ("Aaj", [
            ("Project ka status?", "2:14 PM · Urdu", True),
            ("Gaana bajao", "1:32 PM · English", False),
        ]),
        ("Kal", [
            ("Weather batao", "8:21 PM · English", False),
            ("Shukriya!", "7:50 PM · Urdu", False),
        ]),
    ]

    def __init__(self, store: SettingsStore, backend: MockBackend, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._backend = backend

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Eman — Chat & History")
        self.resize(740, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        shell = QWidget()
        shell.setObjectName("WindowShell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self._status_chip = StatusChip(self._store)
        shell_layout.addWidget(TitleBar(self, "Eman", right_widget=self._status_chip))

        content = QHBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)

        # Left Sidebar: Search + Grouped Conversations
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(235)
        sb_col = QVBoxLayout(sidebar)
        sb_col.setContentsMargins(14, 14, 14, 14)
        sb_col.setSpacing(10)

        search_wrap = QWidget()
        search_wrap.setStyleSheet("background: transparent;")
        sw_layout = QHBoxLayout(search_wrap)
        sw_layout.setContentsMargins(0, 0, 0, 0)
        self._search = QLineEdit()
        self._search.setObjectName("SearchInput")
        self._search.setPlaceholderText("Search...")
        self._search.textChanged.connect(self._filter_history)

        search_icon = QLabel(self._search)
        search_icon.setPixmap(load_pixmap("search", color=COLORS.TEXT_MUTED, size=15))
        search_icon.setGeometry(10, 11, 16, 16)
        search_icon.setStyleSheet("background: transparent;")
        sw_layout.addWidget(self._search)
        sb_col.addWidget(search_wrap)

        self._history_list = QListWidget()
        self._history_list.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; outline: none; }}"
            f"QListWidget::item {{ border-radius: 10px; padding: 6px; margin-bottom: 4px; }}"
            f"QListWidget::item:selected {{ background-color: {COLORS.SURFACE}; }}"
            f"QListWidget::item:hover:!selected {{ background-color: {COLORS.SURFACE_ALT}; }}"
        )
        self._populate_history()
        sb_col.addWidget(self._history_list, stretch=1)
        content.addWidget(sidebar)

        # Right side: Chat Bubbles + Bottom Input
        right = QWidget()
        right.setStyleSheet("background: transparent;")
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(20, 16, 20, 16)
        right_col.setSpacing(14)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        self._feed = QWidget()
        self._feed.setStyleSheet("background: transparent;")
        self._feed_layout = QVBoxLayout(self._feed)
        self._feed_layout.setContentsMargins(0, 0, 4, 0)
        self._feed_layout.setSpacing(14)
        self._feed_layout.addStretch()
        self._scroll.setWidget(self._feed)
        right_col.addWidget(self._scroll, stretch=1)

        # Seed showcase bubbles
        self.add_user_message("Project ka status batao", "(Urdu · Online)", "2:14 PM")
        self.add_eman_message("Project abhi 70% mukammal hai.", "(Urdu · Online)", "2:14 PM")

        # Bottom input row
        input_bar = QFrame()
        input_bar.setObjectName("SurfaceCard")
        in_row = QHBoxLayout(input_bar)
        in_row.setContentsMargins(6, 4, 6, 4)
        in_row.setSpacing(8)

        self._input = QLineEdit()
        self._input.setObjectName("ChatInput")
        self._input.setPlaceholderText("Yahan likhen... ya mic dabayen")
        self._input.setStyleSheet("border: none; background: transparent; padding: 8px 10px;")
        self._input.returnPressed.connect(self._send_text)

        self._mic_btn = QPushButton()
        self._mic_btn.setFixedSize(40, 40)
        self._mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mic_btn.setToolTip("Voice input")
        self._mic_btn.setIcon(load_icon("mic", color=COLORS.TEXT_DARK, size=18))
        self._mic_btn.setStyleSheet(
            f"QPushButton {{ background-color: {COLORS.LISTENING_TEAL}; border: none; border-radius: 20px; }}"
            f"QPushButton:hover {{ background-color: #5EEAD4; }}"
        )
        self._mic_btn.clicked.connect(lambda: self._backend.cycle_demo_state())

        in_row.addWidget(self._input, stretch=1)
        in_row.addWidget(self._mic_btn)
        right_col.addWidget(input_bar)

        content.addWidget(right, stretch=1)
        shell_layout.addLayout(content, stretch=1)
        root.addWidget(shell)

        self._backend.reply.connect(self._on_backend_reply)

    def _populate_history(self) -> None:
        for group_name, items in self._INITIAL_GROUPS:
            hdr_item = QListWidgetItem(group_name)
            hdr_item.setFlags(Qt.ItemFlag.NoItemFlags)
            hdr_item.setForeground(Qt.GlobalColor.gray)
            self._history_list.addItem(hdr_item)
            for title, sub, active in items:
                it = QListWidgetItem(f"{title}\n{sub}")
                it.setData(Qt.ItemDataRole.UserRole, f"{title} {sub}")
                self._history_list.addItem(it)
                if active:
                    self._history_list.setCurrentItem(it)

    def _filter_history(self, query: str) -> None:
        q = query.strip().lower()
        for i in range(self._history_list.count()):
            it = self._history_list.item(i)
            data = it.data(Qt.ItemDataRole.UserRole)
            if data is None:
                continue
            it.setHidden(bool(q) and q not in str(data).lower())

    def _send_text(self) -> None:
        txt = self._input.text().strip()
        if not txt:
            return
        self._input.clear()
        lang_name = LANGUAGE_SHORT.get(self._store.language, "Urdu")
        meta = f"({lang_name} · {self._store.mode})"
        self.add_user_message(txt, meta, "Now")
        self._backend.send_user_message(txt)

    def _on_backend_reply(self, text: str) -> None:
        if not self.isVisible():
            return
        lang_name = LANGUAGE_SHORT.get(self._store.language, "Urdu")
        meta = f"({lang_name} · {self._store.mode})"
        self.add_eman_message(text, meta, "Now")

    def add_user_message(self, text: str, meta: str, time_str: str) -> None:
        idx = max(0, self._feed_layout.count() - 1)
        self._feed_layout.insertWidget(idx, UserChatBubble(text, meta, time_str))

    def add_eman_message(self, text: str, meta: str, time_str: str) -> None:
        idx = max(0, self._feed_layout.count() - 1)
        bubble = EmanChatBubble(text, meta, time_str)
        bubble.replay_requested.connect(self.replay_requested.emit)
        self._feed_layout.insertWidget(idx, bubble)
