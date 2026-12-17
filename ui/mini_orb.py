"""Layer 1: Mini Orb — always-on-top 64x64px circular corner widget.

- Frameless, transparent background, always-on-top.
- Glowing organic circular orb that breathes gently on idle.
- Draggable with persisted corner/position.
- Double-click (or Ctrl+Shift+E) expands to Layer 2 (Floating Card).
- Right-click context menu for Quick Settings / Main Window / Quit.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtWidgets import QMenu, QWidget

from core.assistant import AssistantCore
from core.settings import Settings
from ui.icons import get_icon
from ui.widgets.orb_widget import OrbWidget

ORB_SIZE = 64
MARGIN = 24


class MiniOrb(QWidget):
    """Circular always-on-top orb living in a screen corner."""

    clicked = Signal()
    quick_settings_requested = Signal()
    main_window_requested = Signal()
    quit_requested = Signal()

    def __init__(self, settings: Settings, assistant: AssistantCore) -> None:
        super().__init__()
        self._settings = settings
        self._assistant = assistant
        self._fsm = assistant.fsm

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(ORB_SIZE, ORB_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._orb = OrbWidget(self._fsm, size=ORB_SIZE, show_text=False, parent=self)
        self._orb.move(0, 0)

        self._fsm.statusTextChanged.connect(self._set_tooltip)
        self._set_tooltip(self._fsm.status_text)

        self._drag_offset = QPoint()
        self._dragging = False
        self._place_corner()

    def _set_tooltip(self, text: str) -> None:
        self.setToolTip(f"Eman — {text}\nDouble-click or press Ctrl+Shift+E to expand")

    # ------------------------------------------------------------------ input / menu
    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_offset = event.position().toPoint()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging:
            self.move(self.mapToGlobal(event.position().toPoint() - self._drag_offset))
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._settings.set_mini_orb_pos(self.pos())
            self._settings.sync()
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        menu = QMenu(self)
        act_expand = menu.addAction(get_icon("expand", "#00F5D4", 15), "Expand Floating Card")
        act_expand.triggered.connect(self.clicked.emit)

        act_main = menu.addAction(get_icon("home", "#E8EEF7", 15), "Open Main Dashboard")
        act_main.triggered.connect(self.main_window_requested.emit)

        act_settings = menu.addAction(get_icon("settings", "#E8EEF7", 15), "Quick Settings")
        act_settings.triggered.connect(self.quick_settings_requested.emit)

        menu.addSeparator()
        act_quit = menu.addAction(get_icon("close", "#EF4444", 15), "Quit Eman")
        act_quit.triggered.connect(self.quit_requested.emit)

        menu.exec(event.globalPos())

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.setWindowOpacity(self._settings.orb_opacity())

    # ------------------------------------------------------------------ placement
    def _place_corner(self) -> None:
        screen = self.screen()
        geometry = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        corner = self._settings.mini_orb_corner()
        saved = self._settings.mini_orb_pos()

        x, y = saved.x(), saved.y()
        if corner == "BottomRight":
            x = geometry.right() - ORB_SIZE - MARGIN
            y = geometry.bottom() - ORB_SIZE - MARGIN
        elif corner == "BottomLeft":
            x = geometry.left() + MARGIN
            y = geometry.bottom() - ORB_SIZE - MARGIN
        elif corner == "TopRight":
            x = geometry.right() - ORB_SIZE - MARGIN
            y = geometry.top() + MARGIN
        else:
            x = geometry.left() + MARGIN
            y = geometry.top() + MARGIN

        if not geometry.contains(QRect(x, y, ORB_SIZE, ORB_SIZE)):
            x = geometry.right() - ORB_SIZE - MARGIN
            y = geometry.bottom() - ORB_SIZE - MARGIN
        self.move(x, y)
