"""Main frameless desktop window for Eman matching Image 2."""

from __future__ import annotations

import ctypes
import logging
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QPainter, QPainterPath, QPen, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.confirm_overlay import ConfirmOverlay
from app.mini_widget import FloatingMiniWidget
from app.settings_panel import SettingsPanel
from core.actions import ActionRouter, extract_action_tag
from core.audio_hub import AudioInputHub
from core.chat_store import ChatStore, detect_language_label
from core.connectivity import check_internet_async
from core.elevenlabs_tts import ElevenLabsTTS, is_mock_tts_enabled
from core.gemini_backend import GeminiBackend, is_mock_brain_enabled
from core.latency import MessageLatency
from core.mock_backend import MockBackend
from core.settings_store import SettingsStore
from core.state_machine import AssistantMode, AssistantState, StateMachine
from core.strings_en import tr_key
from core.tts_provider import NullTTS, TTSProvider
from core.voice_stt import VoiceSTT
from core.wake_word import WakeWordService, play_wake_chime
from theme.theme import Colors, Metrics, chamfer_path, qcolor
from widgets.chat_panel import ChatPanel
from widgets.holo_figure import HoloFigureWidget
from widgets.info_card import InfoCard
from widgets.node_button import NodeButton
from widgets.orb_simple import SimpleOrbWidget
from widgets.status_pill import StatusPill
from widgets.suggestions_bar import SuggestionsBar
from widgets.title_bar import TitleBar


class _CenterHoloFrame(QWidget):
    """Chamfered cyan-bordered center panel hosting HoloFigureWidget."""

    def __init__(self, child: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.addWidget(child)

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        path = chamfer_path(rect, Metrics.CHAMFER_LG)

        painter.fillPath(path, qcolor(Colors.SURFACE, 175))
        painter.setPen(QPen(qcolor(Colors.CYAN, 60), 5.0))
        painter.drawPath(path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 225), 1.6))
        painter.drawPath(path)
        painter.end()


