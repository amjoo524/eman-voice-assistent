"""Floating always-on-top mini widget and 56px docked orb matching Image 1 (bottom-right)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QMouseEvent, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.settings_store import SettingsStore
from core.state_machine import AssistantState
from core.strings_en import tr_key
from theme.theme import Colors, Metrics, app_font, chamfer_path, qcolor
from widgets.holo_figure import HoloFigureWidget
from widgets.icons import svg_icon, svg_pixmap


class _DockedOrb(QWidget):
    """56 px round glowing orb docked at the screen edge; click expands mini widget."""

    expand_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(Metrics.MINI_DOCK_SIZE, Metrics.MINI_DOCK_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drag_origin: QPoint | None = None
        self._moved = False

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._moved = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_origin is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self._moved = True
            self.move(event.globalPosition().toPoint() - self._drag_origin)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and not self._moved:
            self.expand_requested.emit()
        self._drag_origin = None
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
        c = rect.center()

        grad = QRadialGradient(c, rect.width() * 0.5)
        grad.setColorAt(0.0, qcolor(Colors.CYAN, 95))
        grad.setColorAt(0.7, qcolor(Colors.SURFACE, 235))
        grad.setColorAt(1.0, qcolor(Colors.BG_DARK, 245))
        painter.setBrush(grad)
        painter.setPen(QPen(qcolor(Colors.CYAN, 70), 4.0))
        painter.drawEllipse(rect)
        painter.setPen(QPen(qcolor(Colors.CYAN, 235), 1.6))
        painter.drawEllipse(rect)

        # Mini figure silhouette icon inside the orb
        pm = svg_pixmap("user", Colors.CYAN, size=24, stroke_width=1.8)
        painter.drawPixmap(int(c.x() - 12), int(c.y() - 12), pm)
        painter.end()


class FloatingMiniWidget(QWidget):
    """360x220 frameless always-on-top mini window with docked orb collapse."""

    open_full_requested = Signal()
    closed_requested = Signal()

    def __init__(
        self,
        silhouette_path: Path,
        store: SettingsStore,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(360, 220)

        self._orb = _DockedOrb()
        self._orb.expand_requested.connect(self.expand_from_orb)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 14)
        root.setSpacing(8)

        # Top-right collapse & close controls
        top_bar = QHBoxLayout()
        top_bar.addStretch(1)

        min_btn = QPushButton(self)
        min_btn.setFixedSize(Metrics.MINI_CONTROL_SIZE, Metrics.MINI_CONTROL_SIZE)
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.setIcon(svg_icon("minimize", Colors.ICE_BLUE, size=15))
        min_btn.setIconSize(QSize(15, 15))
        min_btn.setStyleSheet("border: none; background: transparent;")
        min_btn.clicked.connect(self.collapse_to_orb)
        top_bar.addWidget(min_btn)

        close_btn = QPushButton(self)
        close_btn.setFixedSize(Metrics.MINI_CONTROL_SIZE, Metrics.MINI_CONTROL_SIZE)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setIcon(svg_icon("close", Colors.ICE_BLUE, size=15))
        close_btn.setIconSize(QSize(15, 15))
        close_btn.setStyleSheet("border: none; background: transparent;")
        close_btn.clicked.connect(self._on_close)
        top_bar.addWidget(close_btn)
        root.addLayout(top_bar)

        # Middle: compact HoloFigureWidget + state/transcript column
        mid = QHBoxLayout()
        mid.setSpacing(12)

        self.holo_figure = HoloFigureWidget(
            silhouette_path=silhouette_path,
            particle_count=2500,
            compact=True,
            parent=self,
        )
        self.holo_figure.setFixedSize(Metrics.MINI_HOLO_WIDTH, Metrics.MINI_HOLO_HEIGHT)
        mid.addWidget(self.holo_figure)

        info_col = QVBoxLayout()
        info_col.setSpacing(8)
        info_col.addStretch(1)

        state_row = QHBoxLayout()
        state_row.setSpacing(8)
        self._wave_lbl = QLabel(self)
        self._wave_lbl.setPixmap(svg_pixmap("waveform", Colors.GREEN, size=20))
        state_row.addWidget(self._wave_lbl)

        self._state_lbl = QLabel(tr_key("status.listening"), self)
        self._state_lbl.setFont(app_font(Metrics.BODY_PX, QFont.Weight.DemiBold))
        self._state_lbl.setStyleSheet(f"color: {Colors.GREEN};")
        state_row.addWidget(self._state_lbl)
        state_row.addStretch(1)
        info_col.addLayout(state_row)

        self._transcript_lbl = QLabel(tr_key("mini.default_transcript"), self)
        self._transcript_lbl.setFont(app_font(Metrics.SETTINGS_TEXT_PX))
        self._transcript_lbl.setWordWrap(True)
        self._transcript_lbl.setStyleSheet(f"color: {Colors.TEXT};")
        info_col.addWidget(self._transcript_lbl)
        info_col.addStretch(1)

        mid.addLayout(info_col, stretch=1)
        root.addLayout(mid, stretch=1)

        # Bottom action buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        open_btn = QPushButton(tr_key("mini.open_full"), self)
        open_btn.setFixedHeight(Metrics.MINI_ACTION_HEIGHT)
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.setFont(app_font(Metrics.SETTINGS_CONTROL_PX, QFont.Weight.DemiBold))
        open_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {Colors.SURFACE_ALT};"
            f"  color: {Colors.TEXT};"
            f"  border: {Metrics.PANEL_BORDER}px solid {Colors.CYAN_EDGE};"
            f"  border-radius: 8px;"
            f"  padding: 0 12px;"
            f"}}"
            f"QPushButton:hover {{ border: 1px solid {Colors.CYAN}; }}"
        )
        open_btn.clicked.connect(self._on_open_full)

        quit_btn = QPushButton(tr_key("mini.close"), self)
        quit_btn.setFixedHeight(Metrics.MINI_ACTION_HEIGHT)
        quit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        quit_btn.setFont(app_font(Metrics.SETTINGS_CONTROL_PX, QFont.Weight.DemiBold))
        quit_btn.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {Colors.BG_DARK};"
            f"  color: {Colors.TEXT};"
            f"  border: 1px solid {Colors.BORDER_DIM};"
            f"  border-radius: 8px;"
            f"  padding: 0 18px;"
            f"}}"
            f"QPushButton:hover {{ border: 1px solid {Colors.CYAN}; }}"
        )
        quit_btn.clicked.connect(self._on_close)

        btn_row.addWidget(open_btn, stretch=1)
        btn_row.addWidget(quit_btn)
        root.addLayout(btn_row)

        self._restore_geometry()

    def _restore_geometry(self) -> None:
        saved = self._store.mini_widget_state
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else None
        if "x" in saved and "y" in saved:
            self.move(int(saved["x"]), int(saved["y"]))
        elif avail is not None:
            self.move(avail.right() - self.width() - 24, avail.bottom() - self.height() - 24)

    def _save_geometry(self, collapsed: bool) -> None:
        self._store.set_mini_widget_state({
            "x": self.x(),
            "y": self.y(),
            "w": self.width(),
            "h": self.height(),
            "collapsed": collapsed,
        })

    def show_floating(self) -> None:
        """Show the floating mini widget (or its docked orb if last collapsed)."""
        if self._store.mini_widget_state.get("collapsed"):
            self.collapse_to_orb()
        else:
            self._orb.hide()
            self.show()
            self.raise_()

    def collapse_to_orb(self) -> None:
        """Collapse mini widget into the 56px screen-edge docked orb."""
        self.hide()
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            self._orb.move(avail.right() - self._orb.width() - 16, self.y() + 70)
        self._orb.show()
        self._orb.raise_()
        self._save_geometry(collapsed=True)

    def expand_from_orb(self) -> None:
        """Expand back from the docked orb into the 360x220 mini widget."""
        self._orb.hide()
        self.show()
        self.raise_()
        self._save_geometry(collapsed=False)

    def set_state(self, state: AssistantState) -> None:
        """Sync state text and compact HoloFigureWidget."""
        self.holo_figure.set_state(state)
        self._state_lbl.setText(tr_key(state.string_key))
        color = Colors.RED if state == AssistantState.ERROR else Colors.GREEN
        self._state_lbl.setStyleSheet(f"color: {color};")
        self._wave_lbl.setPixmap(svg_pixmap("waveform", color, size=20))

    def set_transcript(self, text: str) -> None:
        """Update the single-line transcript display."""
        if text.strip():
            self._transcript_lbl.setText(text.strip())

    def _on_open_full(self) -> None:
        self._save_geometry(collapsed=False)
        self._orb.hide()
        self.hide()
        self.open_full_requested.emit()

    def _on_close(self) -> None:
        self._save_geometry(collapsed=False)
        self._orb.hide()
        self.hide()
        self.closed_requested.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_pos is not None:
            self._drag_pos = None
            self._save_geometry(collapsed=False)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        path = chamfer_path(rect, Metrics.CHAMFER_MD)

        painter.fillPath(path, qcolor(Colors.SURFACE, 240))
        painter.setPen(QPen(qcolor(Colors.CYAN, 65), 4.5))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 225), 1.6))
        painter.drawPath(path)
        painter.end()
