"""ElevenLabs streaming TTSProvider with free-tier quota tracking and language routing."""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from PySide6.QtCore import Signal

from core.chat_store import detect_language_label
from core.strings_en import tr_key
from core.tts_provider import TTSProvider

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None  # type: ignore[assignment]

try:
    from elevenlabs.client import ElevenLabs
except ImportError:  # pragma: no cover
    ElevenLabs = None  # type: ignore[assignment]

DEFAULT_VOICE_ID_UR = "EXAVITQu4vr4xnSDxMaL"  # Sarah (default non-library voice)
DEFAULT_VOICE_ID_EN = "EXAVITQu4vr4xnSDxMaL"  # Sarah
DEFAULT_MODEL_ID_UR = "eleven_v3"
DEFAULT_MODEL_ID_EN = "eleven_multilingual_v2"

MONTHLY_CHAR_LIMIT = 10000
MAX_SPOKEN_CHARS = 300
CONNECT_TIMEOUT_SEC = 10.0
TOTAL_TIMEOUT_SEC = 30.0
PCM_SAMPLE_RATE = 24000


def is_mock_tts_enabled() -> bool:
    """Return True when EMAN_USE_MOCK_TTS=1/true is set in environment."""
    return os.getenv("EMAN_USE_MOCK_TTS", "0").strip().lower() in ("1", "true", "yes")


def truncate_for_speech(text: str, limit: int = MAX_SPOKEN_CHARS) -> str:
    """Return at most `limit` characters, cut cleanly at a sentence boundary."""
    clean = " ".join(text.split()).strip()
    if len(clean) <= limit:
        return clean
    window = clean[:limit]
    last_end = max(
        window.rfind("."),
        window.rfind("!"),
        window.rfind("?"),
        window.rfind("۔"),
        window.rfind("।"),
    )
    if last_end >= int(limit * 0.35):
        return window[: last_end + 1].strip()
    last_space = window.rfind(" ")
    if last_space > 20:
        return window[:last_space].strip()
    return window.strip()


def detect_tts_route(text: str, language_hint: str = "") -> str:
    """Route reply text: 'ur' for Arabic script or Roman Urdu, 'en' for Devanagari/English."""
    if any("\u0600" <= ch <= "\u06FF" for ch in text):
        return "ur"
    if any("\u0900" <= ch <= "\u097F" for ch in text):
        return "en"
    hint_low = language_hint.lower()
    if "roman urdu" in hint_low or hint_low == "urdu":
        return "ur"
    detected = detect_language_label(text, fallback="English")
    if detected in (tr_key("lang.name.urdu"), tr_key("lang.name.roman_urdu")):
        return "ur"
    return "en"