class MainWindow(QMainWindow):
    """Frameless 1280x800 main window with Windows drag/snap support."""

    _RESIZE_MARGIN = 6

    def __init__(self, assets_dir: Path) -> None:
        super().__init__()
        self._assets_dir = assets_dir
        self._base_dir = assets_dir.parent

        self.setWindowTitle(tr_key("app.name"))
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.resize(Metrics.WINDOW_WIDTH, Metrics.WINDOW_HEIGHT)
        self.setMinimumSize(1024, 680)

        # Shared settings, state machine, chat store, and backends
        self.settings_store = SettingsStore(self._base_dir / "settings.json", self)
        self.state_machine = StateMachine(AssistantState.READY, self)
        self.chat_store = ChatStore(self._base_dir / "chat_history.json", max_history=200)
        self.backend = MockBackend(self.state_machine, self)
        self.brain = GeminiBackend(self._base_dir, self)
        self.audio_hub = AudioInputHub()
        self.stt = VoiceSTT(audio_hub=self.audio_hub, parent=self)
        self._elevenlabs_tts = ElevenLabsTTS(self._base_dir, self)
        self.tts: TTSProvider = (
            self._elevenlabs_tts if self._elevenlabs_tts.is_available else NullTTS(self)
        )
        self.wake_word = WakeWordService(audio_hub=self.audio_hub, parent=self)
        self.actions = ActionRouter(self.settings_store)
        self._wake_count = 0
        self._last_wake_score = 0.0
        self._pending_confirm_cb = None
        self._pending_online = False
        self._pending_lang = tr_key("lang.name.english")
        self._pending_meta: deque[tuple[str, bool]] = deque()
        self._speak_next_reply = False
        self._last_user_text = ""
        self._last_speak_reply = False
        self._auto_online_cache = True
        self._auto_fail_count = 0
        self._latency: MessageLatency | None = None
        self._last_latency_line = "latency: not measured"
        self._thinking_started_at: float | None = None
        self._brain_request_active = False
        self._retry_after_cancel = False

        self._auto_probe_timer = QTimer(self)
        self._auto_probe_timer.setInterval(15000)
        self._auto_probe_timer.timeout.connect(self._run_auto_probe)

        self._thinking_elapsed_timer = QTimer(self)
        self._thinking_elapsed_timer.setInterval(1000)
        self._thinking_elapsed_timer.timeout.connect(self._update_thinking_elapsed)
        self._post_tts_resume_timer = QTimer(self)
        self._post_tts_resume_timer.setSingleShot(True)
        self._post_tts_resume_timer.setInterval(500)
        self._post_tts_resume_timer.timeout.connect(self._on_post_tts_ready)

        self._speak_timer = QTimer(self)
        self._speak_timer.setSingleShot(True)
        self._speak_timer.timeout.connect(
            lambda: self.state_machine.transition_to(AssistantState.READY, force=True)
        )
        self._error_timer = QTimer(self)
        self._error_timer.setSingleShot(True)
        self._error_timer.timeout.connect(
            lambda: self.state_machine.transition_to(AssistantState.READY, force=True)
        )

        # Root container
        root = QWidget(self)
        root.setObjectName("AppRoot")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 8, 12, 12)
        outer.setSpacing(10)

        # 1. Custom Title Bar
        self.title_bar = TitleBar(root)
        self.title_bar.minimize_clicked.connect(self.showMinimized)
        self.title_bar.maximize_clicked.connect(self._toggle_maximize)
        self.title_bar.close_clicked.connect(self.close)
        self.title_bar.mode_selected.connect(self.settings_store.set_mode)
        self.title_bar.language_selected.connect(self.settings_store.set_language)
        self.title_bar.view_mode_changed.connect(self.settings_store.set_hologram_mode)
        self.title_bar.hands_free_mute_toggled.connect(self.settings_store.set_hands_free_muted)
        outer.addWidget(self.title_bar)

        # 2. Main 3-column body
        body = QHBoxLayout()
        body.setContentsMargins(8, 2, 8, 2)
        body.setSpacing(18)

        # Left column: 4 NodeButtons + spacing for elbow connectors + InfoCard
        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        self._node_memory = NodeButton(tr_key("nav.memory"), "brain", Colors.CYAN, root)
        self._node_skills = NodeButton(tr_key("nav.skills"), "star", Colors.GREEN, root)
        self._node_character = NodeButton(tr_key("nav.character"), "user", Colors.RED, root)
        self._node_settings = NodeButton(tr_key("nav.settings"), "gear", Colors.ICE_BLUE, root)
        self._nodes: list[tuple[NodeButton, str]] = [
            (self._node_memory, Colors.CYAN),
            (self._node_skills, Colors.GREEN),
            (self._node_character, Colors.RED),
            (self._node_settings, Colors.ICE_BLUE),
        ]
        for btn, _color in self._nodes:
            left_col.addWidget(btn)

        left_col.addStretch(1)
        self.info_card = InfoCard(root)
        left_col.addWidget(self.info_card)

        body.addLayout(left_col, stretch=0)
        body.addSpacing(38)  # Room for elbow connector lines

        # Center column: HoloFigure / SimpleOrb frame + StatusPill
        center_col = QVBoxLayout()
        center_col.setSpacing(14)

        self._center_stack = QStackedWidget(root)
        self.holo_figure = HoloFigureWidget(
            silhouette_path=self._assets_dir / "silhouette.png",
            parent=self._center_stack,
        )
        self.simple_orb = SimpleOrbWidget(self._center_stack)
        self._center_stack.addWidget(self.holo_figure)
        self._center_stack.addWidget(self.simple_orb)

        self._holo_frame = _CenterHoloFrame(self._center_stack, root)
        center_col.addWidget(self._holo_frame, stretch=1)

        self.status_pill = StatusPill(root)
        self.status_pill.mic_clicked.connect(self._on_mic_toggled)
        self.status_pill.power_clicked.connect(self._on_power_reset)
        center_col.addWidget(self.status_pill, alignment=Qt.AlignmentFlag.AlignHCenter)

        body.addLayout(center_col, stretch=1)

        # Right column: Chat & Notes panel
        self.chat_panel = ChatPanel(root)
        self.chat_panel.send_text.connect(self._on_user_send)
        self.chat_panel.mic_tapped.connect(self._on_mic_toggled)
        self.chat_panel.replay_requested.connect(self._on_replay_requested)
        self.chat_panel.cancel_requested.connect(self._on_cancel_brain)
        self.chat_panel.retry_requested.connect(self._on_retry_last)
        self.chat_panel.notes_panel.set_text(self.settings_store.notes)
        self.chat_panel.notes_panel.notes_changed.connect(self.settings_store.set_notes)
        body.addWidget(self.chat_panel, stretch=0)

        outer.addLayout(body, stretch=1)

        # 3. Bottom Suggestions Bar
        self.suggestions_bar = SuggestionsBar(root)
        self.suggestions_bar.suggestion_clicked.connect(self._on_user_send)
        outer.addWidget(self.suggestions_bar)

        # 4. In-window Settings & Confirm Overlays
        self.settings_panel = SettingsPanel(
            self.settings_store,
            has_tts_key=self._elevenlabs_tts.has_api_key,
            initial_tts_chars=self._elevenlabs_tts.monthly_chars_used,
            parent=self,
        )
        self._node_settings.clicked.connect(self.settings_panel.open_panel)
        self.title_bar.gear_clicked.connect(self.settings_panel.open_panel)
        self.settings_panel.mic_test_toggled.connect(self._on_mic_test_toggled)
        self.settings_panel.voice_test_requested.connect(self._on_voice_test)
        self.settings_store.voice_settings_changed.connect(self._apply_voice_settings)
        self._apply_voice_settings()
        self._load_female_voices_async()

        self.confirm_overlay = ConfirmOverlay(self)
        self.backend.confirm_requested.connect(self.confirm_overlay.open_confirm)
        self.confirm_overlay.confirmed.connect(self._on_confirm_accepted)
        self.confirm_overlay.cancelled.connect(self._on_confirm_cancelled)

        # 5. Floating Mini Widget + Docked Orb
        self.mini_widget = FloatingMiniWidget(
            self._assets_dir / "silhouette.png",
            self.settings_store,
        )
        self.title_bar.floating_clicked.connect(self._enter_floating_mode)
        self.mini_widget.open_full_requested.connect(self._exit_floating_mode)
        self.mini_widget.closed_requested.connect(self.close)

        # Sync shared settings to TitleBar & Center view
        self.settings_store.mode_changed.connect(self._on_mode_changed)
        self.settings_store.language_changed.connect(self._on_language_changed)
        self.settings_store.hologram_mode_changed.connect(self._on_hologram_mode_changed)
        self._on_mode_changed(self.settings_store.mode)
        self._on_language_changed(self.settings_store.language_code)
        self._on_hologram_mode_changed(self.settings_store.hologram_mode)
        self.title_bar.set_hologram_mode(self.settings_store.hologram_mode)

        # Wire state machine, mock mic/audio, and Gemini brain signals
        self.state_machine.state_changed.connect(self._on_state_changed)
        self.backend.mic_level_changed.connect(self.holo_figure.set_mic_level)
        self.backend.audio_level_changed.connect(self.holo_figure.set_audio_level)
        self.backend.mic_level_changed.connect(self.simple_orb.set_mic_level)
        self.backend.audio_level_changed.connect(self.simple_orb.set_audio_level)
        self.backend.mic_level_changed.connect(self.mini_widget.holo_figure.set_mic_level)
        self.backend.audio_level_changed.connect(self.mini_widget.holo_figure.set_audio_level)
        self.backend.message_received.connect(self._on_message_received)

        self.brain.reply_ready.connect(self._on_brain_reply)
        self.brain.error_occurred.connect(self._on_brain_error)
        self.brain.request_cancelled.connect(self._on_brain_cancelled)
        self.brain.first_chunk.connect(self._on_brain_first_chunk)
        self.brain.retry_occurred.connect(self._on_brain_retry)

        # Wire real Voice STT & TTS signals
        self.stt.listening_started.connect(
            lambda: self.state_machine.transition_to(AssistantState.LISTENING, force=True)
        )
        self.stt.listening_started.connect(self._on_stt_latency_start)
        self.stt.listening_stopped.connect(self._on_stt_stopped)
        self.stt.transcribing_started.connect(
            lambda: self.state_machine.transition_to(AssistantState.THINKING, force=True)
        )
        self.stt.transcribing_started.connect(self._on_stt_latency_transcribe)
        self.stt.mic_level_changed.connect(self.holo_figure.set_mic_level)
        self.stt.mic_level_changed.connect(self.simple_orb.set_mic_level)
        self.stt.mic_level_changed.connect(self.mini_widget.holo_figure.set_mic_level)
        self.stt.mic_level_changed.connect(self.settings_panel.set_mic_level)
        self.stt.transcript_ready.connect(
            lambda txt: self._on_user_send(txt, speak_reply=True, from_voice=True)
        )
        self.stt.error_occurred.connect(self._on_brain_error)

        self.tts.speaking_started.connect(self._on_tts_started)
        self.tts.speaking_finished.connect(self._on_tts_finished)
        self.tts.audio_level_changed.connect(self.holo_figure.set_audio_level)
        self.tts.audio_level_changed.connect(self._on_tts_audio_latency)
        self.tts.audio_level_changed.connect(self.simple_orb.set_audio_level)
        self.tts.audio_level_changed.connect(self.mini_widget.holo_figure.set_audio_level)
        self.tts.error_occurred.connect(self._on_tts_error)
        self.tts.usage_updated.connect(self.settings_panel.set_tts_usage)
        self.tts.urdu_fallback_changed.connect(self.settings_panel.set_urdu_fallback)

        # Hands-free wake word ("Say 'Eman'")
        self.wake_word.wake_detected.connect(self._on_wake_detected)
        self.wake_word.command_detected.connect(self._on_wake_command)
        self.wake_word.score_updated.connect(self._on_wake_score)
        self.settings_store.permission_changed.connect(self._on_permission_changed)
        self._sync_hands_free_ui()
        self.wake_word.start()

        # Load persisted chat history (or keep initial sample if empty)
        saved_msgs = self.chat_store.messages
        if saved_msgs:
            self.chat_panel.clear_messages()
            for msg in saved_msgs:
                self.chat_panel.add_message(
                    msg.sender, msg.text, msg.language, msg.is_online, animate=False
                )

        # Auto-reduce ChatPanel effects in Simple mode or if HoloFigure FPS < 40
        self._perf_timer = QTimer(self)
        self._perf_timer.setInterval(1200)
        self._perf_timer.timeout.connect(self._check_perf_budget)
        self._perf_timer.start()

        # Startup check: notify gently if mock brain active or Gemini key is missing
        if is_mock_brain_enabled():
            self.chat_panel.add_message(
                "eman", tr_key("brain.mock_notice"), tr_key("lang.name.english"), False
            )
        elif not self.brain.has_api_key():
            self.chat_panel.add_message(
                "eman", tr_key("brain.no_key"), tr_key("lang.name.english"), False
            )

        # Shortcuts
        self._f5 = QShortcut(QKeySequence(Qt.Key.Key_F5), self)
        self._f5.activated.connect(self.state_machine.cycle_demo)

        self._f6 = QShortcut(QKeySequence(Qt.Key.Key_F6), self)
        self._f6.activated.connect(
            lambda: self.backend.trigger_confirm_demo(tr_key("confirm.default_action"))
        )

        self._f7 = QShortcut(QKeySequence(Qt.Key.Key_F7), self)
        self._f7.activated.connect(lambda: self._on_wake_detected(simulated=True))

        self._debug_sc = QShortcut(QKeySequence("Ctrl+D"), self)
        self._debug_sc.activated.connect(self.holo_figure.toggle_debug)

    # ------------------------------------------------------------------
    # Signal handlers
    # ------------------------------------------------------------------

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _on_mode_changed(self, mode: AssistantMode) -> None:
        self.title_bar.set_status_mode(mode)
        if mode == AssistantMode.AUTO:
            self._auto_fail_count = 0
            self.title_bar.set_effective_online(self._auto_online_cache)
            self._auto_probe_timer.start()
            self._run_auto_probe()
        else:
            self._auto_probe_timer.stop()
            self.brain.log_mode_decision(
                f"mode={mode.value} check=skipped chosen_backend="
                f"{'gemini' if mode == AssistantMode.ONLINE else 'offline_stub'}"
            )

    def _run_auto_probe(self) -> None:
        if self.settings_store.mode == AssistantMode.AUTO:
            logging.getLogger("eman.gemini_backend").info("connectivity check start host=neutral timeout=3.0s")
            check_internet_async(self._on_auto_probe_done, timeout_sec=3.0)

    def _on_auto_probe_done(self, reachable: bool) -> None:
        logging.getLogger("eman.gemini_backend").info("connectivity check done reachable=%s", reachable)
        if reachable:
            self._auto_fail_count = 0
            self._auto_online_cache = True
        else:
            self._auto_fail_count += 1
            if self._auto_fail_count >= 2:
                self._auto_online_cache = False

        if self.settings_store.mode == AssistantMode.AUTO:
            self.title_bar.set_effective_online(self._auto_online_cache)
        self.brain.log_mode_decision(
            f"mode=auto check_ok={reachable} fail_count={self._auto_fail_count} "
            f"effective_online={self._auto_online_cache}"
        )

    def _on_language_changed(self, code: str) -> None:
        self.title_bar.set_language_code(code)
        self.settings_store.set_speech_language(code)
        self.stt.set_language(code)

    def _on_hologram_mode_changed(self, enabled: bool) -> None:
        self._center_stack.setCurrentIndex(0 if enabled else 1)
        self._check_perf_budget()

    def _check_perf_budget(self) -> None:
        is_simple = not self.settings_store.hologram_mode
        low_fps = self.holo_figure.fps < 40.0
        self.chat_panel.set_reduced_effects(is_simple or low_fps)

    def _on_user_send(
        self,
        text: str,
        speak_reply: bool = False,
        from_voice: bool = False,
    ) -> None:
        clean = text.strip()
        if not clean:
            return

        if from_voice and self._latency is None:
            self._latency = MessageLatency("voice", self.settings_store.mode.value, "gemini", self.brain._model_name)
        elif not from_voice:
            self._latency = MessageLatency("typed", self.settings_store.mode.value, "gemini", self.brain._model_name)
        if self._latency:
            self._latency.mark("input")
            self._latency.mark("stt_done" if from_voice else "input")
            self.holo_figure.set_latency_line("latency: pending")
            self._log_particle_fps("message input")

        self._speak_timer.stop()
        self._error_timer.stop()
        self._speak_next_reply = speak_reply
        self._last_user_text = clean
        self._last_speak_reply = speak_reply

        mode = self.settings_store.mode
        if mode == AssistantMode.OFFLINE:
            self.title_bar.set_effective_online(False)
            self.brain.log_mode_decision("mode=offline check=skipped chosen_backend=offline_stub")
            self._dispatch_user_message(clean, is_online=False, from_voice=from_voice)
        elif mode == AssistantMode.ONLINE:
            self.title_bar.set_effective_online(True)
            self.brain.log_mode_decision("mode=online check=skipped chosen_backend=gemini")
            self._dispatch_user_message(clean, is_online=True, from_voice=from_voice)
        else:
            # Auto mode: always try Gemini once even if probe cached offline; refresh probe in background
            self.brain.log_mode_decision(
                f"mode=auto probe_cached_online={self._auto_online_cache} "
                f"fail_count={self._auto_fail_count} chosen_backend=gemini"
            )
            self._dispatch_user_message(clean, is_online=True, from_voice=from_voice)

    def _dispatch_user_message(
        self, clean: str, is_online: bool, from_voice: bool
    ) -> None:
        if self._latency:
            self._latency.backend = (
                "offline_stub" if not is_online else "mock" if is_mock_brain_enabled() else "gemini"
            )
        lang_tag = detect_language_label(clean, fallback=tr_key("lang.name.english"))
        self._pending_online = is_online
        self._pending_lang = lang_tag

        display_user = tr_key("chat.you_said", text=clean) if from_voice else clean
        self.chat_store.append("user", clean, lang_tag, is_online)
        self.chat_panel.add_message(
            "user", display_user, lang_tag, is_online, raw_text=clean
        )
        self.mini_widget.set_transcript(clean)

        # Check local Windows system actions first
        outcome = self.actions.handle(clean)
        self.holo_figure.set_route_debug(self.actions.last_route)
        if outcome.handled:
            if outcome.confirm_callback is not None:
                self._pending_confirm_cb = outcome.confirm_callback
                self.confirm_overlay.open_confirm(outcome.confirm_label)
            elif outcome.is_error:
                self._on_brain_error(outcome.reply)
            else:
                self._on_brain_reply(outcome.reply)
            return

        if self.settings_store.mode == AssistantMode.AUTO:
            self._run_auto_probe()

        if not is_online:
            self._on_brain_reply(tr_key("brain.offline_local_reply"))
            return

        if is_mock_brain_enabled():
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            self._pending_meta.append((lang_tag, is_online))
            QTimer.singleShot(
                350,
                lambda c=clean: self._on_brain_reply(
                    f"[Mock] Received: {c}"
                ),
            )
            return

        if not self.brain.has_api_key():
            self._on_brain_error(tr_key("brain.no_key"))
            return

        self.state_machine.transition_to(AssistantState.THINKING, force=True)
        if self._latency:
            self._latency.mark("brain_sent")
        self._log_particle_fps("brain request sent")
        self._pending_meta.append((lang_tag, is_online))
        self._brain_request_active = True
        self.brain.generate_reply(self.chat_store.recent_context(limit=10), lang_tag)

    def _update_thinking_elapsed(self) -> None:
        if self._thinking_started_at is None:
            return
        seconds = max(0, int(time.monotonic() - self._thinking_started_at))
        self.chat_panel.set_thinking_elapsed(
            seconds,
            active=True,
            can_recover=self._brain_request_active and seconds >= 30,
        )

    def _on_stt_latency_start(self) -> None:
        if self._latency is None:
            self._latency = MessageLatency("voice", self.settings_store.mode.value, "gemini", self.brain._model_name)

    def _on_stt_latency_transcribe(self) -> None:
        if self._latency:
            self._latency.mark("voice_eos")
            self._latency.mark("stt_start")

    def _on_brain_first_chunk(self) -> None:
        if self._latency:
            self._latency.mark("brain_first")

    def _on_brain_retry(self, reason: str) -> None:
        if self._latency:
            self._latency.retries += 1
        if reason == "fallback":
            logging.getLogger("eman.gemini_backend").info("latency fallback switch observed")

    def _on_tts_audio_latency(self, _level: float) -> None:
        if self._latency:
            self._latency.mark("tts_first")

    def _log_particle_fps(self, reason: str) -> None:
        fps = self.holo_figure.fps
        logging.getLogger("eman.gemini_backend").info("particle_fps=%.1f state=%s reason=%s", fps, self.state_machine.state.value, reason)

    def _on_cancel_brain(self) -> None:
        self._retry_after_cancel = False
        self._brain_request_active = False
        self.brain.cancel_current()

    def _on_brain_cancelled(self) -> None:
        self._brain_request_active = False
        if self._pending_meta:
            self._pending_meta.popleft()
        if not self._retry_after_cancel:
            self.chat_panel.add_message(
                "eman", tr_key("brain.cancelled"), tr_key("lang.name.english"), False
            )
        self._finish_latency()
        self.state_machine.transition_to(AssistantState.READY, force=True)
        if self._retry_after_cancel:
            self._retry_after_cancel = False
            QTimer.singleShot(0, self._on_retry_last)

    def _on_retry_last(self) -> None:
        if self._last_user_text:
            if self.brain.is_busy:
                self._retry_after_cancel = True
                self.brain.cancel_current()
                return
            self._on_user_send(
                self._last_user_text,
                speak_reply=self._last_speak_reply,
                from_voice=False,
            )

    def _apply_voice_settings(self) -> None:
        self.stt.set_device(self.settings_store.mic_device)
        self.stt.set_language(self.settings_store.speech_language)
        self.stt.set_noise_threshold(self.settings_store.noise_threshold)
        self.wake_word.set_sensitivity(self.settings_store.wake_sensitivity)
        self.tts.set_volume(self.settings_store.tts_volume)
        self._elevenlabs_tts.set_custom_voices(
            self.settings_store.voice_id_en,
            self.settings_store.voice_id_ur,
        )
        self._sync_hands_free_ui()

    def _load_female_voices_async(self) -> None:
        if not self._elevenlabs_tts.has_api_key:
            return

        class _VoiceFetchSignals(QObject):
            done = Signal(list)

        class _VoiceFetchTask(QRunnable):
            def __init__(self, tts_obj: ElevenLabsTTS) -> None:
                super().__init__()
                self._tts = tts_obj
                self.signals = _VoiceFetchSignals()

            def run(self) -> None:
                self.signals.done.emit(self._tts.fetch_female_voices())

        task = _VoiceFetchTask(self._elevenlabs_tts)
        self._voice_fetch_task = task
        task.signals.done.connect(self.settings_panel.set_female_voices)
        QThreadPool.globalInstance().start(task)

    def _on_voice_test(self) -> None:
        if self.tts.is_speaking:
            self.tts.cancel()
            return
        if not self._is_tts_allowed():
            return
        self.tts.speak(tr_key("tts.sample_text"), tr_key("lang.name.english"))

    def _is_tts_allowed(self) -> bool:
        return self.settings_store.get_voice_replies(self._elevenlabs_tts.has_api_key)

    def _on_tts_error(self, msg: str) -> None:
        self.chat_panel.add_message("eman", msg, tr_key("lang.name.english"), False, is_error=True)

    def _sync_hands_free_ui(self) -> None:
        hf_on = self.settings_store.hands_free and self.settings_store.get_permission("microphone")
        hf_muted = self.settings_store.hands_free_muted
        self.title_bar.set_hands_free_status(hf_on, hf_muted)
        self.status_pill.set_hands_free(hf_on and not hf_muted)
        self._sync_wake_pause()

    def _sync_wake_pause(self) -> None:
        can_listen = (
            self.settings_store.hands_free
            and not self.settings_store.hands_free_muted
            and self.settings_store.get_permission("microphone")
            and self.state_machine.state == AssistantState.READY
            and not self.stt.is_testing
            and not self._post_tts_resume_timer.isActive()
        )
        self.wake_word.set_paused(not can_listen)

    def _on_mic_test_toggled(self, active: bool) -> None:
        if active:
            self.wake_word.set_paused(True)
            self.stt.start_mic_test()
        else:
            self.stt.stop_mic_test()
            self._sync_wake_pause()

    def _on_tts_started(self) -> None:
        if self._latency:
            self._latency.mark("tts_sent")
        self._post_tts_resume_timer.stop()
        self.stt.set_muted(True)
        self.state_machine.transition_to(AssistantState.SPEAKING, force=True)

    def _on_tts_finished(self) -> None:
        if self._latency:
            self._latency.mark("tts_done")
            self._finish_latency()
        self.stt.set_muted(False)
        self.state_machine.transition_to(AssistantState.READY, force=True)
        self._post_tts_resume_timer.start()

    def _on_post_tts_ready(self) -> None:
        # In hands-free mode, automatically open a follow-up listening window so user
        # doesn't have to repeat "Eman" for every message.
        can_followup = (
            self.settings_store.hands_free
            and not self.settings_store.hands_free_muted
            and self.settings_store.get_permission("microphone")
            and self.state_machine.state == AssistantState.READY
            and not self.stt.is_listening
            and not self.stt.is_testing
            and not self.tts.is_speaking
        )
        if can_followup:
            self.wake_word.set_paused(True)
            self.stt.start_listening(quiet_on_silence=True)
        else:
            self._sync_wake_pause()

    def _on_mic_toggled(self) -> None:
        if self.tts.is_speaking:
            self.tts.cancel()
            self.state_machine.transition_to(AssistantState.READY, force=True)
            return
        if not self.settings_store.get_permission("microphone"):
            self._on_brain_error(tr_key("voice.mic_denied"))
            return
        self.wake_word.set_paused(True)
        if self.stt.is_listening:
            self.stt.stop_listening()
        else:
            self.stt.start_listening()

    def _on_wake_detected(self, simulated: bool = False) -> None:
        if not simulated and not self.settings_store.hands_free:
            return
        if not self.settings_store.get_permission("microphone"):
            return
        if self.state_machine.state != AssistantState.READY or self.stt.is_listening:
            return
        self._latency = MessageLatency("wake", self.settings_store.mode.value, "gemini", self.brain._model_name)
        self._latency.mark("wake_accepted")
        if simulated:
            play_wake_chime()
        self._wake_count += 1
        self.holo_figure.set_wake_debug(self._last_wake_score, self._wake_count)
        self.wake_word.set_paused(True)
        self.tts.cancel()
        self.stt.start_listening()

    def _on_wake_command(self, command: str) -> None:
        if not self.settings_store.hands_free or not self.settings_store.get_permission("microphone"):
            return
        if self.state_machine.state != AssistantState.READY:
            return
        self._latency = MessageLatency("wake", self.settings_store.mode.value, "gemini", self.brain._model_name)
        self._latency.mark("wake_accepted")
        self._wake_count += 1
        self.holo_figure.set_wake_debug(self._last_wake_score, self._wake_count)
        self.wake_word.set_paused(True)
        self.tts.cancel()
        self._on_user_send(command, speak_reply=True, from_voice=True)

    def _on_wake_score(self, score: float) -> None:
        self._last_wake_score = score
        self.holo_figure.set_wake_debug(score, self._wake_count)

    def _on_permission_changed(self, key: str, _enabled: bool) -> None:
        if key == "microphone":
            self._sync_hands_free_ui()

    def _on_stt_stopped(self) -> None:
        if self.state_machine.state == AssistantState.LISTENING:
            self.state_machine.transition_to(AssistantState.READY, force=True)
        self._sync_wake_pause()

    def _on_power_reset(self) -> None:
        self._speak_timer.stop()
        self._error_timer.stop()
        self.stt.cancel()
        self.tts.cancel()
        self.backend.power_reset()

    def _on_replay_requested(self, text: str) -> None:
        if self.tts.is_speaking:
            self.tts.cancel()
            return
        if not self._is_tts_allowed():
            return
        is_offline = self.settings_store.mode == AssistantMode.OFFLINE or (
            self.settings_store.mode == AssistantMode.AUTO and not self._auto_online_cache
        )
        if is_offline and not is_mock_tts_enabled():
            self.chat_panel.add_message("eman", tr_key("tts.offline_note"), tr_key("lang.name.english"), False)
            return
        if not self.tts.speak(text, self._pending_lang):
            self.backend.replay_message(text)

    def _on_confirm_accepted(self) -> None:
        cb = self._pending_confirm_cb
        self._pending_confirm_cb = None
        if cb is not None:
            result = cb()
            self._on_brain_reply(result)

    def _on_confirm_cancelled(self) -> None:
        if self._pending_confirm_cb is not None:
            self._pending_confirm_cb = None
            self._on_brain_reply(tr_key("action.cancelled"))

    def _on_brain_reply(self, reply: str) -> None:
        self._brain_request_active = False
        if self._pending_meta:
            lang_tag, is_online = self._pending_meta.popleft()
        else:
            lang_tag, is_online = self._pending_lang, self._pending_online

        clean_reply, tag_name, tag_params = extract_action_tag(reply)
        if tag_name is not None:
            outcome = self.actions.execute_tag(tag_name, tag_params)
            if outcome.handled:
                if outcome.confirm_callback is not None:
                    self._pending_confirm_cb = outcome.confirm_callback
                    self.confirm_overlay.open_confirm(outcome.confirm_label)
                elif not clean_reply:
                    clean_reply = outcome.reply

        display_text = clean_reply or reply
        if self._latency:
            self._latency.mark("brain_done")
        self.chat_store.append("eman", display_text, lang_tag, is_online)
        self.chat_panel.add_message("eman", display_text, lang_tag, is_online)
        if self._latency:
            self._latency.mark("reply_rendered")
        should_speak = self._speak_next_reply
        self._speak_next_reply = False
        if self.brain.is_busy:
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            return
        if should_speak and self._is_tts_allowed():
            if not is_online and not is_mock_tts_enabled():
                self.chat_panel.add_message(
                    "eman", tr_key("tts.offline_note"), tr_key("lang.name.english"), False
                )
            elif self.tts.speak(display_text, lang_tag):
                return
        self._finish_latency()
        self.state_machine.transition_to(AssistantState.SPEAKING, force=True)
        duration_ms = max(1000, min(4000, 900 + len(display_text) * 22))
        self._speak_timer.start(duration_ms)

    def _on_brain_error(self, error_msg: str) -> None:
        self._brain_request_active = False
        if self._pending_meta:
            self._pending_meta.popleft()
        self.chat_panel.add_message(
            "eman", error_msg, tr_key("lang.name.english"), False, is_error=True
        )
        self._finish_latency()
        if self.brain.is_busy:
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            return
        self.state_machine.transition_to(AssistantState.ERROR, force=True)
        self._error_timer.start(1600)

    def _enter_floating_mode(self) -> None:
        self.hide()
        self.mini_widget.show_floating()

    def _exit_floating_mode(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_message_received(self, sender: str, text: str, language: str, is_online: bool) -> None:
        self.chat_panel.add_message(sender, text, language, is_online)
        if sender == "user":
            self.mini_widget.set_transcript(text)

    def _on_state_changed(self, old: AssistantState, new: AssistantState) -> None:
        logging.getLogger("eman.gemini_backend").info("state: %s -> %s", old.value, new.value)
        if new == AssistantState.THINKING:
            if old != AssistantState.THINKING or self._thinking_started_at is None:
                self._thinking_started_at = time.monotonic()
                self.chat_panel.set_thinking_elapsed(0, active=True)
                self._thinking_elapsed_timer.start()
            self._update_thinking_elapsed()
            self._log_particle_fps("thinking")
        elif old == AssistantState.THINKING:
            self._thinking_elapsed_timer.stop()
            self._thinking_started_at = None
            self.chat_panel.set_thinking_elapsed(0, active=False)
        self.holo_figure.set_state(new)
        self.simple_orb.set_state(new)
        self.status_pill.set_state(new)
        self.mini_widget.set_state(new)
        self.chat_panel.set_listening(new == AssistantState.LISTENING)
        self.chat_panel.set_thinking_active(new == AssistantState.THINKING)

        if old == AssistantState.SPEAKING and new == AssistantState.READY:
            self._post_tts_resume_timer.start()
        self._sync_wake_pause()

    def _finish_latency(self) -> None:
        if self._latency is None:
            return
        self._last_latency_line = self._latency.summary()
        self.holo_figure.set_latency_line(self._last_latency_line)
        self._latency = None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._auto_probe_timer.stop()
        self.wake_word.stop()
        self.stt.cancel()
        self.tts.cancel()
        self.audio_hub.close()
        super().closeEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "settings_panel") and self.settings_panel.isVisible():
            self.settings_panel.setGeometry(self.rect())
        if hasattr(self, "confirm_overlay") and self.confirm_overlay.isVisible():
            self.confirm_overlay.setGeometry(self.rect())

    # ------------------------------------------------------------------
    # Painting: HUD grid, outer chamfer border, and 4 elbow connectors
    # ------------------------------------------------------------------

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Base dark background
        painter.fillRect(self.rect(), qcolor(Colors.BG_DARK, 255))

        # Subtle HUD grid
        painter.setPen(QPen(qcolor(Colors.CYAN, 11), 1.0))
        step = 36
        for x in range(0, self.width(), step):
            painter.drawLine(x, 0, x, self.height())
        for y in range(0, self.height(), step):
            painter.drawLine(0, y, self.width(), y)

        # Outer chamfered window border
        win_rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
        win_path = chamfer_path(win_rect, Metrics.CHAMFER_LG)
        painter.setPen(QPen(qcolor(Colors.CYAN, 40), 4.0))
        painter.drawPath(win_path)
        painter.setPen(QPen(qcolor(Colors.CYAN, 165), 1.4))
        painter.drawPath(win_path)

        # Glowing elbow connector lines from each NodeButton to _holo_frame
        frame_tl = self._holo_frame.mapTo(self, self._holo_frame.rect().topLeft())
        target_x = float(frame_tl.x()) + 2.0
        frame_mid_y = float(frame_tl.y()) + self._holo_frame.height() * 0.44
        target_offsets = (-52.0, -18.0, 18.0, 52.0)

        for (btn, color_hex), dy in zip(self._nodes, target_offsets):
            start = btn.right_anchor_in(self)
            end = QPointF(target_x, frame_mid_y + dy)
            mid_x = start.x() + 18.0
            elbow = QPointF(mid_x, start.y())
            diag_end = QPointF(min(target_x - 10.0, mid_x + 24.0), end.y())

            line_path = QPainterPath()
            line_path.moveTo(start)
            line_path.lineTo(elbow)
            line_path.lineTo(diag_end)
            line_path.lineTo(end)

            painter.setPen(QPen(qcolor(color_hex, 65), 4.2))
            painter.drawPath(line_path)
            painter.setPen(QPen(qcolor(color_hex, 225), 1.6))
            painter.drawPath(line_path)

        painter.end()

    # ------------------------------------------------------------------
    # Windows native resize border hit-testing (keeps snap & resize working)
    # ------------------------------------------------------------------

    def nativeEvent(self, event_type: bytes, message: int) -> tuple[bool, int]:  # noqa: N802
        if event_type == b"windows_generic_MSG" and not self.isMaximized():
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0084:  # WM_NCHITTEST
                gpos = self.mapFromGlobal(self.cursor().pos())
                gx, gy = gpos.x(), gpos.y()
                w, h = self.width(), self.height()
                m = self._RESIZE_MARGIN

                left = gx < m
                right = gx >= w - m
                top = gy < m
                bottom = gy >= h - m

                if top and left:
                    return True, 13  # HTTOPLEFT
                if top and right:
                    return True, 14  # HTTOPRIGHT
                if bottom and left:
                    return True, 16  # HTBOTTOMLEFT
                if bottom and right:
                    return True, 17  # HTBOTTOMRIGHT
                if left:
                    return True, 10  # HTLEFT
                if right:
                    return True, 11  # HTRIGHT
                if top:
                    return True, 12  # HTTOP
                if bottom:
                    return True, 15  # HTBOTTOM
        return super().nativeEvent(event_type, message)
