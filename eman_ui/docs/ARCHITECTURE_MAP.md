# Eman architecture map

## Files and roles

- `main.py`: app bootstrap, fonts/theme, constructs and runs the main window.
- `app/main_window.py`: composition root; owns settings, state, stores, brain, voice services, routing, timers, and signal wiring.
- `app/chat.py`: chat/notes page; sends typed text and suggestions, exposes mic/replay/cancel controls.
- `app/home.py`: primary dashboard page.
- `app/settings.py`, `app/settings_panel.py`: settings overlay and controls.
- `app/mini_widget.py`: floating compact assistant window.
- `app/confirm_overlay.py`, `app/confirm_dialog.py`: confirmation UI for protected actions.
- `core/brain.py`: async backend interface.
- `core/gemini_backend.py`: Gemini streaming backend, queue, timeout/error handling and action tags.
- `core/mock_backend.py`: timer-driven demo backend.
- `core/connectivity.py`: neutral-host TCP probe in `QRunnable`/global `QThreadPool`.
- `core/state_machine.py`: READY/LISTENING/THINKING/SPEAKING/ERROR transitions and AUTO/ONLINE/OFFLINE modes.
- `core/settings_store.py`: settings JSON persistence, mode/language/permissions and voice preferences.
- `core/chat_store.py`: bounded chat-history persistence and language detection/context formatting.
- `core/audio_hub.py`: single shared 16 kHz microphone input stream and subscribers.
- `core/voice_stt.py`: capture orchestration, VAD/transcription via faster-whisper.
- `core/wake_word.py`: local RMS/silence segmentation and faster-whisper phrase matching for “Eman”.
- `core/voice_tts.py`: offline Windows SAPI5 via pyttsx3.
- `core/elevenlabs_tts.py`: streamed online ElevenLabs TTS and audio playback.
- `core/tts_provider.py`: TTS interface and no-op provider.
- `core/actions.py`: local action tag parsing/execution and permission checks.
- `core/strings_en.py`: UI strings and translation lookup.
- `widgets/chat_panel.py`, `widgets/chat_bubble.py`: conversation scroll panel, message cards, animation, replay and cancel UI.
- `widgets/holo_figure.py`, `widgets/orb.py`, `widgets/orb_simple.py`: animated assistant visualizations.
- `widgets/status_chip.py`, `widgets/status_pill.py`, `widgets/title_bar.py`: mode/state/language controls.
- `widgets/info_card.py`, `widgets/node_button.py`, `widgets/suggestions_bar.py`, `widgets/notes_panel.py`, `widgets/toggle.py`, `widgets/segmented.py`, `widgets/language_pill.py`, `widgets/icon_loader.py`, `widgets/icons.py`: dashboard components and assets.
- `theme/theme.py`, `theme/stylesheet.qss`: visual tokens, helpers, stylesheet.
- `tools/`: standalone STT/TTS/model utilities and local LLM measurements.
- `assets/`: icons, fonts documentation, and hologram images.
- `README.md`, `requirements.txt`, `eman_settings.json`, `settings.json`, `chat_history.json`, `tts_usage.json`: docs, dependencies, runtime data/configuration.

## Message flow

Typed chat: `ChatPanel.send_text` → `MainWindow._on_user_send` → `_dispatch_user_message` → `ChatStore` and `ChatPanel`; local action routing first, otherwise mock `QTimer.singleShot` or `GeminiBackend.generate_reply(ChatStore.recent_context(10), language)` → queued worker stream → `reply_ready` → `_on_brain_reply` → action-tag handling → `ChatStore.append` → `ChatPanel.add_message`. TTS is currently selected by `_speak_next_reply`, then `ElevenLabsTTS` or `NullTTS`.

Voice: `AudioInputHub` shared input stream → `VoiceSTT` callback/capture worker → faster-whisper transcription with `vad_filter=True` → transcript signal → `MainWindow._on_user_send(..., speak_reply=True, from_voice=True)` → same dispatch/brain/reply path. Hands-free wake capture uses `WakeWordService` on the same hub, RMS/silence VAD and faster-whisper transcription, then fuzzy phrase parsing before the same voice send path.

## State transitions

`StateMachine` is authoritative. READY → LISTENING/THINKING/SPEAKING/ERROR; LISTENING → READY/THINKING/SPEAKING/ERROR; THINKING → READY/SPEAKING/LISTENING/ERROR; SPEAKING → READY/LISTENING/ERROR; ERROR → READY/LISTENING. MainWindow/backend sometimes use `force=True`, bypassing this table. Thinking has an 8 s UI “still thinking” timer; speaking/error use timers to return to READY.

## Language and connectivity mode

Configured language code is stored by `SettingsStore.language_code`, selected in the title/settings UI and passed to STT as the speech language. Chat message language is also heuristically detected from the text; that label is passed to Gemini and TTS. Mode is persisted as AUTO/ONLINE/OFFLINE. The local `ActionRouter` handles confident supported commands before the brain path in every mode. ONLINE sends unmatched messages to Gemini; OFFLINE returns a localized offline hint for unmatched messages. AUTO sends unmatched messages to Gemini and refreshes connectivity asynchronously. The mode chip displays configured mode plus effective connectivity.

## Voice pipeline

`AudioInputHub` owns the sounddevice mono 16 kHz stream. It fans chunks to STT and wake-word consumers. STT runs recording/transcription in a daemon `threading.Thread`; faster-whisper transcription uses beam size 1, VAD enabled, language code mapped from settings. Wake-word is not a dedicated wake model: a background daemon thread segments RMS speech with silence hold/max utterance limits, then uses the shared faster-whisper model (`vad_filter=False`) and fuzzy “Eman” text matching. TTS is ElevenLabs streaming on a daemon thread or offline pyttsx3 on a daemon thread. MainWindow has no TTS worker join at close; it cancels TTS/STT and closes the shared audio stream. Wake worker joins for 1 s.

## Timeouts and periodic work

- Connectivity TCP probe: 3 s per neutral host, checked every 15 s in AUTO (two consecutive failed probe results before marking offline).
- Gemini: connect 10 s; read timeout from `GEMINI_TIMEOUT_S` (default 45 s, minimum 5 s); worker total future budget is connect + read. One connection-error retry after 2 s; no 429 retry. Fallback model may be attempted for zero free-tier quota.
- ElevenLabs: connect 10 s, total 60 s; stream loop checks elapsed time.
- Wake-word: event wait 0.3 s; phrase cooldown 2 s; silence hold 0.55 s; utterance max 3.2 s; shutdown join 1 s.
- STT/audio: transcription worker thread; exact audio stream settings are in `core/audio_hub.py`; no explicit global transcription timeout found.
- UI timers: thinking hint 8 s; post-TTS resume 500 ms; mock think 850 ms; mock speech 1.6/1.8 s; visual speaking fallback 1–4 s; error 1.6 s; info refresh 2 s; animation timers generally 16–45 ms.

## Thread and timer starts

Worker threads: Gemini `QThreadPool.globalInstance().start`; connectivity probe same pool; STT recording/transcription daemon thread; wake-word daemon thread; ElevenLabs TTS daemon thread; pyttsx3 TTS daemon thread; wake chime daemon thread. Audio stream is started by `AudioInputHub`. Timers start in MainWindow (15 s probe, 8 s thinking hint, 500 ms TTS resume, speech/error completion), mock backend (40 ms levels, think/speak), widgets (16–45 ms animation/render timers and 2 s info refresh), plus interaction timers in chat UI.
