"""Eman — Voice-First AI Desktop Assistant entry point.

Layers:
  1. Mini Orb          - 64x64 always-on-top corner widget
  2. Floating Card     - frameless dark glassmorphism card (Ctrl+Shift+E / double-click orb)
  3. Main Window       - expandable multi-panel dashboard: Home / Chat History / Settings / System Control
  4. Red Warning       - high-visibility safety confirmation modal
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
except ImportError as exc:
    print("Eman requires PySide6. Install it with:\n  pip install PySide6")
    raise exc

from core.assistant import AssistantCore
from core.command_router import CommandResult, CommandRouter
from core.hotkey import HotkeyManager
from core.network_monitor import NetworkMonitor
from core.settings import Settings
from core.sound import ChimePlayer
from core.voice_engine import VoicePipeline
from ui.floating_card import FloatingCard
from ui.main_window import MainWindow
from ui.mini_orb import MiniOrb
from ui.widgets.safety_confirmation import SafetyConfirmationDialog


def _mic_pixmap(active: bool = False, size: int = 64) -> QPixmap:
    """Draw a vector microphone tray icon; when active, add a red privacy dot."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    mic_color = QColor("#00F5D4") if not active else QColor("#EF4444")

    head_r = size * 0.22
    head_cy = size * 0.38
    stem_w = size * 0.14
    stem_h = size * 0.30
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(mic_color)
    p.drawEllipse(int(size / 2 - head_r), int(head_cy - head_r), int(head_r * 2), int(head_r * 2))
    p.drawRoundedRect(
        int(size / 2 - stem_w / 2), int(head_cy + head_r - 4), int(stem_w), int(stem_h), 6, 6
    )
    base_w = size * 0.42
    base_h = size * 0.10
    p.drawRoundedRect(
        int(size / 2 - base_w / 2),
        int(head_cy + head_r + stem_h - 6),
        int(base_w),
        int(base_h),
        5,
        5,
    )
    if active:
        p.setBrush(QColor("#EF4444"))
        p.drawEllipse(int(size * 0.70), int(size * 0.10), int(size * 0.18), int(size * 0.18))
    p.end()
    return pix


