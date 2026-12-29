"""In-window Memory & Searchable Chat History overlay panel."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.chat_store import ChatStore
from core.memory_store import MemoryStore
from core.settings_store import SettingsStore
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.icons import svg_icon, svg_pixmap
from widgets.toggle import ToggleSwitch


class _MemoryCard(QWidget):
    """Chamfered cyan-bordered container for MemoryPanel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(Metrics.SETTINGS_CARD_WIDTH, Metrics.SETTINGS_CARD_HEIGHT)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        painter.fillPath(path, qcolor(Colors.SURFACE, 245))
        painter.setPen(QPen(qcolor(Colors.CYAN, 65), 4.5))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 225), 1.6))
        painter.drawPath(path)
        painter.end()


class MemoryPanel(QWidget):
    """Overlay for viewing/editing/deleting saved memories, privacy toggle, and searching chat history."""

    closed = Signal()

    def __init__(
        self,
        store: SettingsStore,
        memory_store: MemoryStore,
        chat_store: ChatStore,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._memory_store = memory_store
        self._chat_store = chat_store
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._card = _MemoryCard(self)
        outer.addWidget(self._card)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(24, 18, 22, 22)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)
        ico = QLabel(self._card)
        ico.setPixmap(svg_pixmap("brain", Colors.CYAN, size=22))
        header.addWidget(ico)

        title = QLabel("Memory & History", self._card)
        title.setFont(app_font(Metrics.DIALOG_TITLE_PX, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {Colors.CYAN};")
        header.addWidget(title)
        header.addStretch(1)

        close_btn = QPushButton(self._card)
        close_btn.setFixedSize(Metrics.SETTINGS_CLOSE_BUTTON_SIZE, Metrics.SETTINGS_CLOSE_BUTTON_SIZE)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setIcon(svg_icon("close", Colors.CYAN, size=18))
        close_btn.setIconSize(QSize(18, 18))
        close_btn.setStyleSheet("QPushButton { border: none; background: transparent; }")
        close_btn.clicked.connect(self.close_panel)
        header.addWidget(close_btn)
        layout.addLayout(header)

        # Privacy toggle + Tab switcher
        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        self._privacy_toggle = ToggleSwitch(self._store.memory_enabled, self._card)
        self._privacy_toggle.toggled_changed.connect(self._store.set_memory_enabled)
        top_row.addWidget(self._privacy_toggle)
        priv_lbl = QLabel("Save & use personal memories", self._card)
        priv_lbl.setFont(app_font(Metrics.SETTINGS_CONTROL_PX))
        priv_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        top_row.addWidget(priv_lbl, stretch=1)

        self._tab_mem_btn = QPushButton("Saved Memories", self._card)
        self._tab_hist_btn = QPushButton("Search Chats", self._card)
        for idx, btn in enumerate((self._tab_mem_btn, self._tab_hist_btn)):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(app_font(Metrics.META_PX, QFont.Weight.DemiBold))
            btn.setStyleSheet(self._btn_qss())
            btn.clicked.connect(lambda _c=False, i=idx: self._set_tab(i))
            top_row.addWidget(btn)
        layout.addLayout(top_row)

        self._stack = QStackedWidget(self._card)
        layout.addWidget(self._stack, stretch=1)

        # Page 0: Memories CRUD
        mem_page = QWidget(self._card)
        mem_layout = QVBoxLayout(mem_page)
        mem_layout.setContentsMargins(0, 0, 0, 0)
        mem_layout.setSpacing(8)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self._kind_combo = QComboBox(mem_page)
        self._kind_combo.addItems(["note", "fact", "preference", "task"])
        self._kind_combo.setStyleSheet(
            f"background: {Colors.BG_DARK}; color: {Colors.TEXT}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 6px; padding: 4px 8px;"
        )
        add_row.addWidget(self._kind_combo)
        self._mem_input = QLineEdit(mem_page)
        self._mem_input.setPlaceholderText("Add a fact, preference, or note (or search below)...")
        self._mem_input.setStyleSheet(
            f"background: {Colors.BG_DARK}; color: {Colors.TEXT}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 6px; padding: 6px 10px;"
        )
        self._mem_input.returnPressed.connect(self._on_add_memory)
        add_row.addWidget(self._mem_input, stretch=1)
        add_btn = QPushButton("Save", mem_page)
        add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        add_btn.setStyleSheet(self._btn_qss())
        add_btn.clicked.connect(self._on_add_memory)
        add_row.addWidget(add_btn)
        mem_layout.addLayout(add_row)

        self._mem_search = QLineEdit(mem_page)
        self._mem_search.setPlaceholderText("Filter saved memories...")
        self._mem_search.setStyleSheet(
            f"background: {Colors.BG_DARK}; color: {Colors.TEXT}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 6px; padding: 5px 10px;"
        )
        self._mem_search.textChanged.connect(self.refresh_memories)
        mem_layout.addWidget(self._mem_search)

        self._mem_list = QListWidget(mem_page)
        self._mem_list.setStyleSheet(
            f"QListWidget {{ background: {Colors.BG_DARK}; color: {Colors.TEXT}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 8px; padding: 4px; }}"
            f"QListWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {Colors.BORDER_DIM}; }}"
            f"QListWidget::item:selected {{ background: {Colors.CYAN_SELECTION}; color: {Colors.CYAN}; }}"
        )
        mem_layout.addWidget(self._mem_list, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        edit_btn = QPushButton("Edit Selected", mem_page)
        del_btn = QPushButton("Delete Selected", mem_page)
        clear_btn = QPushButton("Clear All", mem_page)
        for b, fn in ((edit_btn, self._on_edit_selected), (del_btn, self._on_delete_selected), (clear_btn, self._on_clear_all)):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(self._btn_qss())
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        mem_layout.addLayout(btn_row)
        self._stack.addWidget(mem_page)

        # Page 1: Searchable Chat History
        hist_page = QWidget(self._card)
        hist_layout = QVBoxLayout(hist_page)
        hist_layout.setContentsMargins(0, 0, 0, 0)
        hist_layout.setSpacing(8)
        self._hist_search = QLineEdit(hist_page)
        self._hist_search.setPlaceholderText("Search past conversations...")
        self._hist_search.setStyleSheet(
            f"background: {Colors.BG_DARK}; color: {Colors.TEXT}; border: 1px solid {Colors.BORDER_DIM}; border-radius: 6px; padding: 6px 10px;"
        )
        self._hist_search.textChanged.connect(self.refresh_history)
        hist_layout.addWidget(self._hist_search)

        self._hist_list = QListWidget(hist_page)
        self._hist_list.setStyleSheet(self._mem_list.styleSheet())
        hist_layout.addWidget(self._hist_list, stretch=1)
        self._stack.addWidget(hist_page)

        self._set_tab(0)

    @staticmethod
    def _btn_qss() -> str:
        return (
            f"QPushButton {{ background: {Colors.BG_DARK}; color: {Colors.CYAN}; "
            f"border: 1px solid {Colors.CYAN}; border-radius: 6px; padding: 5px 12px; }}"
            f"QPushButton:hover {{ background: {Colors.CYAN_SELECTION}; }}"
        )

    def _set_tab(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        if index == 0:
            self.refresh_memories()
        else:
            self.refresh_history()

    def open_panel(self) -> None:
        if self.parentWidget():
            self.setGeometry(self.parentWidget().rect())
        self._privacy_toggle.setChecked(self._store.memory_enabled)
        self.refresh_memories()
        self.refresh_history()
        self.show()
        self.raise_()
        self._mem_input.setFocus()

    def close_panel(self) -> None:
        self.hide()
        self.closed.emit()

    def refresh_memories(self) -> None:
        self._mem_list.clear()
        for item in self._memory_store.list_memories(query=self._mem_search.text()):
            row = QListWidgetItem(f"[{item.kind}] {item.content}")
            row.setData(Qt.ItemDataRole.UserRole, item.id)
            self._mem_list.addItem(row)

    def refresh_history(self) -> None:
        self._hist_list.clear()
        for msg in self._chat_store.search(self._hist_search.text(), limit=60):
            prefix = "You" if msg.sender == "user" else "Eman"
            self._hist_list.addItem(f"{prefix} ({msg.language}): {msg.text}")

    def _on_add_memory(self) -> None:
        text = self._mem_input.text().strip()
        if not text or not self._store.memory_enabled:
            return
        self._memory_store.add_memory(text, kind=self._kind_combo.currentText())
        self._mem_input.clear()
        self.refresh_memories()

    def _on_edit_selected(self) -> None:
        cur = self._mem_list.currentItem()
        if cur is None:
            return
        mem_id = cur.data(Qt.ItemDataRole.UserRole)
        current_text = cur.text().split("] ", 1)[-1]
        new_text, ok = QInputDialog.getText(self, "Edit Memory", "Memory:", text=current_text)
        if ok and new_text.strip():
            self._memory_store.update_memory(int(mem_id), new_text.strip())
            self.refresh_memories()

    def _on_delete_selected(self) -> None:
        cur = self._mem_list.currentItem()
        if cur is None:
            return
        mem_id = cur.data(Qt.ItemDataRole.UserRole)
        self._memory_store.delete_memory(int(mem_id))
        self.refresh_memories()

    def _on_clear_all(self) -> None:
        self._memory_store.clear_all()
        self.refresh_memories()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_panel()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._card.geometry().contains(event.position().toPoint()):
            self.close_panel()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), qcolor(Colors.BG_DARK, 180))
        painter.end()
