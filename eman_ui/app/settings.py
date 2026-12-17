"""Settings window reproducing the bottom-left showcase panel."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from eman_ui.core.settings_store import LANGUAGES, SettingsStore
from eman_ui.theme.theme import COLORS, FONT_FAMILY_HINDI, FONT_FAMILY_LATIN, FONT_FAMILY_URDU
from eman_ui.widgets.icon_loader import load_icon, load_pixmap
from eman_ui.widgets.segmented import SegmentedModeControl
from eman_ui.widgets.title_bar import TitleBar
from eman_ui.widgets.toggle import ToggleSwitch


class SettingsWindow(QWidget):
    """Settings window with Language radios, Mode segmented control, Permissions, Appearance."""

    _SIDEBAR_ITEMS = (
        ("Language", "globe"),
        ("Mode", "play"),
        ("Voice & Wake word", "mic"),
        ("Permissions", "shield"),
        ("Appearance", "palette"),  # Fixed typo from "Apperance"
    )

    _PERMISSIONS = (
        ("microphone", "mic", "Microphone", "Aapki awaaz samajhne ke liye."),
        ("system_control", "monitor", "System control", "Computer control ke liye."),
        ("files", "folder", "Files", "Files tak pahunch ke liye."),
        ("apps_access", "grid", "Apps access", "Apps chalane ke liye."),
    )

    def __init__(self, store: SettingsStore, parent=None) -> None:
        super().__init__(parent)
        self._store = store
        self._nav_buttons: list[QPushButton] = []
        self._lang_radios: dict[str, QRadioButton] = {}

        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("Eman — Settings")
        self.resize(720, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        shell = QWidget()
        shell.setObjectName("WindowShell")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        shell_layout.addWidget(TitleBar(self, "Eman   Settings"))

        content = QHBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)

        # Left Sidebar
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(200)
        sb_col = QVBoxLayout(sidebar)
        sb_col.setContentsMargins(12, 16, 12, 16)
        sb_col.setSpacing(6)

        for idx, (label, icon_name) in enumerate(self._SIDEBAR_ITEMS):
            btn = QPushButton(f"  {label}")
            btn.setObjectName("NavItem")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("active", idx == 0)
            btn.setIcon(
                load_icon(icon_name, color=COLORS.LISTENING_TEAL if idx == 0 else COLORS.TEXT_MUTED, size=16)
            )
            btn.clicked.connect(lambda _=False, i=idx: self._select_nav(i))
            self._nav_buttons.append(btn)
            sb_col.addWidget(btn)
        sb_col.addStretch()
        content.addWidget(sidebar)

        # Main Scrollable Settings Content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        body = QWidget()
        body.setStyleSheet("background: transparent;")
        col = QVBoxLayout(body)
        col.setContentsMargins(24, 20, 24, 24)
        col.setSpacing(18)

        # ---- Language Section
        lang_hdr = QHBoxLayout()
        lang_title_col = QVBoxLayout()
        lang_title_col.setSpacing(2)
        lt = QLabel("Language")
        lt.setObjectName("SectionTitle")
        ls = QLabel("Apni pasand ki zaban chunen:")
        ls.setObjectName("MutedLabel")
        lang_title_col.addWidget(lt)
        lang_title_col.addWidget(ls)

        auto_lbl = QLabel("Auto-detect language")
        auto_lbl.setStyleSheet(f"color: {COLORS.TEXT_MUTED}; font-size: 13px; background: transparent;")
        self._auto_toggle = ToggleSwitch(self._store.auto_detect_language)
        self._auto_toggle.toggled.connect(self._store.set_auto_detect_language)

        lang_hdr.addLayout(lang_title_col)
        lang_hdr.addStretch()
        lang_hdr.addWidget(auto_lbl)
        lang_hdr.addSpacing(8)
        lang_hdr.addWidget(self._auto_toggle)
        col.addLayout(lang_hdr)

        # 2-column native-script radio grid
        lang_grid = QGridLayout()
        lang_grid.setHorizontalSpacing(28)
        lang_grid.setVerticalSpacing(10)
        self._lang_group = QButtonGroup(self)

        # Left col: Balti, Shina, Burushaski, Urdu (first 4); Right col: English, Roman Urdu, Hindi (last 3)
        for idx, (code, label) in enumerate(LANGUAGES):
            rb = QRadioButton(label)
            if code in ("blt", "scl", "bsk", "ur"):
                rb.setStyleSheet(f"font-family: '{FONT_FAMILY_URDU}'; font-size: 16px;")
                r, c = idx, 0
            elif code == "hi":
                rb.setStyleSheet(f"font-family: '{FONT_FAMILY_HINDI}'; font-size: 15px;")
                r, c = idx - 4, 1
            else:
                rb.setStyleSheet(f"font-family: '{FONT_FAMILY_LATIN}'; font-size: 15px;")
                r, c = idx - 4, 1
            rb.setChecked(code == self._store.language)
            rb.toggled.connect(lambda checked, c_code=code: checked and self._store.set_language(c_code))
            self._lang_group.addButton(rb)
            self._lang_radios[code] = rb
            lang_grid.addWidget(rb, r, c)
        col.addLayout(lang_grid)

        # ---- Mode Section
        mode_lbl = QLabel("Mode")
        mode_lbl.setStyleSheet(f"color: {COLORS.TEXT}; font-size: 16px; font-weight: 700; background: transparent;")
        col.addWidget(mode_lbl)

        self._mode_control = SegmentedModeControl(self._store.mode)
        self._mode_control.mode_selected.connect(self._store.set_mode)
        col.addWidget(self._mode_control)

        # ---- Permissions Section
        perm_lbl = QLabel("Permissions")
        perm_lbl.setStyleSheet(f"color: {COLORS.TEXT}; font-size: 16px; font-weight: 700; background: transparent;")
        col.addWidget(perm_lbl)

        perm_grid = QGridLayout()
        perm_grid.setHorizontalSpacing(18)
        perm_grid.setVerticalSpacing(14)
        perms = self._store.permissions
        for idx, (key, icon_name, name, reason) in enumerate(self._PERMISSIONS):
            cell = QWidget()
            cell.setStyleSheet("background: transparent;")
            cell_row = QHBoxLayout(cell)
            cell_row.setContentsMargins(0, 0, 0, 0)
            cell_row.setSpacing(10)

            ic = QLabel()
            ic.setFixedSize(20, 20)
            ic.setPixmap(load_pixmap(icon_name, color=COLORS.TEXT_MUTED, size=18))
            ic.setStyleSheet("background: transparent;")

            txt_col = QVBoxLayout()
            txt_col.setSpacing(1)
            n_lbl = QLabel(name)
            n_lbl.setStyleSheet(f"color: {COLORS.TEXT}; font-size: 14px; font-weight: 600; background: transparent;")
            r_lbl = QLabel(reason)
            r_lbl.setWordWrap(True)
            r_lbl.setStyleSheet(f"color: {COLORS.TEXT_MUTED}; font-size: 12px; background: transparent;")
            txt_col.addWidget(n_lbl)
            txt_col.addWidget(r_lbl)

            tog = ToggleSwitch(perms.get(key, True))
            tog.toggled.connect(lambda val, k=key: self._store.set_permission(k, val))

            cell_row.addWidget(ic)
            cell_row.addLayout(txt_col, stretch=1)
            cell_row.addWidget(tog)
            perm_grid.addWidget(cell, idx // 2, idx % 2)
        col.addLayout(perm_grid)

        # ---- Appearance Section (fixed typo)
        app_lbl = QLabel("Appearance")
        app_lbl.setStyleSheet(f"color: {COLORS.TEXT}; font-size: 16px; font-weight: 700; background: transparent;")
        col.addWidget(app_lbl)

        theme_card = QFrame()
        theme_card.setObjectName("SurfaceCard")
        tc_row = QHBoxLayout(theme_card)
        tc_row.setContentsMargins(14, 12, 14, 12)
        tc_row.setSpacing(10)

        moon = QLabel()
        moon.setPixmap(load_pixmap("moon", color=COLORS.TEXT_MUTED, size=18))
        moon.setStyleSheet("background: transparent;")
        dt = QLabel("Dark theme")
        dt.setStyleSheet(f"color: {COLORS.TEXT}; font-size: 15px; font-weight: 500; background: transparent;")
        chev = QLabel()
        chev.setPixmap(load_pixmap("chevron_right", color=COLORS.TEXT_MUTED, size=16))
        chev.setStyleSheet("background: transparent;")

        tc_row.addWidget(moon)
        tc_row.addWidget(dt)
        tc_row.addStretch()
        tc_row.addWidget(chev)
        col.addWidget(theme_card)
        col.addStretch()

        scroll.setWidget(body)
        content.addWidget(scroll, stretch=1)
        shell_layout.addLayout(content, stretch=1)
        root.addWidget(shell)

        self._store.language_changed.connect(self._sync_lang)
        self._store.mode_changed.connect(self._mode_control.set_mode)

    def _select_nav(self, index: int) -> None:
        for i, btn in enumerate(self._nav_buttons):
            active = i == index
            btn.setProperty("active", active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            icon_name = self._SIDEBAR_ITEMS[i][1]
            btn.setIcon(
                load_icon(icon_name, color=COLORS.LISTENING_TEAL if active else COLORS.TEXT_MUTED, size=16)
            )

    def _sync_lang(self, code: str) -> None:
        rb = self._lang_radios.get(code)
        if rb and not rb.isChecked():
            rb.blockSignals(True)
            rb.setChecked(True)
            rb.blockSignals(False)
