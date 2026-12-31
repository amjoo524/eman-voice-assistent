# Eman Voice System Audit (Read-Only)

**Project:** `F:\projects\eman voice assistent\eman_ui`
**Audit Date:** 2026-12-29
**Scope:** Read-only inspection of the voice capture, wake word, STT, LLM, TTS, latency, and action dispatch pipeline. No source files were modified and no packages were installed.

---

## 1. Current Architecture & Verified Models/Providers

| Stage | Component / File | Verified Provider / Model | Execution | Network / Cost |
| :--- | :--- | :--- | :--- | :--- |
| **Mic Capture** | `AudioInputHub` (`core/audio_hub.py`) | `sounddevice.InputStream` (16 kHz, mono, `float32`, 64 ms blocks) | Local audio callback thread | Local / Free |
| **Wake Word** | `WakeWordService` (`core/wake_word.py`) | RMS energy gate + shared `faster-whisper` (`beam_size=1`) | Local daemon thread | Local / Free |
| **STT** | `VoiceSTT` (`core/voice_stt.py`) | `faster_whisper.WhisperModel` (`device="cpu"`, `base` + `int8` observed; `small` if free RAM >= 1500 MB) | Local daemon thread + `ThreadPoolExecutor` | Local / Free |
| **Local Actions** | `ActionRouter` (`core/actions.py`, `core/intents.py`) | Regex + token matcher (EN, Roman Urdu, Urdu, Hindi) | Main thread (<65 ms) + daemon worker for WhatsApp UIA | Local / Free |
| **LLM** | `GeminiBackend` (`core/gemini_backend.py`) | `google-genai` SDK; `DEFAULT_MODEL="gemini-3.8-flash"`, observed `GEMINI_MODEL=gemini-3.6-flash` in `logs/eman.log` | `QThreadPool` (`_GeminiWorker`) | Internet + Gemini quota/cost |
| **TTS (Primary)** | `ElevenLabsTTS` (`core/elevenlabs_tts.py`) | `elevenlabs` SDK; EN `eleven_multilingual_v2`, UR `eleven_v3`, default voice Sarah (`EXAVITQu4vr4xnSDxMaL`), `pcm_24000` | Daemon thread -> `sounddevice.OutputStream` | Internet + ElevenLabs quota (10k chars/mo cap) |
| **TTS (Fallback)** | `VoiceTTS` (`core/voice_tts.py`) | Windows SAPI5 via `pyttsx3` (`rate=172`, female voice heuristic) | Daemon thread | Local / Free |
| **Live Prototype** | `LiveVoiceSession` (`core/live_session.py`) | `gemini-live-1` (`v1beta` WebSocket adapter) | Separate module (**not wired** into `MainWindow`) | Internet + Gemini API |

---

## 2. Voice Pipeline: Microphone Input to Spoken Response

1. **Idle / Hands-Free:** `WakeWordService` subscribes to `AudioInputHub` (`"wake_word"`). When RMS exceeds `_speech_threshold()`, it buffers up to `3.2s` (or `0.55s` silence) and runs `get_shared_whisper_model()` with `initial_prompt="Eman, Hey Eman."`. On match (`parse_wake_phrase`), it plays a two-tone chime (`play_wake_chime()`):
   - If a trailing command exists (`len(remainder) >= 2`), it dispatches directly via `command_detected` -> `MainWindow._on_user_send(..., from_voice=True)`.
   - Otherwise, `wake_detected` starts `VoiceSTT.start_listening()`.
2. **Active Listening (`VoiceSTT`):** Pauses `WakeWordService`, subscribes `"voice_stt"` to `AudioInputHub`, applies `PRE_PAD_BLOCKS=8` (~512 ms) and `POST_PAD_BLOCKS=4` (~256 ms) with `SILENCE_HOLD_SEC=0.9`, normalizes audio (`normalize_audio`), and transcribes with `faster-whisper` (`beam_size=3`, `vad_filter=True`, `TRANSCRIBE_TIMEOUT_SEC=15.0`).
3. **Intent & Brain Dispatch (`MainWindow._dispatch_user_message`):**
   - Runs `ActionRouter.handle(clean)` first (e.g., volume, apps, notes, WhatsApp). WhatsApp UIA runs off-thread in `WhatsAppController` via a daemon `threading.Thread` + `_com_apartment()`.
   - Otherwise, in Online/Auto mode, `GeminiBackend.generate_reply` streams tokens via `generate_content_stream` -> `chunk_received` -> `ChatPanel.append_streaming_chunk`.