def _load_stylesheet() -> str:
    qss_path = Path(__file__).resolve().parent / "ui" / "styles.qss"
    return qss_path.read_text(encoding="utf-8")


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(_load_stylesheet())

    settings = Settings()
    assistant = AssistantCore(settings)
    hotkey = HotkeyManager(app, settings.hotkey())
    command_router = CommandRouter(project_root=str(Path(__file__).resolve().parent))

    def _perm_check(key: str) -> bool:
        return bool(settings.value(f"perm_{key}", False))

    command_router.set_permission_check(_perm_check)

    orb = MiniOrb(settings, assistant)
    card = FloatingCard(settings, assistant)
    window = MainWindow(settings, assistant, hotkey)

    for perm_panel in (window._settings_view._permissions, window._quick_settings._permissions):
        perm_panel.permission_changed.connect(
            lambda _k, _c: command_router.set_permission_check(_perm_check)
        )

    # Voice pipeline
    voice_pipeline = VoicePipeline(settings, assistant, command_router)
    voice_pipeline.partial_transcript.connect(card._on_partial_transcript)
    voice_pipeline.final_transcript.connect(card._on_final_transcript)
    voice_pipeline.response_text.connect(card._on_response_text)
    voice_pipeline.tts_started.connect(lambda: card._on_tts_state(True))
    voice_pipeline.tts_finished.connect(lambda: card._on_tts_state(False))
    voice_pipeline.wake_word_detected.connect(lambda: card._on_wake_word())
    voice_pipeline.error_occurred.connect(card._on_pipeline_error)
    voice_pipeline.listening_state_changed.connect(card._on_listening_state)
    voice_pipeline.set_tts_amplitude_callback(card._on_tts_amplitude)
    voice_pipeline.start_wake_word_listening()

    # Network monitor
    net_monitor = NetworkMonitor()
    net_monitor.online.connect(lambda: card.set_network_online(True))
    net_monitor.online.connect(lambda: window._chat_view._conn_chip.set_network_state(True))
    net_monitor.offline.connect(lambda: card.set_network_online(False))
    net_monitor.offline.connect(lambda: window._chat_view._conn_chip.set_network_state(False))
    net_monitor.start()

    # Cross-layer wiring -------------------------------------------------
    def toggle_card() -> None:
        if card.isVisible():
            card.hide()
        else:
            card.show()
            card.raise_()
            card.activateWindow()

    def open_settings_tab() -> None:
        _show_main_window(window)
        window._nav.setCurrentRow(2)

    hotkey.activated.connect(toggle_card)
    orb.clicked.connect(toggle_card)
    orb.main_window_requested.connect(lambda: _show_main_window(window))
    orb.quick_settings_requested.connect(open_settings_tab)
    orb.quit_requested.connect(app.quit)

    card.expand_requested.connect(lambda: _show_main_window(window))
    card.close_requested.connect(card.hide)
    card.quick_command_clicked.connect(assistant.send_text)
    card.mic_toggled.connect(
        lambda active: assistant.start_listening() if active else assistant.stop_listening()
    )
    card.language_changed.connect(window._sync_language)

    window._settings_view._open_card_btn.clicked.connect(toggle_card)
    window._quick_settings._open_card_btn.clicked.connect(toggle_card)

    assistant.language_change_requested.connect(window._sync_language)
    assistant.transcriptChanged.connect(command_router.route)

    _safety_dialog = [None]

    def on_confirmation_needed(result: CommandResult) -> None:
        dlg = SafetyConfirmationDialog(result, parent=card if card.isVisible() else window)
        _safety_dialog[0] = dlg
        dlg.confirmed.connect(command_router.confirm_and_execute)
        dlg.confirmed.connect(lambda r: _show_command_result(card, window, r))
        dlg.cancelled.connect(
            lambda: _show_command_result(
                card, window, CommandResult(ok=False, message="Action rok diya gaya.")
            )
        )
        dlg.show()

    command_router.confirmation_needed.connect(on_confirmation_needed)
    command_router.command_done.connect(lambda r: _show_command_result(card, window, r))

    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(app)
        tray.setIcon(QIcon(_mic_pixmap(False)))
        tray.setToolTip("Eman")

        menu = QMenu()
        menu.addAction("Show Floating Card").triggered.connect(toggle_card)
        menu.addAction("Show Main Dashboard").triggered.connect(lambda: _show_main_window(window))
        menu.addSeparator()
        menu.addAction("Exit").triggered.connect(app.quit)
        tray.setContextMenu(menu)
        tray.show()

        def on_listening_started() -> None:
            ChimePlayer("start", app).start()
            tray.setIcon(QIcon(_mic_pixmap(True)))
            tray.setToolTip("Eman — Microphone active")

        def on_listening_stopped() -> None:
            ChimePlayer("stop", app).start()
            tray.setIcon(QIcon(_mic_pixmap(False)))
            tray.setToolTip("Eman")

        assistant.listeningStarted.connect(on_listening_started)
        assistant.listeningStopped.connect(on_listening_stopped)

    assistant.set_response("Eman tayyar hai. Orb par double-click karein ya Ctrl+Shift+E dabayein.")

    orb.show()
    card.show()
    return app.exec()


def _show_command_result(card: FloatingCard, window: MainWindow, result: CommandResult) -> None:
    prefix = "" if result.ok else "Masla: "
    card._response.setText(f"<span style='color:#00F5D4'>{prefix}{result.message}</span>")
    if window.isVisible():
        speaker = "Eman" if result.ok else "System"
        window._chat_view.append_message(speaker, result.message, with_waveform=result.ok)


def _show_main_window(window: MainWindow) -> None:
    window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()


if __name__ == "__main__":
    sys.exit(main())
