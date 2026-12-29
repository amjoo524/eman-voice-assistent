# Gemini Live API Evaluation for Eman (Phase Four)

## 1. Existing Architecture vs. Gemini Live API

| Aspect | Existing Pipeline (`GeminiBackend` + `VoiceSTT` + `ElevenLabsTTS`) | Gemini Live API (`gemini-live-1` via `v1beta` Live Interactions) |
| :--- | :--- | :--- |
| **Latency** | Sequential: mic VAD → local `faster-whisper` → Gemini text stream → ElevenLabs TTS stream | Single bidirectional WebSocket: 16 kHz PCM in → 24 kHz PCM + transcripts out |
| **Barge-In / Interruption** | Manual mic tap cancels TTS locally | Native server-side VAD + `output.interrupted` event, plus `mode: "immediate"` text barge-in |
| **Audio Formats** | Input: 16 kHz `float32` mono (`AudioInputHub`); Output: 24 kHz `int16` mono (ElevenLabs) | Input: 16 kHz `int16` LE mono PCM (`audio/pcm;rate=16000`); Output: 24 kHz `int16` LE mono PCM |
| **Tools & Safety** | `[[ACTION:...]]` tags parsed after reply → `ActionRouter` + `ConfirmOverlay` | Native `function_call` / `function_result` events → can bridge directly to `ActionRouter` |
| **Offline Support** | Works offline via `ActionRouter` + `VoiceTTS` (`pyttsx3`) | Requires active internet connection |

## 2. API Availability, Pricing & Quotas (`v1beta`)

- **Default Model**: `gemini-live-1` (Stable, turn-based conversational audio/video, 70+ languages including Urdu, Hindi, and English, default voice `Fola`).
- **SDK Requirement**: `google-genai >= 3.7.0` with `api_version="v1beta"` pinned on the client and `store=False` on `interactions.create(...)`.
- **Free Tier**: Available free of charge within Free-tier limits (`5` RPM, `65K` TPM, `20` RPD, `5` shared concurrent sessions).
- **Paid Tier**:
  - Input (per 1M tokens): `$0.75` text, `$3.00` (`~$0.005/min`) audio.
  - Output (per 1M tokens): `$4.50` text, `$12.00` (`~$0.018/min`) audio.
  - Paid rate limits (Tier 1 / 2 / 3): `150` / `300` / `1,000` RPM; `250K` / `600K` / `5M` TPM; `5,000` / `15,000` / `50,000` RPD.

## 3. Integration Decision

- **Keep `GeminiBackend` intact** for text chat, mock mode, and low-quota/offline-tolerant workflows.
- **Add `LiveVoiceSession` (`eman_ui/core/live_session.py`)** as a separate, testable adapter that:
  1. Reuses `AudioInputHub` (16 kHz mono) by converting `float32` frames to `int16` PCM.
  2. Streams 24 kHz PCM output without blocking the PySide6 UI thread.
  3. Flushes audio playback immediately on `output.interrupted`.
  4. Emits `tool_call_requested` so `ActionRouter` + `ConfirmOverlay` remain the sole authority for Windows actions.
  5. Handles `quota_exceeded` / `rate_limit_exceeded` and `interaction.requires_reconnection` gracefully.