4. **Spoken Output:**
   - **Important:** `MainWindow` waits for the **complete** Gemini reply (`_on_brain_reply`) before calling `_speak_with_fallback(...)`.
   - `_speak_with_fallback` cancels any active TTS, tries `ElevenLabsTTS` (capped at `MAX_SPOKEN_CHARS=300`) when online and available, and falls back to `VoiceTTS` (`pyttsx3`) offline or on failure.
   - When TTS starts (`_on_tts_started`), `stt.set_muted(True)` mutes/cancels listening and `wake_word.set_paused(True)` disables wake-word detection.
   - When TTS finishes (`_on_tts_finished`), `_post_tts_resume_timer` opens a `6.0s` quiet follow-up listening window (`quiet_on_silence=True`) if hands-free mode is enabled.

---

## 3. Streaming & Interruption Behavior

- **LLM Streaming:** Token-by-token text streaming is active in `GeminiBackend` and rendered incrementally in `ChatPanel`.
- **Audio Streaming:** `ElevenLabsTTS` streams `pcm_24000` chunks directly to `sounddevice.OutputStream` once started; `VoiceTTS` (`pyttsx3`) speaks the full string synchronously in a worker thread.
- **Turn-Level Buffering:** TTS does **not** begin on the first sentence of a streaming Gemini reply; it waits until the entire response finishes.
- **User Interruption (Barge-In):** **No voice barge-in** exists while Eman is speaking because both `VoiceSTT` (`set_muted(True)`) and `WakeWordService` (`set_paused(True)`) are disabled during `AssistantState.SPEAKING`. Only manual UI/text actions interrupt playback (clicking Mic, Replay, Reset, or `"Stop reading"`).

---

## 4. Measured Timings (Observed in `eman_ui/logs/eman.log`)

From `eman_ui/logs/eman.log` (2026-12-16 and 2026-12-29):
- **STT Recording (`record_ms`):** `2388 ms` (1.92s audio) and `5867 ms` (5.63s audio), including the `0.9s` end-of-speech silence hold.
- **STT Transcription (`transcribe_ms`):** `3168 ms` â€“ `3332 ms` typical (`model=base`, `compute=int8`); `9341 ms` observed in one `latency:` record.
- **Gemini First Token (`ttfb`):** `2.47s` â€“ `7.09s` typical (`gemini-3.6-flash` / `gemini-3.8-flash`), with tail spikes of `22.24s`, `27.60s`, and `39.07s`, plus frequent `429 RESOURCE_EXHAUSTED`, `503 UNAVAILABLE`, and `45s` `TimeoutError`/`ReadTimeout`.
- **Gemini Total (`total`):** `2.51s` â€“ `7.25s` typical; `22.25s` â€“ `39.19s` on slow responses.
- **TTS Synthesis / First-Audio Latency:** **Unknown / unmeasured** (`MessageLatency` marks `tts_sent` inside `_on_tts_started`, which fires before `_run_stream` connects to ElevenLabs, and `tts_first` is never marked when the first PCM chunk plays, causing `tts_first=0ms` or `n/ams` in logs).
- **End-to-End Voice Turn (`total`):** `43.88s â€“ 46.72s` in the two logged voice turns on 2026-12-29 (dominated by slow/timed-out Gemini responses + `3.2â€“9.3s` STT).
- **Wake-Word Latency & CPU:** **Unknown** (not logged by `WakeWordService`).

---

## 5. Main Bottlenecks & Reliability Problems