class ElevenLabsTTS(TTSProvider):
    """Streaming ElevenLabs TTSProvider with monthly quota guard & female voice routing."""

    _playback_done = Signal()

    def __init__(self, project_root: Path, parent: TTSProvider | None = None) -> None:
        super().__init__(parent)
        self._project_root = project_root
        self._load_env()
        self._logger = self._build_logger(project_root / "logs" / "eman.log")
        self._usage_path = project_root / "tts_usage.json"

        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._is_speaking = False
        self._volume = 0.85
        self._custom_voice_en = ""
        self._custom_voice_ur = ""
        self._urdu_fallback_active = False
        self._client: object | None = None
        self._monthly_chars = self._load_monthly_usage()

        self._playback_done.connect(self._on_playback_done)

    def _load_env(self) -> None:
        env_local = self._project_root / ".env"
        env_parent = self._project_root.parent / ".env"
        if env_local.exists():
            load_dotenv(env_local, override=False)
        elif env_parent.exists():
            load_dotenv(env_parent, override=False)

    @staticmethod
    def _build_logger(log_path: Path) -> logging.Logger:
        logger = logging.getLogger("eman.elevenlabs_tts")
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                handler = logging.FileHandler(log_path, encoding="utf-8")
                handler.setFormatter(
                    logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
                )
                logger.addHandler(handler)
            except OSError:
                pass
        return logger

    @property
    def _api_key(self) -> str:
        return os.getenv("ELEVENLABS_API_KEY", "").strip()

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    @property
    def is_available(self) -> bool:
        return is_mock_tts_enabled() or (ElevenLabs is not None and bool(self._api_key))

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def monthly_chars_used(self) -> int:
        return self._monthly_chars

    @property
    def urdu_fallback_active(self) -> bool:
        return self._urdu_fallback_active

    def set_volume(self, volume: float) -> None:
        self._volume = max(0.0, min(1.0, float(volume)))

    def set_custom_voices(self, voice_en: str, voice_ur: str) -> None:
        self._custom_voice_en = voice_en.strip()
        self._custom_voice_ur = voice_ur.strip()

    def _voice_en(self) -> str:
        return (
            self._custom_voice_en
            or os.getenv("ELEVENLABS_VOICE_ID_EN", "").strip()
            or os.getenv("ELEVENLABS_VOICE_ID", "").strip()
            or DEFAULT_VOICE_ID_EN
        )

    def _voice_ur(self) -> str:
        return (
            self._custom_voice_ur
            or os.getenv("ELEVENLABS_VOICE_ID_UR", "").strip()
            or DEFAULT_VOICE_ID_UR
        )

    def _model_en(self) -> str:
        return (
            os.getenv("ELEVENLABS_MODEL_ID_EN", "").strip()
            or os.getenv("ELEVENLABS_MODEL_ID", "").strip()
            or DEFAULT_MODEL_ID_EN
        )

    def _model_ur(self) -> str:
        return os.getenv("ELEVENLABS_MODEL_ID_UR", "").strip() or DEFAULT_MODEL_ID_UR

    # ------------------------------------------------------------------
    # Monthly Usage Persistence
    # ------------------------------------------------------------------

    def _load_monthly_usage(self) -> int:
        cur_month = datetime.now().strftime("%Y-%m")
        if not self._usage_path.exists():
            return 0
        try:
            data = json.loads(self._usage_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("month") == cur_month:
                return max(0, int(data.get("chars", 0)))
        except (OSError, ValueError, TypeError):
            pass
        return 0

    def _add_monthly_usage(self, chars: int) -> None:
        cur_month = datetime.now().strftime("%Y-%m")
        self._monthly_chars += max(0, chars)
        try:
            self._usage_path.write_text(
                json.dumps({"month": cur_month, "chars": self._monthly_chars}, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass
        self.usage_updated.emit(self._monthly_chars)

    # ------------------------------------------------------------------
    # Public Speak / Cancel
    # ------------------------------------------------------------------

    def speak(self, text: str, language: str = "") -> bool:
        """Speak up to 300 chars asynchronously using ElevenLabs streaming or mock beep."""
        spoken = truncate_for_speech(text, MAX_SPOKEN_CHARS)
        if not spoken:
            return False

        if is_mock_tts_enabled():
            self.cancel()
            self._is_speaking = True
            self._cancel_event.clear()
            self.speaking_started.emit()
            self._worker_thread = threading.Thread(target=self._run_mock_beep, daemon=True)
            self._worker_thread.start()
            return True

        if ElevenLabs is None or not self._api_key:
            return False

        if self._monthly_chars >= MONTHLY_CHAR_LIMIT or (self._monthly_chars + len(spoken)) > MONTHLY_CHAR_LIMIT:
            self.error_occurred.emit(tr_key("tts.err.quota_exceeded"))
            return False

        # One TTS request at a time
        self.cancel()
        self._is_speaking = True
        self._cancel_event.clear()
        self.speaking_started.emit()

        route = detect_tts_route(spoken, language)
        if route == "ur" and not self._urdu_fallback_active:
            voice_id = self._voice_ur()
            model_id = self._model_ur()
        else:
            voice_id = self._voice_en()
            model_id = self._model_en()

        self._logger.info(
            "TTS route=%s voice=%s model=%s chars=%d fallback_ur=%s",
            route,
            voice_id,
            model_id,
            len(spoken),
            self._urdu_fallback_active,
        )

        self._worker_thread = threading.Thread(
            target=self._run_stream,
            args=(spoken, route, voice_id, model_id),
            daemon=True,
        )
        self._worker_thread.start()
        return True

    def cancel(self) -> None:
        """Immediately stop ongoing TTS playback."""
        self._cancel_event.set()
        if self._is_speaking:
            self._is_speaking = False
            self.audio_level_changed.emit(0.15)
            self.speaking_finished.emit()

    def shutdown(self) -> None:
        """Cancel active TTS playback, wait briefly for worker, and close log handlers."""
        self.cancel()
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.0)
        self._worker_thread = None
        logger = logging.getLogger("eman.elevenlabs_tts")
        for handler in list(logger.handlers):
            if isinstance(handler, logging.FileHandler):
                logger.removeHandler(handler)
                handler.close()

    def _on_playback_done(self) -> None:
        if self._is_speaking:
            self._is_speaking = False
            self.audio_level_changed.emit(0.15)
            self.speaking_finished.emit()

    # ------------------------------------------------------------------
    # Worker Threads
    # ------------------------------------------------------------------

    def _run_mock_beep(self) -> None:
        try:
            self.first_audio_played.emit()
            if sd is not None:
                sr = 16000
                t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
                tone = (0.25 * self._volume * np.sin(2 * np.pi * 660 * t) * np.hanning(len(t))).astype(np.float32)
                self.audio_level_changed.emit(0.65)
                sd.play(tone, samplerate=sr, blocking=True)
            else:
                import winsound

                winsound.Beep(660, 200)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._playback_done.emit()

    def _get_client(self) -> object:
        if self._client is None:
            try:
                import httpx

                http_client = httpx.Client(timeout=httpx.Timeout(TOTAL_TIMEOUT_SEC, connect=CONNECT_TIMEOUT_SEC))
                self._client = ElevenLabs(api_key=self._api_key, httpx_client=http_client, timeout=TOTAL_TIMEOUT_SEC)
            except Exception:  # noqa: BLE001
                self._client = ElevenLabs(api_key=self._api_key, timeout=TOTAL_TIMEOUT_SEC)
        return self._client

    def _run_stream(self, text: str, route: str, voice_id: str, model_id: str) -> None:
        t_req = time.monotonic()
        try:
            first_chunk_ms = self._stream_once(text, voice_id, model_id)
            total_ms = int((time.monotonic() - t_req) * 1000)
            self._logger.info(
                "TTS done route=%s model=%s tts_first_ms=%s tts_total_ms=%d cancelled=%s",
                route,
                model_id,
                first_chunk_ms if first_chunk_ms is not None else "n/a",
                total_ms,
                self._cancel_event.is_set(),
            )
            if not self._cancel_event.is_set():
                self._add_monthly_usage(len(text))
        except Exception as exc:  # noqa: BLE001
            if self._cancel_event.is_set():
                return
            self._log_error(voice_id, model_id, exc)
            err_key, is_plan_err = self._classify_error(exc)

            # Automatic single retry with default voice Sarah on plan_or_permission
            if is_plan_err and voice_id != DEFAULT_VOICE_ID_EN:
                self.urdu_fallback_changed.emit(True)
                self.error_occurred.emit(tr_key("tts.err.plan_permission"))
                self._logger.warning(
                    "Plan/permission error for voice=%s; retrying once with default voice=%s",
                    voice_id,
                    DEFAULT_VOICE_ID_EN,
                )
                try:
                    self._stream_once(text, DEFAULT_VOICE_ID_EN, self._model_en())
                    if not self._cancel_event.is_set():
                        self._add_monthly_usage(len(text))
                    return
                except Exception as fb_exc:  # noqa: BLE001
                    self._log_error(DEFAULT_VOICE_ID_EN, self._model_en(), fb_exc)
                    fb_key, _ = self._classify_error(fb_exc)
                    self.error_occurred.emit(tr_key(fb_key))
                    return

            self.error_occurred.emit(tr_key(err_key))
        finally:
            self._playback_done.emit()

    def _stream_once(self, text: str, voice_id: str, model_id: str) -> int | None:
        client = self._get_client()
        t_start = time.monotonic()
        first_chunk_ms: int | None = None
        stream = client.text_to_speech.convert(
            voice_id=voice_id,
            model_id=model_id,
            text=text,
            output_format="pcm_24000",
        )

        if sd is None:
            for chunk in stream:
                if self._cancel_event.is_set():
                    break
                if chunk and first_chunk_ms is None:
                    first_chunk_ms = int((time.monotonic() - t_start) * 1000)
                    self.first_audio_played.emit()
            return first_chunk_ms

        remainder = b""
        with sd.OutputStream(samplerate=PCM_SAMPLE_RATE, channels=1, dtype="int16") as out:
            for chunk in stream:
                if self._cancel_event.is_set() or (time.monotonic() - t_start) > TOTAL_TIMEOUT_SEC:
                    break
                if not chunk:
                    continue
                data = remainder + chunk
                even_len = len(data) - (len(data) % 2)
                remainder = data[even_len:]
                if even_len == 0:
                    continue
                samples = np.frombuffer(data[:even_len], dtype=np.int16).astype(np.float32)
                scaled = np.clip(samples * self._volume, -32768.0, 32767.0).astype(np.int16)
                rms = float(np.sqrt(np.mean(np.square(scaled / 32768.0))))
                if first_chunk_ms is None:
                    first_chunk_ms = int((time.monotonic() - t_start) * 1000)
                    self.first_audio_played.emit()
                self.audio_level_changed.emit(max(0.20, min(1.0, rms * 4.5)))
                out.write(scaled.reshape(-1, 1))
        return first_chunk_ms

    def _scrub(self, text: str) -> str:
        return text.replace(self._api_key, "[REDACTED]") if self._api_key else text

    def _log_error(self, voice_id: str, model_id: str, exc: Exception) -> None:
        self._logger.error(
            "ElevenLabs error voice=%s model=%s exc=%s msg=%s",
            voice_id,
            model_id,
            type(exc).__name__,
            self._scrub(str(exc)),
        )

    @staticmethod
    def _classify_error(exc: Exception) -> tuple[str, bool]:
        low = str(exc).lower()
        if isinstance(exc, (socket.gaierror, ConnectionError, TimeoutError, OSError)) or any(
            tok in low for tok in ("timeout", "timed out", "connection", "getaddrinfo", "network")
        ):
            return "tts.err.network_timeout", False
        if any(tok in low for tok in ("402", "paid_plan", "paid plan", "subscription", "library", "payment_required")):
            return "tts.err.plan_permission", True
        if any(tok in low for tok in ("401", "403", "unauthorized", "invalid api key", "invalid_api_key")):
            return "tts.err.invalid_key", False
        if any(tok in low for tok in ("quota", "credits", "insufficient", "limit exceeded")):
            return "tts.err.quota_exceeded", False
        if "429" in low or "rate limit" in low or "too many" in low:
            return "tts.err.rate_limit", False
        if "404" in low or "not found" in low or "voice" in low or "model" in low:
            return "tts.err.not_found", False
        return "tts.err.other", False

    def fetch_female_voices(self) -> list[tuple[str, str]]:
        """Return [(display_name, voice_id)] filtered strictly to female voices."""
        if ElevenLabs is None or not self._api_key:
            return [("Sarah (Default)", DEFAULT_VOICE_ID_EN), ("Reva (Urdu)", DEFAULT_VOICE_ID_UR)]
        try:
            client = self._get_client()
            resp = client.voices.get_all()
            out: list[tuple[str, str]] = []
            for v in getattr(resp, "voices", []) or []:
                labels = getattr(v, "labels", None) or {}
                gender = str(labels.get("gender", "") if isinstance(labels, dict) else "").lower()
                if gender == "female":
                    name = str(getattr(v, "name", "Voice"))
                    vid = str(getattr(v, "voice_id", ""))
                    if vid:
                        out.append((name, vid))
            return out or [("Sarah", DEFAULT_VOICE_ID_EN), ("Reva", DEFAULT_VOICE_ID_UR)]
        except Exception:  # noqa: BLE001
            return [("Sarah", DEFAULT_VOICE_ID_EN), ("Reva", DEFAULT_VOICE_ID_UR)]
