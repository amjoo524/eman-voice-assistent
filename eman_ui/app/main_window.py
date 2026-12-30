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
    QFileDialog,
    QHBoxLayout,
    QGridLayout,
    QMainWindow,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.confirm_overlay import ConfirmOverlay
from app.memory_panel import MemoryPanel
from app.mini_widget import FloatingMiniWidget
from app.settings_panel import SettingsPanel
from core.actions import ActionRouter, extract_action_tag
from core.audio_hub import AudioInputHub
from core.chat_store import ChatStore, detect_language_label
from core.session_store import ChatSessionStore
from core.connectivity import check_internet_async
from core.elevenlabs_tts import ElevenLabsTTS, is_mock_tts_enabled
from core.gemini_backend import GeminiBackend, is_mock_brain_enabled
from core.latency import MessageLatency
from core.memory_store import MemoryStore
from core.mock_backend import MockBackend
from core.settings_store import SettingsStore
from core.state_machine import AssistantMode, AssistantState, StateMachine
from core.strings_en import tr_key
from core.tts_provider import NullTTS, TTSProvider
from core.voice_stt import VoiceSTT, _close_stt_log_handlers
from core.voice_tts import VoiceTTS
from core.whatsapp_service import WhatsAppController, _close_whatsapp_log_handlers
from core.whatsapp_store import WhatsAppStore, parse_reminder_datetime
from core.wake_word import WakeWordService, play_wake_chime
from theme.theme import Colors, Metrics, chamfer_path, qcolor
from widgets.chat_panel import ChatPanel
from widgets.dashboard import (
    ComingSoonPanel,
    MyWorldCard,
    NavigationCard,
    PortraitWidget,
    StatePill,
    SuggestionsBar,
    TitleBar,
)
from widgets.holo_figure import HoloFigureWidget
from widgets.orb_simple import SimpleOrbWidget
from widgets.panels import Card


class _CenterHoloFrame(Card):
    """Chamfered center panel hosting the selected visualizer."""

    def __init__(self, child: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent, chamfered=True, rounded=False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            Metrics.CENTER_INSET_X, Metrics.CENTER_INSET_Y,
            Metrics.CENTER_INSET_X, Metrics.CENTER_INSET_Y,
        )
        layout.addWidget(child)