1. **Sequential Wait Before TTS:** Waiting for the full Gemini response before starting TTS adds unnecessary seconds to every spoken turn, even though `GeminiBackend` already streams chunks.
2. **Slow CPU STT (`3.2s+`):** `faster-whisper` `base`/`int8` with `beam_size=3` takes ~3.2â€“3.3s even for 2-second utterances, and shares `_TRANSCRIBE_LOCK` with `WakeWordService` (which also runs `faster-whisper` on every detected speech burst).
3. **No Voice Barge-In:** Muting STT and pausing wake-word during `SPEAKING` prevents natural interruption while Eman is talking.
4. **Gemini Quota / Latency Instability:** Free-tier `429` (20 RPD on `gemini-3.6-flash`), `503 UNAVAILABLE`, and `45s` read timeouts cause multi-second stalls or failed turns.
5. **ElevenLabs Quota & Unmeasured TTS TTFB:** `10,000 chars/month` cap, `300`-char truncation, and no `tts_first` mark when the first audio chunk actually writes to `OutputStream`.
6. **Follow-Up Window Rigidity:** Post-TTS follow-up uses a `0.9s` silence hold + `6.0s` wait without sentence-level or conversational turn cues.

---

## 6. Smallest Set of Changes to Improve Naturalness, Responsiveness & Interruption

1. **Sentence-Level Streaming TTS Queue:** Feed complete sentences from `GeminiBackend.chunk_received` into a small TTS queue immediately instead of waiting for `_on_brain_reply` (cuts perceived response latency by 1â€“4s+ on multi-sentence replies).
2. **Acoustic Barge-In / Interrupt-on-Speech:** Keep lightweight RMS monitoring (or `openwakeword`/energy gate with echo threshold) active during `SPEAKING`â€”or expose a fast "tap/speak to interrupt" path that cancels TTS immediately without waiting for playback to finish.
3. **Fix `tts_first` & Wake-Word Timing Telemetry:** Emit a `first_audio_played` signal from `ElevenLabsTTS._stream_once` / `VoiceTTS` so `MessageLatency` measures real TTS TTFB, and log wake-word detection latency.
4. **Tune STT Latency (`beam_size=1` or `tiny.en`/`base.en` option for English):** Measure accuracy vs. `transcribe_ms` (`beam_size=1` typically cuts CPU Whisper latency ~30â€“40%) and replace Whisper-based wake-word with a dedicated lightweight detector when available so `_TRANSCRIBE_LOCK` never contends with `VoiceSTT`.
---

## 7. Phase 1 Telemetry Changes & Remaining Measurement Limitations

### Implemented Telemetry Fixes
- **`MessageLatency` (`core/latency.py`):** Added `wake_detect_ms` and split stage spans cleanly into `stt_record` (`stt_record_start -> voice_eos`), `stt_transcribe` (`stt_start -> stt_done`), `brain_first` (`brain_sent -> brain_first`), `brain_total` (`brain_sent -> brain_done`), `tts_first` (`tts_sent -> tts_first`), `tts_play` (`tts_first -> tts_done`), and `tts_total` (`tts_sent -> tts_done`).
- **`TTSProvider` (`core/tts_provider.py`, `core/elevenlabs_tts.py`, `core/voice_tts.py`):** Added `first_audio_played` signal emitted when the first non-empty PCM chunk is written in `ElevenLabsTTS._stream_once` (and when mock/SAPI5 playback starts), replacing the misleading `audio_level_changed` hook that previously fired `tts_first=0ms` or on synthetic timer ticks.
- **`WakeWordService` (`core/wake_word.py`):** Added `wake_detect_ms` and `transcribe_ms` timing via `last_timings` and `eman.wake_word` logs without logging audio or transcript contents.
- **`MainWindow` (`app/main_window.py`):** Wired `stt_record_start`, `first_audio_played`, and `wake_detect_ms` into `MessageLatency`.

### Remaining Measurement Limitations
- **Offline SAPI5 (`pyttsx3`):** `engine.say()` / `runAndWait()` does not expose an audio-buffer-write callback, so `first_audio_played` marks entry into `engine.say()` rather than exact speaker DAC start.
- **Audio Hardware Buffer Delay:** `sounddevice.OutputStream.write()` measures Python-to-PortAudio handoff; OS audio driver/DAC latency (~10â€“50 ms) is not separately instrumented.
- **Live End-to-End Numbers:** New `tts_first`, `tts_play`, and `wake_detect` metrics have not yet been captured in a live voice run in `logs/eman.log` until the app is run interactively.
