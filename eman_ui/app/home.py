"""Home window reproducing the top-left showcase panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from eman_ui.core.mock_backend import MockBackend
from eman_ui.core.settings_store import SettingsStore
from eman_ui.core.state_machine import AssistantState, StateMachine
from eman_ui.theme.theme import COLORS
from eman_ui.widgets.icon_loader import load_icon
from eman_ui.widgets.language_pill import LanguagePill
from eman_ui.widgets.orb import OrbWidget
from eman_ui.widgets.status_chip import StatusChip
from eman_ui.widgets.title_bar import TitleBar

_HERO_STATUS = {
    AssistantState.IDLE: "Sukoon se taiyar...",
    AssistantState.LISTENING: "Sun raha hoon...",
    AssistantState.THINKING: "Soch raha hoon...",
    AssistantState.SPEAKING: "Jawab de raha hoon...",
    AssistantState.ERROR: "Masla hua...",
}


class HomeWindow(QWidget):
    """Main Home window with 4 orb states, hero status, language pill, and quick chips."""

    quick_action_clicked = Signal(str)

    def __init__(
        self,
        store: SettingsStore,
        fsm: StateMachine,
        backend: MockBackend,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._fsm = fsm
        self._backend = backend

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Eman — Home")
        self.resize(720, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        shell = QWidget()
        shell.setObjectName("WindowShell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        self._status_chip = StatusChip(self._store)
        self._title_bar = TitleBar(self, "Eman", right_widget=self._status_chip)
        shell_layout.addWidget(self._title_bar)

        body = QVBoxLayout()
        body.setContentsMargins(28, 22, 28, 24)
        body.setSpacing(18)

        # Row of 4 orb states
        orbs_row = QHBoxLayout()
        orbs_row.setSpacing(12)
        for st in (
            AssistantState.IDLE,
            AssistantState.LISTENING,
            AssistantState.THINKING,
            AssistantState.SPEAKING,
        ):
            orb = OrbWidget(size=108, show_labels=True, fixed_state=st)
            orbs_row.addWidget(orb, stretch=1, alignment=Qt.AlignmentFlag.AlignCenter)
        body.addLayout(orbs_row)

        # Center hero status + vertical divider + language pill
        mid_row = QHBoxLayout()
        mid_row.setSpacing(20)
        mid_row.addStretch()

        status_col = QVBoxLayout()
        status_col.setSpacing(2)
        self._hero_status = QLabel(_HERO_STATUS[self._fsm.state])
        self._hero_status.setObjectName("HeroStatus")
        self._hero_status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hint = QLabel('Say "Eman, ..."')
        hint.setObjectName("MutedLabel")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        status_col.addWidget(self._hero_status)
        status_col.addWidget(hint)

        divider = QFrame()
        divider.setFixedSize(1, 46)
        divider.setStyleSheet(f"background-color: {COLORS.BORDER};")

        self._lang_pill = LanguagePill(self._store)

        mid_row.addLayout(status_col)
        mid_row.addWidget(divider)
        mid_row.addWidget(self._lang_pill)
        mid_row.addStretch()
        body.addLayout(mid_row)

        # 3 quick-action chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(14)
        chips_row.addStretch()
        for icon_name, text in (
            ("music", "Song play karo"),
            ("briefcase", "Project ka kaam"),
            ("volume", "Volume kam karo"),
        ):
            btn = QPushButton(f"  {text}")
            btn.setObjectName("ChipButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIcon(load_icon(icon_name, color=COLORS.TEXT, size=16))
            btn.clicked.connect(lambda _=False, cmd=text: self._on_chip(cmd))
            chips_row.addWidget(btn)
        chips_row.addStretch()
        body.addLayout(chips_row)

        shell_layout.addLayout(body, stretch=1)
        root.addWidget(shell)

        self._fsm.state_changed.connect(self._on_state_changed)

    def _on_chip(self, cmd: str) -> None:
        self._backend.send_user_message(cmd)
        self.quick_action_clicked.emit(cmd)

    def _on_state_changed(self, state: AssistantState) -> None:
        self._hero_status.setText(_HERO_STATUS.get(state, "Sun raha hoon..."))