class _VoiceHubContainer(QWidget):
    """Hosts the 4 compact nav nodes, short animated circuit wires, and compact voice box."""

    def __init__(
        self,
        nav_widget: QWidget,
        nodes: list[NavigationCard],
        center_host: QWidget,
        holo_frame: QWidget,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._nodes = nodes
        self._holo_frame = holo_frame
        self._pulse_phase = 0.0
        self._pulse_step = 0.016
        self._is_active = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch(1)
        layout.addWidget(nav_widget, alignment=Qt.AlignmentFlag.AlignVCenter)
        layout.addSpacing(88)
        layout.addWidget(center_host, alignment=Qt.AlignmentFlag.AlignVCenter)

        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(33)
        self._pulse_timer.timeout.connect(self._advance_pulse)
        self._pulse_timer.start()

    def set_assistant_state(self, state: AssistantState) -> None:
        self._is_active = state in (
            AssistantState.LISTENING,
            AssistantState.THINKING,
            AssistantState.SPEAKING,
        )
        self._pulse_step = 0.030 if self._is_active else 0.016

    def stop_animation(self) -> None:
        self._pulse_timer.stop()

    def _advance_pulse(self) -> None:
        self._pulse_phase = (self._pulse_phase + self._pulse_step) % 1.0
        if self.isVisible():
            self.update()

    def paintEvent(self, event: object) -> None:  # noqa: N802
        if not self._nodes or not self._holo_frame.isVisible():
            return
        frame_tl = self._holo_frame.mapTo(self, self._holo_frame.rect().topLeft())
        frame_x = float(frame_tl.x()) + 2.0
        frame_cy = float(frame_tl.y()) + self._holo_frame.height() / 2.0

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        offsets = (-12.0, -4.0, 4.0, 12.0)
        for idx, card in enumerate(self._nodes):
            if not card.isVisible():
                continue
            accent = getattr(card, "accent_color", Colors.CYAN)
            start_pt = card.mapTo(self, QPointF(card.width() - 5.5, card.height() / 2.0))
            sx, sy = float(start_pt.x()), float(start_pt.y())
            ey = frame_cy + offsets[idx % len(offsets)]
            ex = frame_x
            gap = max(18.0, ex - sx)
            dy = abs(ey - sy)
            # Short 45-degree chamfered circuit trace matching the Stonic reference
            diag = min(dy, gap * 0.45)
            mid1_x = sx + (gap - diag) * 0.42
            mid2_x = mid1_x + diag

            path = QPainterPath(QPointF(sx, sy))
            path.lineTo(mid1_x, sy)
            path.lineTo(mid2_x, ey)
            path.lineTo(ex, ey)

            # Soft outer glow + crisp core trace
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(qcolor(accent, 42), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path)
            painter.setPen(QPen(qcolor(accent, 210), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path)

            # Animated electric current pulse traveling from card -> voice box
            t_head = (self._pulse_phase + idx * 0.23) % 1.0
            for tail_idx, (offset_t, radius, alpha) in enumerate(((0.08, 1.8, 90), (0.04, 2.4, 155), (0.0, 3.2, 245))):
                t = max(0.0, min(1.0, t_head - offset_t))
                pt = path.pointAtPercent(t)
                painter.setPen(Qt.PenStyle.NoPen)
                if tail_idx == 2:
                    halo_alpha = 135 if self._is_active else 95
                    painter.setBrush(qcolor(accent, halo_alpha))
                    painter.drawEllipse(pt, 5.5, 5.5)
                    painter.setBrush(qcolor("#FFFFFF", 235))
                    painter.drawEllipse(pt, 2.0, 2.0)
                else:
                    painter.setBrush(qcolor(accent, alpha))
                    painter.drawEllipse(pt, radius, radius)

            # Glowing junction dot on the horizontal segment and at the box port
            dot_x = sx + (mid1_x - sx) * 0.55
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(qcolor(accent, 85))
            painter.drawEllipse(QPointF(dot_x, sy), 3.0, 3.0)
            painter.setBrush(qcolor(accent, 240))
            painter.drawEllipse(QPointF(dot_x, sy), 1.4, 1.4)

            painter.setBrush(qcolor(accent, 90))
            painter.drawEllipse(QPointF(ex, ey), 3.6, 3.6)
            painter.setBrush(qcolor(accent, 245))
            painter.drawEllipse(QPointF(ex, ey), 1.6, 1.6)

        painter.end()


class MainWindow(QMainWindow):
    """Frameless Eman dashboard with Windows drag/snap support."""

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
        self.setMinimumSize(Metrics.MIN_WINDOW_WIDTH, Metrics.MIN_WINDOW_HEIGHT)

        # Shared settings, state machine, chat store, and backends
        self.settings_store = SettingsStore(self._base_dir / "settings.json", self)
        self.state_machine = StateMachine(AssistantState.READY, self)
        self.chat_store = ChatStore(self._base_dir / "chat_history.json", max_history=200)
        self.session_store = ChatSessionStore(
            self._base_dir / "chat_sessions",
            legacy_history_path=self._base_dir / "chat_history.json",
        )
        self.backend = MockBackend(self.state_machine, self)
        self.brain = GeminiBackend(self._base_dir, self)
        self.audio_hub = AudioInputHub()
        self.stt = VoiceSTT(audio_hub=self.audio_hub, parent=self)
        self._elevenlabs_tts = ElevenLabsTTS(self._base_dir, self)
        self._offline_tts = VoiceTTS(self)
        self.tts: TTSProvider = (
            self._elevenlabs_tts
            if self._elevenlabs_tts.is_available
            else (self._offline_tts if self._offline_tts.is_available else NullTTS(self))
        )
        self.wake_word = WakeWordService(audio_hub=self.audio_hub, parent=self)
        self.memory_store = MemoryStore(self._base_dir / "memory.db")
        self.whatsapp_store = WhatsAppStore(self._base_dir / "whatsapp.db")
        self.actions = ActionRouter(self.settings_store, memory_store=self.memory_store)
        self.whatsapp = WhatsAppController(
            log_path=self._base_dir / "logs" / "eman.log",
            store=self.whatsapp_store,
            parent=self,
        )
        self._pending_whatsapp_to: str = ""
        self._pending_whatsapp_msg: str = ""
        self._pending_whatsapp_need_recipient: bool = False
        self._pending_whatsapp_ambiguous: tuple[list[str], str, str] | None = None
        self._last_whatsapp_contact: str = ""
        self._pending_whatsapp_file_to: str = ""
        self._pending_file_write: tuple[str, str] | None = None
        self._wake_count = 0
        self._last_wake_score = 0.0
        self._pending_confirm_cb = None
        self._pending_online = False
        self._pending_lang = tr_key("lang.name.english")
        self._pending_meta: deque[tuple[str, bool] | tuple[str, bool, str]] = deque()
        self._last_request_session_id: str = ""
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
        self._reply_source = "gemini"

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
        outer.setContentsMargins(
            Metrics.OUTER_MARGIN, Metrics.OUTER_MARGIN,
            Metrics.OUTER_MARGIN, Metrics.OUTER_BOTTOM_MARGIN,
        )
        outer.setSpacing(0)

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

        # 2. Reference layout: navigation/center/world on the left, chat on the right.
        outer.addSpacing(Metrics.TITLE_BODY_GAP)
        body = QWidget(root)
        body_grid = QGridLayout(body)
        body_grid.setContentsMargins(0, 0, 0, 0)
        body_grid.setHorizontalSpacing(Metrics.PANEL_GAP)
        body_grid.setVerticalSpacing(Metrics.PANEL_GAP)
        body_grid.setColumnStretch(0, Metrics.LAYOUT_LEFT_STRETCH)
        body_grid.setColumnStretch(1, Metrics.LAYOUT_CENTER_STRETCH)
        body_grid.setColumnStretch(2, Metrics.LAYOUT_CHAT_STRETCH)
        body_grid.setRowStretch(0, Metrics.LAYOUT_TOP_STRETCH)
        body_grid.setRowStretch(1, Metrics.LAYOUT_WORLD_STRETCH)

        nav = QWidget(body)
        nav_layout = QVBoxLayout(nav)
        self._nav_layout = nav_layout
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(Metrics.NAV_REGULAR_GAP)
        self._node_memory = NavigationCard(
            tr_key("nav.memory"), tr_key("nav.memory.subtitle"), "brain", nav,
            accent_color=Colors.CYAN,
        )
        self._node_skills = NavigationCard(
            tr_key("nav.skills"), tr_key("nav.skills.subtitle"), "code", nav,
            accent_color=Colors.GREEN,
        )
        self._node_character = NavigationCard(
            tr_key("nav.character"), tr_key("nav.character.subtitle"), "user", nav,
            accent_color=Colors.RED,
        )
        self._node_settings = NavigationCard(
            tr_key("nav.settings"), tr_key("nav.settings.subtitle"), "gear", nav,
            accent_color=Colors.ICE_BLUE,
        )
        self._nodes = [self._node_memory, self._node_skills, self._node_character, self._node_settings]
        for card in self._nodes:
            nav_layout.addWidget(card)

        self._center_stack = QStackedWidget(body)
        self.portrait_widget = PortraitWidget(self._assets_dir / "portrait.png", self._center_stack)
        self.holo_figure = HoloFigureWidget(
            silhouette_path=self._assets_dir / "silhouette.png", parent=self._center_stack
        )
        self.simple_orb = SimpleOrbWidget(self._center_stack)
        self._center_stack.addWidget(self.portrait_widget)
        self._center_stack.addWidget(self.holo_figure)
        self._center_stack.addWidget(self.simple_orb)
        self._apply_center_display()
        self._holo_frame = _CenterHoloFrame(self._center_stack, body)
        self.status_pill = StatePill(body)
        status_wrap = QWidget(body)
        status_layout = QVBoxLayout(status_wrap)
        status_layout.setContentsMargins(0, 0, 0, Metrics.STATUS_BOTTOM_MARGIN)
        status_layout.addStretch(1)
        status_layout.addWidget(self.status_pill, alignment=Qt.AlignmentFlag.AlignHCenter)
        center_overlay = QGridLayout()
        center_overlay.setContentsMargins(0, 0, 0, 0)
        center_overlay.addWidget(self._holo_frame, 0, 0)
        center_overlay.addWidget(status_wrap, 0, 0, alignment=Qt.AlignmentFlag.AlignBottom)
        center_host = QWidget(body)
        center_host.setLayout(center_overlay)
        center_host.setFixedSize(310, 275)
        center_host.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self._voice_hub = _VoiceHubContainer(nav, self._nodes, center_host, self._holo_frame, body)
        self._body_grid = body_grid
        body_grid.addWidget(self._voice_hub, 0, 0, 1, 2)

        self.chat_panel = ChatPanel(body)
        self.chat_panel.send_text.connect(self._on_user_send)
        self.chat_panel.mic_tapped.connect(self._on_mic_toggled)
        self.chat_panel.replay_requested.connect(self._on_replay_requested)
        self.chat_panel.cancel_requested.connect(self._on_cancel_brain)
        self.chat_panel.retry_requested.connect(self._on_retry_last)
        if hasattr(self.chat_panel, "clear_chat_requested"):
            self.chat_panel.clear_chat_requested.connect(self._on_clear_chat_requested)
        if hasattr(self.chat_panel, "new_chat_requested"):
            self.chat_panel.new_chat_requested.connect(self._on_new_chat_session)
            self.chat_panel.history_requested.connect(self._on_open_history_popover)
            self.chat_panel.expand_toggled.connect(self._on_chat_expand_toggled)
            self.chat_panel.collapse_toggled.connect(self._on_chat_collapse_toggled)
            self.chat_panel.history_popover.session_selected.connect(self._on_select_chat_session)
            self.chat_panel.history_popover.session_renamed.connect(self._on_rename_chat_session)
            self.chat_panel.history_popover.session_deleted.connect(self._on_delete_chat_session)
            self.chat_panel.history_popover.search_changed.connect(self._on_search_chat_sessions)
            self._wire_console()
        self.chat_panel.notes_panel.set_text(self.settings_store.notes)
        self.chat_panel.notes_panel.notes_changed.connect(self.settings_store.set_notes)
        self.chat_panel.set_replay_enabled(self.tts.is_available)
        body_grid.addWidget(self.chat_panel, 0, 2, 2, 1)

        self.info_card = MyWorldCard(self._assets_dir / "world.jpg", body)
        self.info_card.mode_selected.connect(self.settings_store.set_mode)
        self.info_card.language_selected.connect(self.settings_store.set_language)
        body_grid.addWidget(self.info_card, 1, 0, 1, 2)
        outer.addWidget(body, stretch=1)

        # 3. Bottom Suggestions Bar
        outer.addSpacing(Metrics.BODY_SUGGESTION_GAP)
        self.suggestions_bar = SuggestionsBar(self._base_dir / "config" / "suggestions.json", root)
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
        self.coming_soon_panel = ComingSoonPanel(self)
        self.memory_panel = MemoryPanel(
            self.settings_store, self.memory_store, self.chat_store, parent=self
        )
        self._node_memory.clicked.connect(self.memory_panel.open_panel)
        self._node_skills.clicked.connect(
            lambda: self.coming_soon_panel.open_for(tr_key("nav.skills"))
        )
        self._node_character.clicked.connect(
            lambda: self.coming_soon_panel.open_for(tr_key("nav.character"))
        )
        self.settings_panel.mic_test_toggled.connect(self._on_mic_test_toggled)
        self.settings_panel.voice_test_requested.connect(self._on_voice_test)
        self.settings_panel.reset_assistant_requested.connect(self._on_power_reset)
        self.settings_panel.floating_requested.connect(self._enter_floating_mode)
        self.settings_store.voice_settings_changed.connect(self._apply_voice_settings)
        self._apply_voice_settings()
        self._load_female_voices_async()

        self.confirm_overlay = ConfirmOverlay(self)
        self.backend.confirm_requested.connect(self.confirm_overlay.open_confirm)
        self.confirm_overlay.confirmed.connect(self._on_confirm_accepted)
        self.confirm_overlay.cancelled.connect(self._on_confirm_cancelled)

        self.whatsapp.status_changed.connect(self._on_whatsapp_status)
        self.whatsapp.ready_to_confirm.connect(self._on_whatsapp_ready_to_confirm)
        self.whatsapp.ambiguous_contacts.connect(self._on_whatsapp_ambiguous)
        self.whatsapp.message_sent.connect(self._on_whatsapp_sent)
        self.whatsapp.chat_opened.connect(self._on_whatsapp_chat_opened)
        self.whatsapp.unread_fetched.connect(self._on_whatsapp_unread_fetched)
        self.whatsapp.messages_read.connect(self._on_whatsapp_messages_read)
        self.whatsapp.file_ready_to_confirm.connect(self._on_whatsapp_file_ready)
        self.whatsapp.cancelled.connect(self._on_whatsapp_cancelled)
        self.whatsapp.failed.connect(self._on_brain_error)

        self._wa_reminder_timer = QTimer(self)
        self._wa_reminder_timer.setInterval(15000)
        self._wa_reminder_timer.timeout.connect(self._check_whatsapp_reminders_and_schedules)
        self._wa_reminder_timer.start()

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
        self.settings_store.center_display_changed.connect(self._on_center_display_changed)
        self.info_card.set_mode(self.settings_store.mode, self._auto_online_cache)
        self.info_card.set_language(self.settings_store.language_code)
        self.title_bar.set_status_mode(self.settings_store.mode)
        self.title_bar.set_language_code(self.settings_store.language_code)
        self._on_mode_changed(self.settings_store.mode)
        self._on_language_changed(self.settings_store.language_code)
        self._on_hologram_mode_changed(self.settings_store.hologram_mode)
        self.title_bar.set_hologram_mode(self.settings_store.hologram_mode)

        # Wire state machine, mock mic/audio, and Gemini brain signals
        self.state_machine.state_changed.connect(self._on_state_changed)
        self.backend.mic_level_changed.connect(self.holo_figure.set_mic_level)
        self.backend.mic_level_changed.connect(self.portrait_widget.set_audio_level)
        self.backend.audio_level_changed.connect(self.holo_figure.set_audio_level)
        self.backend.audio_level_changed.connect(self.portrait_widget.set_audio_level)
        self.backend.mic_level_changed.connect(self.simple_orb.set_mic_level)
        self.backend.audio_level_changed.connect(self.simple_orb.set_audio_level)
        self.backend.mic_level_changed.connect(self.mini_widget.holo_figure.set_mic_level)
        self.backend.audio_level_changed.connect(self.mini_widget.holo_figure.set_audio_level)
        self.backend.message_received.connect(self._on_message_received)

        self.brain.reply_ready.connect(self._on_brain_reply)
        self.brain.error_occurred.connect(self._on_brain_error)
        self.brain.request_cancelled.connect(self._on_brain_cancelled)
        self.brain.first_chunk.connect(self._on_brain_first_chunk)
        self.brain.chunk_received.connect(self._on_brain_chunk)
        self.brain.retry_occurred.connect(self._on_brain_retry)
        if hasattr(self.brain, "backend_used"):
            self.brain.backend_used.connect(self._on_brain_backend_used)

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
        self.stt.mic_level_changed.connect(self.portrait_widget.set_audio_level)
        self.stt.mic_level_changed.connect(self.simple_orb.set_mic_level)
        self.stt.mic_level_changed.connect(self.mini_widget.holo_figure.set_mic_level)
        self.stt.mic_level_changed.connect(self.settings_panel.set_mic_level)
        self.stt.transcript_ready.connect(
            lambda txt: self._on_user_send(txt, speak_reply=True, from_voice=True)
        )
        self.stt.error_occurred.connect(self._on_brain_error)

        for tts_provider in {self.tts, self._offline_tts}:
            tts_provider.speaking_started.connect(self._on_tts_started)
            tts_provider.first_audio_played.connect(self._on_tts_audio_latency)
            tts_provider.speaking_finished.connect(self._on_tts_finished)
            tts_provider.audio_level_changed.connect(self.holo_figure.set_audio_level)
            tts_provider.audio_level_changed.connect(self.portrait_widget.set_audio_level)
            tts_provider.audio_level_changed.connect(self.simple_orb.set_audio_level)
            tts_provider.audio_level_changed.connect(self.mini_widget.holo_figure.set_audio_level)
            tts_provider.error_occurred.connect(self._on_tts_error)
        self.tts.usage_updated.connect(self.settings_panel.set_tts_usage)
        self.tts.urdu_fallback_changed.connect(self.settings_panel.set_urdu_fallback)

        # Hands-free wake word ("Say 'Eman'")
        self.wake_word.wake_detected.connect(self._on_wake_detected)
        self.wake_word.command_detected.connect(self._on_wake_command)
        self.wake_word.score_updated.connect(self._on_wake_score)
        self.settings_store.permission_changed.connect(self._on_permission_changed)
        self._sync_hands_free_ui()
        self.wake_word.start()

        # Load persisted active session messages (or show SYSTEM READY empty state)
        active_sess = self.session_store.active_session
        if active_sess.messages:
            self.chat_panel.load_history(active_sess.messages)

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
        elif not (self.brain.can_answer() if hasattr(self.brain, "can_answer") else self.brain.has_api_key()):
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

        self._new_chat_sc = QShortcut(QKeySequence("Ctrl+N"), self)
        self._new_chat_sc.activated.connect(self._on_new_chat_session)
        self._history_sc = QShortcut(QKeySequence("Ctrl+H"), self)
        self._history_sc.activated.connect(self._on_open_history_popover)
        self._console_sc = QShortcut(QKeySequence("Ctrl+`"), self)
        self._console_sc.activated.connect(self._on_toggle_console_shortcut)
        self._expand_sc = QShortcut(QKeySequence("Ctrl+E"), self)
        self._expand_sc.activated.connect(self._on_toggle_expand_shortcut)
        self._esc_sc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_sc.activated.connect(self._on_escape_pressed)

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
        self.info_card.set_mode(mode, self._auto_online_cache)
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
            self.info_card.set_effective_online(self._auto_online_cache)
        self.brain.log_mode_decision(
            f"mode=auto check_ok={reachable} fail_count={self._auto_fail_count} "
            f"effective_online={self._auto_online_cache}"
        )

    def _on_language_changed(self, code: str) -> None:
        self.title_bar.set_language_code(code)
        self.info_card.set_language(code)
        self.settings_store.set_speech_language(code)
        self.stt.set_language(code)

    def _on_hologram_mode_changed(self, enabled: bool) -> None:
        self._apply_center_display()
        self._check_perf_budget()

    def _on_center_display_changed(self, _value: str) -> None:
        self._apply_center_display()

    def _apply_center_display(self) -> None:
        if self.settings_store.center_display == "portrait":
            self._center_stack.setCurrentWidget(self.portrait_widget)
            self.portrait_widget.set_reduced(not self.settings_store.hologram_mode)
            return
        self.portrait_widget.set_reduced(True)
        selected = self.holo_figure if self.settings_store.hologram_mode else self.simple_orb
        self._center_stack.setCurrentWidget(selected)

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
        if self._is_any_tts_speaking():
            self._cancel_all_tts()
        if getattr(self.brain, "is_busy", False):
            self._retry_after_cancel = False
            self._brain_request_active = False
            self.brain.cancel_current()
            self.chat_panel.discard_streaming_message()
            if self._pending_meta:
                self._pending_meta.clear()
        self._speak_next_reply = speak_reply
        self._last_user_text = clean
        self._last_speak_reply = speak_reply

        mode = self.settings_store.mode
        if mode == AssistantMode.OFFLINE:
            self.title_bar.set_effective_online(False)
            self.info_card.set_effective_online(False)
            self.brain.log_mode_decision("mode=offline check=skipped chosen_backend=offline_stub")
            self._dispatch_user_message(clean, is_online=False, from_voice=from_voice)
        elif mode == AssistantMode.ONLINE:
            self.title_bar.set_effective_online(True)
            self.info_card.set_effective_online(True)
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

        display_user = clean
        active_sid = self.session_store.active_session_id
        self.chat_store.append(
            "user", clean, lang_tag, is_online,
            input_source="voice" if from_voice else "typed",
        )
        self.session_store.append_message(
            "user", clean, lang_tag, is_online,
            input_source="voice" if from_voice else "typed",
            session_id=active_sid,
        )
        self.chat_panel.add_message(
            "user", display_user, lang_tag, is_online, raw_text=clean,
            input_source="voice" if from_voice else "typed",
        )
        self.mini_widget.set_transcript(clean)

        # Handle pending WhatsApp follow-up (disambiguation, missing recipient, or missing message body)
        if self._pending_whatsapp_ambiguous is not None and not clean.lower().startswith(("cancel", "ruko")):
            candidates, pending_msg, orig_query = self._pending_whatsapp_ambiguous
            self._pending_whatsapp_ambiguous = None
            chosen = self._resolve_numbered_choice(clean, candidates)
            self._on_brain_reply(f"{chosen} ke liye WhatsApp message tayyar kar raha hoon...")
            self.whatsapp.select_ambiguous_candidate(chosen, pending_msg, expected_recipient=orig_query)
            return
        if (self._pending_whatsapp_need_recipient or self._pending_whatsapp_msg) and not clean.lower().startswith(("cancel", "ruko")):
            msg_body = self._pending_whatsapp_msg
            self._pending_whatsapp_msg = ""
            self._pending_whatsapp_need_recipient = False
            if msg_body:
                self._on_brain_reply(f"{clean} ke liye WhatsApp message tayyar kar raha hoon...")
                self.whatsapp.prepare_message(clean, msg_body)
            else:
                self._pending_whatsapp_to = clean
                self._on_brain_reply(f"{clean} ko kya message bhejna hai?")
            return
        if self._pending_whatsapp_to and not clean.lower().startswith(("cancel", "ruko")):
            target = self._pending_whatsapp_to
            self._pending_whatsapp_to = ""
            self._on_brain_reply(f"{target} ke liye WhatsApp message tayyar kar raha hoon...")
            self.whatsapp.prepare_message(target, clean)
            return

        # Check local Windows system actions first
        outcome = self.actions.handle(clean)
        self.holo_figure.set_route_debug(self.actions.last_route)
        if outcome.handled:
            self._reply_source = (
                "notes" if "show_tasks" in self.actions.last_route.lower() else "local command"
            )
            if self._handle_whatsapp_payload(outcome):
                return
            if outcome.confirm_callback is not None:
                self._pending_confirm_cb = outcome.confirm_callback
                self.confirm_overlay.open_confirm(outcome.confirm_label)
            elif outcome.is_error:
                self._on_brain_error(outcome.reply)
            else:
                if "remember_note" in self.actions.last_route.lower():
                    self.chat_panel.notes_panel.set_text(self.settings_store.notes)
                self._on_brain_reply(outcome.reply)
            return

        if not is_online and not getattr(self.brain, "ollama_enabled", False):
            self._reply_source = "local brain"
            self._on_brain_reply(tr_key("brain.offline_local_reply"))
            return

        if is_mock_brain_enabled():
            self._reply_source = "mock"
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            self._pending_meta.append((lang_tag, is_online))
            QTimer.singleShot(
                350,
                lambda c=clean: self._on_brain_reply(
                    f"[Mock] Received: {c}"
                ),
            )
            return

        self._reply_source = "ollama" if getattr(self.brain, "ollama_enabled", False) else "gemini"

        can_reply = self.brain.can_answer() if hasattr(self.brain, "can_answer") else self.brain.has_api_key()
        if not can_reply:
            self._on_brain_error(tr_key("brain.no_key"))
            return

        self.state_machine.transition_to(AssistantState.THINKING, force=True)
        if self._latency:
            self._latency.mark("brain_sent")
        self._log_particle_fps("brain request sent")
        self._pending_meta.append((lang_tag, is_online, self.session_store.active_session_id))
        self._last_request_session_id = self.session_store.active_session_id
        self._brain_request_active = True
        stream_src = "chat.source.ollama" if getattr(self.brain, "ollama_enabled", False) else "chat.source.gemini"
        self.chat_panel.begin_streaming_message(lang_tag, source=tr_key(stream_src))
        context = self.session_store.recent_context(limit=10)
        if self.settings_store.memory_enabled:
            relevant = self.memory_store.retrieve_relevant(clean, limit=5)
            if relevant:
                mem_lines = "\n".join(f"- [{m.kind}] {m.content}" for m in relevant)
                context.insert(0, {"role": "user", "text": f"Relevant saved user memories:\n{mem_lines}"})
        if is_online:
            self.brain.generate_reply(context, lang_tag)
        else:
            self.brain.generate_reply(context, lang_tag, allow_gemini_fallback=False)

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
        self._latency.mark("stt_record_start")

    def _on_stt_latency_transcribe(self) -> None:
        if self._latency:
            self._latency.mark("voice_eos")
            self._latency.mark("stt_start")

    def _on_brain_first_chunk(self) -> None:
        if self._latency:
            self._latency.mark("brain_first")

    def _on_brain_chunk(self, chunk: str) -> None:
        self.chat_panel.append_streaming_chunk(chunk)

    def _on_brain_retry(self, reason: str) -> None:
        if self._latency:
            self._latency.retries += 1
        if reason == "fallback":
            logging.getLogger("eman.gemini_backend").info("latency fallback switch observed")

    def _on_brain_backend_used(self, backend_name: str) -> None:
        self._reply_source = backend_name
        if self._latency:
            self._latency.backend = backend_name

    def _on_tts_audio_latency(self) -> None:
        if self._latency:
            self._latency.mark("tts_first")

    def _log_particle_fps(self, reason: str) -> None:
        fps = self.holo_figure.fps
        logging.getLogger("eman.gemini_backend").info("particle_fps=%.1f state=%s reason=%s", fps, self.state_machine.state.value, reason)

    def _wire_console(self) -> None:
        con = self.chat_panel.console_widget
        con._base_dir = self._base_dir
        con._status_provider = lambda: {
            "mode": self.settings_store.mode.value,
            "language": self.settings_store.language_code,
            "state": self.state_machine.state.value,
            "model": getattr(self.brain, "_model_name", "unknown"),
            "voice": "on" if self._is_tts_allowed() else "off",
        }
        con._export_provider = lambda: (
            self.session_store.active_session.title,
            [{"sender": m.sender, "text": m.text} for m in self.session_store.active_session.messages],
        )
        con.new_chat_requested.connect(self._on_new_chat_session)
        con.history_requested.connect(self._on_open_history_popover)
        con.notes_requested.connect(lambda: self.chat_panel.set_tab(1))
        con.mode_requested.connect(lambda m: self.settings_store.set_mode(AssistantMode(m)))
        con.language_requested.connect(self.settings_store.set_language)
        con.action_requested.connect(lambda phrase: self._on_user_send(phrase, speak_reply=False, from_voice=False))

    def _on_new_chat_session(self) -> None:
        self._cancel_all_tts()
        if getattr(self.brain, "is_busy", False):
            self._retry_after_cancel = False
            self._brain_request_active = False
            self.brain.cancel_current()
        self.session_store.new_session(activate=True)
        self.chat_panel.clear_messages()
        self.chat_panel.set_tab(0)
        self.state_machine.transition_to(AssistantState.READY, force=True)

    def _on_open_history_popover(self) -> None:
        if self.chat_panel.history_popover.isVisible():
            self.chat_panel.history_popover.close_popover()
            return
        sessions = self.session_store.list_sessions()
        self.chat_panel.history_popover.open_popover(sessions, self.session_store.active_session_id)

    def _on_search_chat_sessions(self, query: str) -> None:
        matches = self.session_store.search_sessions(query)
        self.chat_panel.history_popover.set_sessions(matches, self.session_store.active_session_id)

    def _on_select_chat_session(self, session_id: str) -> None:
        sess = self.session_store.open_session(session_id)
        if sess is None:
            return
        self.chat_panel.clear_messages()
        if sess.messages:
            self.chat_panel.load_history(sess.messages[-self.session_store.MAX_DISPLAY_MESSAGES :])
        self.chat_panel.set_tab(0)

    def _on_rename_chat_session(self, session_id: str, new_title: str) -> None:
        self.session_store.rename_session(session_id, new_title)
        matches = self.session_store.search_sessions(self.chat_panel.history_popover._search.text())
        self.chat_panel.history_popover.set_sessions(matches, self.session_store.active_session_id)

    def _on_delete_chat_session(self, session_id: str) -> None:
        was_active = session_id == self.session_store.active_session_id
        self.session_store.delete_session(session_id)
        if was_active:
            sess = self.session_store.active_session
            self.chat_panel.clear_messages()
            if sess.messages:
                self.chat_panel.load_history(sess.messages[-self.session_store.MAX_DISPLAY_MESSAGES :])
        matches = self.session_store.search_sessions(self.chat_panel.history_popover._search.text())
        self.chat_panel.history_popover.set_sessions(matches, self.session_store.active_session_id)

    def _on_chat_expand_toggled(self, expanded: bool) -> None:
        if expanded and self.width() < Metrics.MIN_WINDOW_WIDTH:
            self.chat_panel.set_expanded(False)
            return
        self._voice_hub.setVisible(not expanded)
        self.info_card.setVisible(not expanded)
        self._body_grid.removeWidget(self.chat_panel)
        if expanded:
            self._body_grid.addWidget(self.chat_panel, 0, 0, 2, 3)
        else:
            self._body_grid.addWidget(self.chat_panel, 0, 2, 2, 1)

    def _on_chat_collapse_toggled(self, collapsed: bool) -> None:
        if collapsed and getattr(self.chat_panel, "_expanded", False):
            self.chat_panel.set_expanded(False)
            self._on_chat_expand_toggled(False)

    def _on_toggle_console_shortcut(self) -> None:
        if hasattr(self.chat_panel, "toggle_console"):
            self.chat_panel.toggle_console()

    def _on_toggle_expand_shortcut(self) -> None:
        if hasattr(self.chat_panel, "toggle_expand"):
            self.chat_panel.toggle_expand()

    def _on_escape_pressed(self) -> None:
        if hasattr(self.chat_panel, "handle_escape") and self.chat_panel.handle_escape():
            return
        if hasattr(self.chat_panel, "_input") and self.chat_panel._input.hasFocus():
            self.chat_panel._input.clear()

    def _on_clear_chat_requested(self) -> None:
        self._pending_confirm_cb = self._execute_clear_chat
        self.confirm_overlay.open_confirm(tr_key("chat.clear.confirm"))

    def _execute_clear_chat(self) -> str:
        self._retry_after_cancel = False
        self._brain_request_active = False
        self._pending_file_write = None
        self.brain.cancel_current()
        self._pending_meta.clear()
        self._pending_whatsapp_to = ""
        self._pending_whatsapp_msg = ""
        self._pending_whatsapp_need_recipient = False
        self._pending_whatsapp_ambiguous = None
        self.chat_panel.clear_messages()
        self.chat_store.clear()
        self.state_machine.transition_to(AssistantState.READY, force=True)
        return tr_key("chat.cleared")

    def _on_cancel_brain(self) -> None:
        self._retry_after_cancel = False
        self._brain_request_active = False
        self._pending_file_write = None
        self.brain.cancel_current()

    def _on_brain_cancelled(self) -> None:
        self._brain_request_active = False
        self.chat_panel.discard_streaming_message()
        cancelled_sid = self.session_store.active_session_id
        if self._pending_meta:
            meta = self._pending_meta.popleft()
            if len(meta) == 3:
                cancelled_sid = meta[2]
        if not self._retry_after_cancel and cancelled_sid == self.session_store.active_session_id:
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
                try:
                    self.signals.done.emit(self._tts.fetch_female_voices())
                except RuntimeError:
                    pass

        task = _VoiceFetchTask(self._elevenlabs_tts)
        self._voice_fetch_task = task
        task.signals.done.connect(self.settings_panel.set_female_voices)
        QThreadPool.globalInstance().start(task)

    def _is_any_tts_speaking(self) -> bool:
        return self.tts.is_speaking or self._offline_tts.is_speaking

    def _cancel_all_tts(self) -> None:
        self.tts.cancel()
        if self._offline_tts is not self.tts:
            self._offline_tts.cancel()

    def _speak_with_fallback(self, text: str, language: str, is_online: bool) -> bool:
        self._cancel_all_tts()
        if (is_online or is_mock_tts_enabled()) and self._elevenlabs_tts.is_available:
            if self._elevenlabs_tts.speak(text, language):
                return True
        if self._offline_tts.is_available:
            return self._offline_tts.speak(text, language)
        return False

    def _on_voice_test(self) -> None:
        if self._is_any_tts_speaking():
            self._cancel_all_tts()
            return
        if not self._is_tts_allowed():
            return
        is_online = self.settings_store.mode == AssistantMode.ONLINE or (
            self.settings_store.mode == AssistantMode.AUTO and self._auto_online_cache
        )
        self._speak_with_fallback(tr_key("tts.sample_text"), tr_key("lang.name.english"), is_online)

    def _is_tts_allowed(self) -> bool:
        return self.settings_store.get_voice_replies(
            self._elevenlabs_tts.has_api_key or self._offline_tts.is_available
        )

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
        if self._is_any_tts_speaking():
            self._cancel_all_tts()
            self.stt.set_muted(False)
            self.state_machine.transition_to(AssistantState.READY, force=True)
            if self.settings_store.get_permission("microphone"):
                self.wake_word.set_paused(True)
                self.stt.start_listening()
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
        self._latency.wake_detect_ms = self.wake_word.last_timings.get("wake_detect_ms")  # type: ignore[assignment]
        self._latency.mark("wake_accepted")
        if simulated:
            play_wake_chime()
        self._wake_count += 1
        self.holo_figure.set_wake_debug(self._last_wake_score, self._wake_count)
        self.wake_word.set_paused(True)
        self._cancel_all_tts()
        self.stt.start_listening()

    def _on_wake_command(self, command: str) -> None:
        if not self.settings_store.hands_free or not self.settings_store.get_permission("microphone"):
            return
        if self.state_machine.state != AssistantState.READY:
            return
        self._latency = MessageLatency("wake", self.settings_store.mode.value, "gemini", self.brain._model_name)
        self._latency.wake_detect_ms = self.wake_word.last_timings.get("wake_detect_ms")  # type: ignore[assignment]
        self._latency.mark("wake_accepted")
        self._wake_count += 1
        self.holo_figure.set_wake_debug(self._last_wake_score, self._wake_count)
        self.wake_word.set_paused(True)
        self._cancel_all_tts()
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
        self._cancel_all_tts()
        self.backend.power_reset()

    def _on_replay_requested(self, text: str) -> None:
        if self._is_any_tts_speaking():
            self._cancel_all_tts()
            return
        if not self._is_tts_allowed():
            return
        is_online = self.settings_store.mode == AssistantMode.ONLINE or (
            self.settings_store.mode == AssistantMode.AUTO and self._auto_online_cache
        )
        if not self._speak_with_fallback(text, self._pending_lang, is_online):
            if not is_online and not is_mock_tts_enabled():
                self.chat_panel.add_message("eman", tr_key("tts.offline_note"), tr_key("lang.name.english"), False)
            else:
                self.backend.replay_message(text)

    def _on_confirm_accepted(self) -> None:
        cb = self._pending_confirm_cb
        self._pending_confirm_cb = None
        if cb is not None:
            result = cb()
            self._on_brain_reply(result)

    def _handle_whatsapp_payload(self, outcome) -> bool:
        payload = getattr(outcome, "payload", None) or {}
        kind = payload.get("kind", "")
        if kind == "whatsapp_need_recipient":
            self._pending_whatsapp_msg = payload.get("message", "")
            self._pending_whatsapp_need_recipient = True
            self._on_brain_reply(outcome.reply)
            return True
        if kind == "whatsapp_need_message":
            self._pending_whatsapp_to = payload.get("to", "")
            self._pending_whatsapp_need_recipient = False
            self._on_brain_reply(outcome.reply)
            return True
        if kind == "whatsapp_send":
            self._pending_whatsapp_to = ""
            self._pending_whatsapp_msg = ""
            self._pending_whatsapp_need_recipient = False
            self._pending_whatsapp_ambiguous = None
            self._on_brain_reply(outcome.reply)
            self.whatsapp.prepare_message(payload.get("to", ""), payload.get("message", ""))
            return True
        if kind == "retry_last":
            self._on_retry_last()
            return True
        if kind == "abandon_topic":
            self._retry_after_cancel = False
            self._brain_request_active = False
            self._pending_file_write = None
            self.brain.cancel_current()
            self._pending_meta.clear()
            self._pending_whatsapp_to = ""
            self._pending_whatsapp_msg = ""
            self._pending_whatsapp_need_recipient = False
            self._pending_whatsapp_ambiguous = None
            self.confirm_overlay.hide()
            self._pending_confirm_cb = None
            self._on_brain_reply(outcome.reply)
            return True
        if kind == "llm_write_file":
            fname = payload.get("filename", "test.txt")
            topic = payload.get("topic", "").strip()
            loc = payload.get("location", "desktop")
            can_reply = self.brain.can_answer() if hasattr(self.brain, "can_answer") else self.brain.has_api_key()
            if not can_reply or not topic:
                res = self.actions._create_file(fname, (topic or "Created by Eman AI.") + "\n", location=loc)
                if res.is_error:
                    self._on_brain_error(res.reply)
                else:
                    self._on_brain_reply(res.reply)
                return True
            self._pending_file_write = (fname, loc)
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            self._pending_meta.append((self._pending_lang, self._pending_online))
            self._brain_request_active = True
            self.brain.generate_reply(
                [{"role": "user", "text": f"Write ONLY the requested text content (no intro, no extra commentary): {topic}"}],
                self._pending_lang,
                allow_gemini_fallback=self._pending_online,
            )
            return True
        if kind == "whatsapp_cancel":
            self._pending_whatsapp_to = ""
            self._pending_whatsapp_msg = ""
            self._pending_whatsapp_need_recipient = False
            self._pending_whatsapp_ambiguous = None
            self.confirm_overlay.hide()
            self._pending_confirm_cb = None
            self.whatsapp.cancel_pending()
            return True
        if kind == "whatsapp_open_chat":
            to = payload.get("to", "").strip()
            self._on_brain_reply(f"{to} ki WhatsApp chat khol raha hoon...")
            self.whatsapp.open_chat(to)
            return True
        if kind == "whatsapp_unread":
            summarize = payload.get("summarize") == "1"
            self._on_brain_reply("Unread WhatsApp messages check kar raha hoon...")
            self.whatsapp.fetch_unread_messages(summarize=summarize)
            return True
        if kind == "whatsapp_read":
            to = payload.get("to", "").strip() or self._last_whatsapp_contact
            if not to:
                self._on_brain_reply("Kis contact ya group ke messages parhne hain?")
                return True
            query = payload.get("query", "").strip()
            summarize = payload.get("summarize") == "1"
            read_aloud = payload.get("read_aloud") == "1"
            self._on_brain_reply(f"{to} ke messages read kar raha hoon...")
            self.whatsapp.read_chat_messages(to, query=query, summarize=summarize, read_aloud=read_aloud)
            return True
        if kind == "whatsapp_stop_reading":
            self._cancel_all_tts()
            self._on_brain_reply("Reading rok di hai.")
            return True
        if kind == "whatsapp_file":
            to = payload.get("to", "").strip() or self._last_whatsapp_contact
            if not to:
                self._on_brain_reply("Kis contact ya group ko file bhejni hai?")
                return True
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                f"Select file to send to {to}",
                str(Path.home()),
                "All Supported (*.*);;Documents (*.pdf *.docx *.txt);;Images (*.png *.jpg *.jpeg *.webp)",
            )
            if not file_path:
                self._on_brain_reply("File selection cancel kar di.")
                return True
            self.whatsapp.prepare_file_send(to, file_path)
            return True
        if kind == "whatsapp_reminder_add":
            when_text = payload.get("when", "")
            to = payload.get("to", "").strip()
            note = payload.get("note", "").strip() or f"Message {to}"
            due_dt, is_ambiguous, reason = parse_reminder_datetime(when_text)
            if due_dt is None:
                self._on_brain_reply(f"Reminder time samajh nahi aaya: {reason}")
                return True
            if is_ambiguous:
                self._on_brain_reply(f"Time confirm karein ({reason}).")
                return True
            rem = self.whatsapp_store.add_reminder(to, note, due_dt)
            self.whatsapp_store.log_history("reminder_add", "completed", recipient=to, detail=rem.due_at)
            self._on_brain_reply(f"Reminder set ho gaya: {to} ({due_dt.strftime('%d %b %I:%M %p')}).")
            return True
        if kind == "whatsapp_reminder_list":
            items = self.whatsapp_store.list_reminders(status="pending", limit=10)
            if not items:
                self._on_brain_reply("Koi pending WhatsApp reminder nahi hai.")
            else:
                lines = [f"{i}. {r.recipient} — {r.due_at} ({r.note})" for i, r in enumerate(items, 1)]
                self._on_brain_reply("Pending WhatsApp reminders:\n" + "\n".join(lines))
            return True
        if kind == "whatsapp_reminder_cancel":
            cancelled = self.whatsapp_store.cancel_reminder()
            if cancelled is None:
                self._on_brain_reply("Koi pending reminder cancel karne ke liye nahi mila.")
            else:
                self._on_brain_reply(f"{cancelled.recipient} ka reminder cancel kar diya.")
            return True
        if kind == "whatsapp_schedule_add":
            to = payload.get("to", "").strip()
            when_text = payload.get("when", "")
            msg = payload.get("message", "").strip()
            due_dt, is_ambiguous, reason = parse_reminder_datetime(when_text)
            if due_dt is None or is_ambiguous:
                self._on_brain_reply(f"Schedule time confirm karein: {reason}")
                return True
            def _confirm_sched() -> str:
                sched = self.whatsapp_store.add_schedule(to, msg, due_dt)
                self.whatsapp_store.log_history("schedule_add", "pending", recipient=to, detail=sched.send_at)
                return (
                    f"Message schedule ho gaya ({due_dt.strftime('%d %b %I:%M %p')}) {to} ke liye. "
                    "Note: Is waqt Eman aur WhatsApp Desktop khula hona zaroori hai."
                )
            self._pending_confirm_cb = _confirm_sched
            self.confirm_overlay.open_confirm(
                f"Schedule WhatsApp to: {to}\nTime: {due_dt.strftime('%d %b %I:%M %p')}\nMessage: {msg}"
            )
            return True
        return False

    def _on_whatsapp_status(self, step_text: str) -> None:
        self.state_machine.transition_to(AssistantState.THINKING, force=True)
        self.chat_panel.add_message("system", step_text, tr_key("lang.name.english"), False)

    def _on_whatsapp_ready_to_confirm(self, contact: str, message: str) -> None:
        if not self.settings_store.whatsapp_confirm_before_send:
            self._on_brain_reply(f"{contact} ko message send kar raha hoon...")
            self.whatsapp.confirm_send()
            return
        self.state_machine.transition_to(AssistantState.READY, force=True)
        self._pending_confirm_cb = lambda: (self.whatsapp.confirm_send(), "WhatsApp message bhej raha hoon...")[1]
        self.confirm_overlay.open_confirm(f"WhatsApp to: {contact}\nMessage: {message}")

    @staticmethod
    def _resolve_numbered_choice(reply_text: str, candidates: list[str]) -> str:
        import re as _re

        low = reply_text.strip().lower()
        ordinals = {
            "first": 1, "the first one": 1, "pehla": 1, "one": 1,
            "second": 2, "the second one": 2, "doosra": 2, "dusra": 2, "two": 2,
            "third": 3, "the third one": 3, "teesra": 3, "tisra": 3, "three": 3,
            "fourth": 4, "chautha": 4, "four": 4,
            "fifth": 5, "panchwa": 5, "five": 5,
        }
        for phrase, idx in ordinals.items():
            if phrase in low and 1 <= idx <= len(candidates):
                return candidates[idx - 1]
        m = _re.search(r"\b(?:number|no\.?|#)?\s*(\d+)\b", low)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= len(candidates):
                return candidates[idx - 1]
        return next((c for c in candidates if low in c.lower()), reply_text.strip())

    def _on_whatsapp_ambiguous(self, query: str, matches: list, message: str) -> None:
        self._pending_whatsapp_ambiguous = (list(matches), message, query)
        numbered = "\n".join(f"{i}. {m}" for i, m in enumerate(matches, 1))
        self._on_brain_reply(
            f"'{query}' ke liye kai contacts mile:\n{numbered}\nNumber batayein (jaise 'number 1')."
        )

    def _on_whatsapp_sent(self, contact: str, _message: str) -> None:
        self._last_whatsapp_contact = contact
        self._on_brain_reply(f"{contact} ko WhatsApp message send ho gaya.")

    def _on_whatsapp_chat_opened(self, contact: str) -> None:
        self._last_whatsapp_contact = contact
        self._on_brain_reply(f"{contact} ki chat khol di hai.")

    def _on_whatsapp_unread_fetched(self, _items: list, summary: str) -> None:
        self._on_brain_reply(summary)

    def _on_whatsapp_messages_read(self, contact: str, _items: list, summary: str, read_aloud: bool) -> None:
        self._last_whatsapp_contact = contact
        if read_aloud:
            self._speak_next_reply = True
        self._on_brain_reply(summary)

    def _on_whatsapp_file_ready(self, contact: str, file_path: str) -> None:
        self.state_machine.transition_to(AssistantState.READY, force=True)
        self._pending_confirm_cb = lambda: (self.whatsapp.confirm_file_send(), f"{Path(file_path).name} send kar raha hoon...")[1]
        self.confirm_overlay.open_confirm(f"WhatsApp file to: {contact}\nFile: {Path(file_path).name}")

    def _check_whatsapp_reminders_and_schedules(self) -> None:
        for rem in self.whatsapp_store.claim_due_reminders():
            self._on_brain_reply(f"WhatsApp Reminder: {rem.recipient} — {rem.note}")
        for sched in self.whatsapp_store.claim_due_schedules():
            if not self.settings_store.get_permission("apps_access"):
                self.whatsapp_store.update_schedule_status(sched.id, "failed", "apps_access permission disabled")
                continue
            if self.whatsapp.is_busy:
                self.whatsapp_store.update_schedule_status(sched.id, "paused", "WhatsApp busy at scheduled time")
                self._on_brain_reply(f"Scheduled message ({sched.recipient}) paused: WhatsApp busy tha.")
                continue
            self.whatsapp_store.update_schedule_status(sched.id, "completed", "Dispatched to prepare_message")
            self.whatsapp.prepare_message(sched.recipient, sched.message)

    def _on_whatsapp_cancelled(self, msg: str) -> None:
        self._on_brain_reply(msg)

    def _on_confirm_cancelled(self) -> None:
        if self.whatsapp.staged is not None:
            self.whatsapp.cancel_pending()
            self._pending_confirm_cb = None
            return
        if self._pending_confirm_cb is not None:
            self._pending_confirm_cb = None
            self._on_brain_reply(tr_key("action.cancelled"))

    def _on_brain_reply(self, reply: str) -> None:
        self._brain_request_active = False
        req_session_id = self.session_store.active_session_id
        if self._pending_meta:
            meta = self._pending_meta.popleft()
            if len(meta) == 3:
                lang_tag, is_online, req_session_id = meta
            else:
                lang_tag, is_online = meta
            self._last_request_session_id = ""
        else:
            lang_tag, is_online = self._pending_lang, self._pending_online
            if self._last_request_session_id:
                req_session_id = self._last_request_session_id
                self._last_request_session_id = ""

        # Late reply for a different session: persist ONLY into that session and never pollute active view
        if req_session_id != self.session_store.active_session_id:
            self.session_store.append_message("eman", reply, lang_tag, is_online, session_id=req_session_id)
            self.chat_panel.discard_streaming_message()
            return

        if self._pending_file_write is not None:
            fname, loc = self._pending_file_write
            self._pending_file_write = None
            file_res = self.actions._create_file(fname, reply.strip() + "\n", location=loc)
            if file_res.is_error:
                self._on_brain_error(file_res.reply)
                return
            reply = file_res.reply

        clean_reply, tag_name, tag_params = extract_action_tag(reply)
        if tag_name is not None:
            outcome = self.actions.execute_tag(tag_name, tag_params)
            if outcome.handled:
                if self._handle_whatsapp_payload(outcome):
                    return
                if outcome.confirm_callback is not None:
                    self._pending_confirm_cb = outcome.confirm_callback
                    self.confirm_overlay.open_confirm(outcome.confirm_label)
                elif not clean_reply:
                    clean_reply = outcome.reply

        display_text = clean_reply or reply
        if self._latency:
            self._latency.mark("brain_done")
        self.chat_store.append("eman", display_text, lang_tag, is_online)
        self.session_store.append_message("eman", display_text, lang_tag, is_online, session_id=req_session_id)
        elapsed_seconds = (
            max(0.0, time.monotonic() - self._latency.started)
            if self._latency is not None else None
        )
        self.chat_panel.finish_streaming_message(
            "eman", display_text, lang_tag, is_online,
            source=tr_key(f"chat.source.{self._reply_source.replace(' ', '_')}"),
            seconds=elapsed_seconds,
            replay_enabled=self.tts.is_available,
        )
        if self._latency:
            self._latency.mark("reply_rendered")
        should_speak = self._speak_next_reply
        self._speak_next_reply = False
        if self.brain.is_busy:
            self.state_machine.transition_to(AssistantState.THINKING, force=True)
            return
        if should_speak and self._is_tts_allowed():
            if self._speak_with_fallback(display_text, lang_tag, is_online):
                return
            if not is_online and not is_mock_tts_enabled():
                self.chat_panel.add_message(
                    "eman", tr_key("tts.offline_note"), tr_key("lang.name.english"), False
                )
        self._finish_latency()
        self.state_machine.transition_to(AssistantState.SPEAKING, force=True)
        duration_ms = max(1000, min(4000, 900 + len(display_text) * 22))
        self._speak_timer.start(duration_ms)

    def _on_brain_error(self, error_msg: str) -> None:
        self._brain_request_active = False
        self.chat_panel.discard_streaming_message()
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
        self.portrait_widget.set_state(new)
        self.simple_orb.set_state(new)
        self.status_pill.set_state(new)
        if hasattr(self, "_voice_hub"):
            self._voice_hub.set_assistant_state(new)
        self.info_card.set_state(new)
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
        self._thinking_elapsed_timer.stop()
        self._post_tts_resume_timer.stop()
        self._speak_timer.stop()
        self._error_timer.stop()
        self._perf_timer.stop()
        if hasattr(self, "_wa_reminder_timer"):
            self._wa_reminder_timer.stop()
        if hasattr(self, "backend"):
            for timer_attr in ("_level_timer", "_think_timer", "_speak_timer"):
                timer = getattr(self.backend, timer_attr, None)
                if timer is not None:
                    timer.stop()
        if hasattr(self, "_voice_hub"):
            self._voice_hub.stop_animation()
        self.brain.shutdown()
        self.wake_word.stop()
        self.stt.cancel()
        self._elevenlabs_tts.shutdown()
        self._offline_tts.shutdown()
        self.whatsapp.shutdown()
        self.whatsapp_store.close()
        self.memory_store.close()
        if hasattr(self.chat_panel, "console_widget"):
            self.chat_panel.console_widget.shutdown()
        _close_whatsapp_log_handlers()
        _close_stt_log_handlers()
        self.audio_hub.close()
        QThreadPool.globalInstance().waitForDone(1500)
        super().closeEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_nodes"):
            compact = self.height() < Metrics.NAV_COMPACT_WINDOW_HEIGHT
            self._nav_layout.setSpacing(
                Metrics.NAV_COMPACT_GAP if compact else Metrics.NAV_REGULAR_GAP
            )
            card_h = Metrics.NAV_COMPACT_HEIGHT if compact else Metrics.NAV_CARD_HEIGHT
            for card in self._nodes:
                card.setFixedHeight(card_h)
            self.info_card.set_compact(compact)
        if hasattr(self, "_voice_hub"):
            self._voice_hub.update()
        if hasattr(self, "settings_panel") and self.settings_panel.isVisible():
            self.settings_panel.setGeometry(self.rect())
        if hasattr(self, "confirm_overlay") and self.confirm_overlay.isVisible():
            self.confirm_overlay.setGeometry(self.rect())
        if hasattr(self, "memory_panel") and self.memory_panel.isVisible():
            self.memory_panel.setGeometry(self.rect())

    # ------------------------------------------------------------------
    # Painting: theme background
    # ------------------------------------------------------------------

    def paintEvent(self, event: object) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), qcolor(Colors.BG_DARK))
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
