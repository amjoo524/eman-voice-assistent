"""Gemini-powered BrainBackend using the official google-genai SDK with streaming & timeouts."""

from __future__ import annotations

import ast
import concurrent.futures
import logging
import os
import re
import socket
import threading
import time
from collections import deque
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from core.brain import BrainBackend
from core.ollama_client import (
    OLLAMA_SYSTEM_INSTRUCTION,
    OllamaError,
    get_ollama_host,
    get_ollama_model,
    get_ollama_timeout_sec,
    is_ollama_enabled,
    stream_ollama_chat,
)
from core.strings_en import tr_key

SYSTEM_INSTRUCTION = (
    "You are Eman, a friendly Windows voice assistant with full system control and live Google Search access. "
    "Reply in the same language the user writes in (Urdu, Roman Urdu, English, Hindi). "
    "Keep answers short and clear (1 to 3 sentences) because replies may be spoken aloud. "
    "Use Google Search whenever asked about live weather, news, scores, prices, or current events. "
    "If you are unsure or do not know, say so honestly. "
    "When the user asks you to perform an action on their Windows PC (even in Urdu or Roman Urdu), "
    "do NOT say you lack access—append exactly ONE action tag at the very end of your reply:\n"
    "- Play music/song from PC: [[ACTION:PLAY_SONG|query=<optional song name>]]\n"
    "- Open an app (notepad, calc, chrome, edge, explorer, cmd, terminal, paint, vscode, settings, taskmgr, spotify): [[ACTION:OPEN_APP|target=<app>]]\n"
    "- Open a website/YouTube/URL: [[ACTION:OPEN_URL|url=<https://...>]]\n"
    "- Open a folder (music, downloads, documents, desktop, pictures): [[ACTION:OPEN_FOLDER|target=<folder>]]\n"
    "- Change volume (up, down, mute): [[ACTION:VOLUME|dir=<up|down|mute>]]\n"
    "- Create/write a text file on Desktop/Documents: [[ACTION:CREATE_FILE|name=<filename.txt>|content=<text>]]\n"
    "- Take a screenshot: [[ACTION:SCREENSHOT]]\n"
    "- Lock PC: [[ACTION:LOCK_PC]]\n"
    "- Shutdown or restart PC: [[ACTION:POWER|mode=<shutdown|restart>]]\n"
    "- Delete a file or folder: [[ACTION:DELETE|target=<name>]]\n"
    "- Send a WhatsApp message: [[ACTION:WHATSAPP_SEND|to=<recipient>|message=<text>]]"
)

DEFAULT_MODEL = "gemini-3.8-flash"
CONNECT_TIMEOUT_SEC = 10.0
DEFAULT_READ_TIMEOUT_SEC = 45.0

_STATUS_CODE_RE = re.compile(r"\b(400|401|403|404|429|500|502|503|504)\b")
_RETRY_SEC_RE = re.compile(r"(?:retry(?:delay| in)?[:\s'\"]*)(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def is_mock_brain_enabled() -> bool:
    """Return True when EMAN_USE_MOCK_BRAIN=1/true is set in environment."""
    return os.getenv("EMAN_USE_MOCK_BRAIN", "0").strip().lower() in ("1", "true", "yes")


class _WorkerSignals(QObject):
    """Qt signals bridged from the background QRunnable to the UI thread."""

    finished = Signal(str)
    failed = Signal(str)
    cancelled = Signal()
    first_chunk = Signal()
    chunk_received = Signal(str)
    retry = Signal(str)
    backend_used = Signal(str)


class _GeminiWorker(QRunnable):
    """Background worker executing one streaming Gemini request with timing logs."""

    def __init__(
        self,
        client: genai.Client | None,
        api_key: str,
        model_name: str,
        fallback_model: str,
        messages: list[dict[str, str]],
        request_id: int,
        read_timeout_sec: float,
        logger: logging.Logger,
        *,
        ollama_enabled: bool = False,
        ollama_host: str = "",
        ollama_model: str = "",
        ollama_timeout_sec: float = 30.0,
        allow_gemini_fallback: bool = True,
        offline_fallback_reply: str = "",
    ) -> None:
        super().__init__()
        self._client = client
        self._api_key = api_key
        self._model_name = model_name
        self._fallback_model = fallback_model
        self._messages = messages
        self._request_id = request_id
        self._read_timeout_sec = read_timeout_sec
        self._logger = logger
        self._ollama_enabled = ollama_enabled
        self._ollama_host = ollama_host or get_ollama_host()
        self._ollama_model = ollama_model or get_ollama_model()
        self._ollama_timeout_sec = ollama_timeout_sec
        self._allow_gemini_fallback = allow_gemini_fallback
        self._offline_fallback_reply = offline_fallback_reply
        self._cancel_event = threading.Event()
        self.signals = _WorkerSignals()

    def cancel(self) -> None:
        self._cancel_event.set()

    def _scrub(self, text: str) -> str:
        if self._api_key and self._api_key in text:
            return text.replace(self._api_key, "[REDACTED]")
        return text

    def _build_contents(self) -> tuple[list[types.Content], int]:
        contents: list[types.Content] = []
        prompt_chars = len(SYSTEM_INSTRUCTION)
        for item in self._messages[-10:]:
            role = "model" if item.get("role") == "model" else "user"
            txt = str(item.get("text", "")).strip()
            if txt:
                prompt_chars += len(txt)
                contents.append(
                    types.Content(
                        role=role,
                        parts=[types.Part.from_text(text=txt)],
                    )
                )
        return contents, prompt_chars

    def _stream_model(
        self, model_name: str, contents: list[types.Content], prompt_chars: int
    ) -> tuple[str, bool]:
        """Stream response chunks and log start, first-byte, and end timings."""
        use_search = os.getenv("GEMINI_USE_SEARCH", "false").strip().lower() in ("1", "true", "yes")
        tools = [types.Tool(google_search=types.GoogleSearch())] if use_search else None

        t_start = time.monotonic()
        t_first_byte: float | None = None
        self._logger.info(
            "req=#%d start model=%s prompt_chars=%d connect_timeout=%.1fs read_timeout=%.1fs",
            self._request_id,
            model_name,
            prompt_chars,
            CONNECT_TIMEOUT_SEC,
            self._read_timeout_sec,
        )

        parts: list[str] = []
        stream = self._client.models.generate_content_stream(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                tools=tools,
            ),
        )
        for chunk in stream:
            if self._cancel_event.is_set():
                break
            chunk_text = getattr(chunk, "text", None) or ""
            if chunk_text:
                if t_first_byte is None:
                    t_first_byte = time.monotonic()
                    self._logger.info(
                        "req=#%d first_byte model=%s ttfb=%.2fs",
                        self._request_id,
                        model_name,
                        t_first_byte - t_start,
                    )
                    self.signals.first_chunk.emit()
                self.signals.chunk_received.emit(chunk_text)
                parts.append(chunk_text)

        t_end = time.monotonic()
        reply = "".join(parts).strip()
        self._logger.info(
            "req=#%d end model=%s total=%.2fs reply_chars=%d cancelled=%s",
            self._request_id,
            model_name,
            t_end - t_start,
            len(reply),
            self._cancel_event.is_set(),
        )
        if reply:
            return reply, False
        return "", True

    @staticmethod
    def _is_connection_error(exc: Exception) -> bool:
        """True only for transient connection-level network errors (eligible for 1 retry)."""
        if isinstance(exc, (socket.gaierror, ConnectionError, OSError)) and not isinstance(
            exc, TimeoutError
        ):
            return True
        low = str(exc).lower()
        return any(
            tok in low
            for tok in (
                "connecterror",
                "readerror",
                "getaddrinfo",
                "connection aborted",
                "connection reset",
                "forcibly closed",
            )
        )

    def _run_with_timeout(
        self, model_name: str, contents: list[types.Content], prompt_chars: int
    ) -> tuple[str, bool]:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(self._stream_model, model_name, contents, prompt_chars)
            total_budget = CONNECT_TIMEOUT_SEC + self._read_timeout_sec
            return future.result(timeout=total_budget)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def run(self) -> None:
        if self._cancel_event.is_set():
            self.signals.cancelled.emit()
            return

        if self._ollama_enabled:
            self._logger.info(
                "req=#%d start backend=ollama model=%s host=%s timeout=%.1fs",
                self._request_id,
                self._ollama_model,
                self._ollama_host,
                self._ollama_timeout_sec,
            )
            try:
                reply, ttfb_sec, total_sec = stream_ollama_chat(
                    self._messages,
                    OLLAMA_SYSTEM_INSTRUCTION,
                    host=self._ollama_host,
                    model=self._ollama_model,
                    timeout_sec=self._ollama_timeout_sec,
                    cancel_event=self._cancel_event,
                    on_first_chunk=self.signals.first_chunk.emit,
                    on_chunk=self.signals.chunk_received.emit,
                )
                if self._cancel_event.is_set():
                    self.signals.cancelled.emit()
                    return
                self._logger.info(
                    "req=#%d end backend=ollama model=%s ttfb=%.2fs total=%.2fs reply_chars=%d",
                    self._request_id,
                    self._ollama_model,
                    ttfb_sec or 0.0,
                    total_sec,
                    len(reply),
                )
                self.signals.backend_used.emit("ollama")
                self.signals.finished.emit(reply)
                return
            except OllamaError as exc:
                if self._cancel_event.is_set():
                    self.signals.cancelled.emit()
                    return
                self._logger.warning(
                    "req=#%d primary=ollama failed (%s); falling back to %s",
                    self._request_id,
                    exc,
                    "gemini" if self._allow_gemini_fallback else "offline_stub",
                )
                if not self._allow_gemini_fallback:
                    self.signals.backend_used.emit("local brain")
                    self.signals.finished.emit(
                        self._offline_fallback_reply or tr_key("brain.offline_local_reply")
                    )
                    return
                if not self._api_key or self._client is None:
                    self._logger.error(
                        "req=#%d fallback=gemini unavailable (no API key configured)",
                        self._request_id,
                    )
                    self.signals.failed.emit(tr_key("brain.err.network_or_timeout"))
                    return
                self.signals.retry.emit("fallback")

        self.signals.backend_used.emit("gemini")
        contents, prompt_chars = self._build_contents()
        retried_conn = False

        while True:
            if self._cancel_event.is_set():
                self.signals.cancelled.emit()
                return
            try:
                reply, blocked = self._run_with_timeout(self._model_name, contents, prompt_chars)
                if self._cancel_event.is_set():
                    self.signals.cancelled.emit()
                    return
                if blocked or not reply:
                    self._logger.warning(
                        "req=#%d model=%s empty_or_blocked",
                        self._request_id,
                        self._model_name,
                    )
                    self.signals.failed.emit(tr_key("brain.err.empty_or_blocked"))
                else:
                    self.signals.finished.emit(reply)
                return
            except (concurrent.futures.TimeoutError, TimeoutError) as exc:
                self._log_exception(self._model_name, exc)
                if self._cancel_event.is_set():
                    self.signals.cancelled.emit()
                else:
                    self.signals.failed.emit(tr_key("brain.err.network_or_timeout"))
                return
            except Exception as exc:  # noqa: BLE001
                self._log_exception(self._model_name, exc)
                if self._cancel_event.is_set():
                    self.signals.cancelled.emit()
                    return

                # At most ONE automatic retry after 2s for connection-level errors (never 429)
                if not retried_conn and self._is_connection_error(exc):
                    retried_conn = True
                    self._logger.info(
                        "req=#%d connection error; retrying once in 2.0s",
                        self._request_id,
                    )
                    self.signals.retry.emit("connection")
                    if self._cancel_event.wait(2.0):
                        self.signals.cancelled.emit()
                        return
                    continue

                err_msg, is_free_tier_zero = self._classify_error(exc)
                if (
                    is_free_tier_zero
                    and self._fallback_model
                    and self._fallback_model != self._model_name
                ):
                    self._logger.info(
                        "req=#%d primary=%s unavailable on free tier; using fallback=%s",
                        self._request_id,
                        self._model_name,
                        self._fallback_model,
                    )
                    self.signals.retry.emit("fallback")
                    try:
                        fb_reply, fb_blocked = self._run_with_timeout(
                            self._fallback_model, contents, prompt_chars
                        )
                        if not fb_blocked and fb_reply:
                            self.signals.finished.emit(fb_reply)
                            return
                        self.signals.failed.emit(tr_key("brain.err.empty_or_blocked"))
                        return
                    except (concurrent.futures.TimeoutError, TimeoutError) as fb_exc:
                        self._log_exception(self._fallback_model, fb_exc)
                        self.signals.failed.emit(tr_key("brain.err.network_or_timeout"))
                        return
                    except Exception as fb_exc:  # noqa: BLE001
                        self._log_exception(self._fallback_model, fb_exc)
                        fb_msg, _ = self._classify_error(fb_exc)
                        self.signals.failed.emit(fb_msg)
                        return

                self.signals.failed.emit(err_msg)
                return

    def _log_exception(self, model_name: str, exc: Exception) -> None:
        info = self._extract_error_info(exc)
        self._logger.error(
            "req=#%d model=%s exc=%s status=%s error_status=%s msg=%s",
            self._request_id,
            model_name,
            type(exc).__name__,
            info["status_code"] or "none",
            info["error_status"] or "none",
            self._scrub(info["message"] or str(exc)),
        )

    @staticmethod
    def _extract_status_code(exc: Exception) -> int | None:
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        if isinstance(code, int):
            return code
        match = _STATUS_CODE_RE.search(str(exc))
        return int(match.group(1)) if match else None

    @classmethod
    def _extract_error_info(cls, exc: Exception) -> dict[str, object]:
        """Extract structured error fields from google-genai exceptions."""
        raw = str(exc)
        payload: dict[str, object] = {}

        for attr in ("details", "response_json"):
            val = getattr(exc, attr, None)
            if isinstance(val, dict):
                payload = val
                break

        if not payload:
            brace_idx = raw.find("{")
            if brace_idx >= 0:
                try:
                    parsed = ast.literal_eval(raw[brace_idx:])
                    if isinstance(parsed, dict):
                        payload = parsed
                except (ValueError, SyntaxError):
                    pass

        err_obj = payload.get("error") if isinstance(payload.get("error"), dict) else payload
        if not isinstance(err_obj, dict):
            err_obj = {}

        status_code = err_obj.get("code") or cls._extract_status_code(exc)
        if not isinstance(status_code, int):
            status_code = cls._extract_status_code(exc)

        error_status = str(err_obj.get("status") or getattr(exc, "status", "") or "")
        message = str(err_obj.get("message") or getattr(exc, "message", "") or raw)

        violations: list[dict[str, object]] = []
        retry_delay = ""
        details = err_obj.get("details")
        if isinstance(details, list):
            for entry in details:
                if not isinstance(entry, dict):
                    continue
                if isinstance(entry.get("violations"), list):
                    for v in entry["violations"]:
                        if isinstance(v, dict):
                            violations.append(v)
                if "retryDelay" in entry:
                    retry_delay = str(entry["retryDelay"])

        return {
            "status_code": status_code,
            "error_status": error_status,
            "message": message,
            "violations": violations,
            "retry_delay": retry_delay,
            "raw": raw,
        }

    @classmethod
    def _classify_error(cls, exc: Exception) -> tuple[str, bool]:
        """Classify exception into (user_message, is_429_free_tier_zero) using structured details."""
        info = cls._extract_error_info(exc)
        code = info["status_code"]
        err_status = str(info["error_status"]).upper()
        message = str(info["message"])
        low_msg = message.lower()
        low_raw = str(info["raw"]).lower()
        violations = info["violations"] if isinstance(info["violations"], list) else []

        if isinstance(exc, (socket.gaierror, ConnectionError, OSError, TimeoutError)) or code == 504 or any(
            tok in low_raw
            for tok in (
                "timeout",
                "timed out",
                "deadline_exceeded",
                "connecterror",
                "readerror",
                "getaddrinfo",
                "name resolution",
                "nodename",
                "connection aborted",
                "connection reset",
                "forcibly closed",
                "network is unreachable",
            )
        ):
            return tr_key("brain.err.network_or_timeout"), False

        if any(tok in low_raw for tok in ("safety", "blocked", "blocklist", "prohibited")):
            return tr_key("brain.err.empty_or_blocked"), False

        if code == 429 or err_status == "RESOURCE_EXHAUSTED":
            retry_hint = ""
            delay_str = str(info["retry_delay"] or "")
            m_delay = re.search(r"(\d+(?:\.\d+)?)s", delay_str) or _RETRY_SEC_RE.search(message)
            if m_delay:
                secs = max(1, int(round(float(m_delay.group(1)))))
                if secs <= 600:
                    retry_hint = tr_key("brain.err.retry_hint", seconds=secs)

            # Inspect structured QuotaFailure violations first
            is_limit_zero = False
            is_daily = False
            is_minute = False

            for v in violations:
                q_val = str(v.get("quotaValue", "")).strip()
                q_id = str(v.get("quotaId", "")).lower()
                q_metric = str(v.get("quotaMetric", "")).lower()
                q_desc = str(v.get("description", "")).lower()

                if q_val == "0":
                    is_limit_zero = True
                if any(tok in q_id or tok in q_desc for tok in ("perday", "per_day", "per day", "rpd")):
                    is_daily = True
                if any(tok in q_id or tok in q_desc for tok in ("perminute", "per_minute", "per minute", "rpm")):
                    is_minute = True
                if "per_day" in q_metric:
                    is_daily = True

            if (
                is_limit_zero
                or "limit: 0" in low_msg
                or "not available on the free tier" in low_msg
                or "not supported on the free tier" in low_msg
            ):
                return tr_key("brain.err.free_tier_unavailable"), True
            if is_daily or any(tok in low_msg for tok in ("per day", "daily", "perday", "rpd")):
                return tr_key("brain.err.rate_limit_daily") + retry_hint, False
            if is_minute:
                return tr_key("brain.err.rate_limit_minute") + retry_hint, False
            return tr_key("brain.err.rate_limit_minute") + retry_hint, False

        if code in (400, 401, 403) or any(
            tok in low_raw
            for tok in ("api_key_invalid", "invalid api key", "api key not valid", "permission_denied", "unauthenticated")
        ):
            return tr_key("brain.err.bad_key"), False

        if code == 404 or err_status == "NOT_FOUND" or "is not found" in low_msg:
            return tr_key("brain.err.model"), False

        return tr_key("brain.err.unknown"), False


class GeminiBackend(BrainBackend):
    """Non-blocking, single-in-flight queued LLM backend (Ollama primary, Gemini fallback)."""

    request_cancelled = Signal()
    backend_used = Signal(str)

    class _SafeSdkRetryFilter(logging.Filter):
        """Keep SDK retry events while discarding transport details that could contain secrets."""
        def filter(self, record: logging.LogRecord) -> bool:
            if record.levelno < logging.INFO:
                return False
            record.msg = "Gemini SDK automatic retry/backoff event"
            record.args = ()
            record.exc_info = None
            return True

    def __init__(self, project_root: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._project_root = project_root
        self._load_env()
        self._logger = self._build_logger(project_root / "logs" / "eman.log")
        self._queue: deque[tuple[list[dict[str, str]], str]] = deque()
        self._active_worker: _GeminiWorker | None = None
        self._client: genai.Client | None = None
        self._request_counter = 0
        self._latest_request_id = 0

        self._logger.info(
            "Startup configured primary=ollama model=%s host=%s enabled=%s | fallback=gemini model=%s read_timeout=%.1fs mock_brain=%s",
            get_ollama_model(),
            get_ollama_host(),
            is_ollama_enabled(),
            self._model_name,
            self._read_timeout_sec,
            is_mock_brain_enabled(),
        )

    def _load_env(self) -> None:
        env_local = self._project_root / ".env"
        env_parent = self._project_root.parent / ".env"
        if env_local.exists():
            load_dotenv(env_local, override=False)
        elif env_parent.exists():
            load_dotenv(env_parent, override=False)

    @staticmethod
    def _build_logger(log_path: Path) -> logging.Logger:
        logger = logging.getLogger("eman.gemini_backend")
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                handler = logging.FileHandler(log_path, encoding="utf-8")
                handler.setFormatter(
                    logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
                )
                handler._eman_owned = True  # type: ignore[attr-defined]
                logger.addHandler(handler)
            except OSError:
                pass
        try:
            import google.genai._api_client as sdk_api_client

            sdk_logger = sdk_api_client.logger
            sdk_logger.setLevel(logging.INFO)
            sdk_logger.propagate = False
            if not any(getattr(handler, "_eman_safe_retry", False) for handler in sdk_logger.handlers):
                sdk_handler = logging.FileHandler(log_path, encoding="utf-8")
                sdk_handler.setFormatter(logging.Formatter("%(asctime)s [SDK] %(message)s"))
                sdk_handler.addFilter(GeminiBackend._SafeSdkRetryFilter())
                sdk_handler._eman_safe_retry = True  # type: ignore[attr-defined]
                sdk_logger.addHandler(sdk_handler)
        except (ImportError, AttributeError, OSError):
            logger.info("Gemini SDK retry events unavailable for this SDK build")
        return logger

    @property
    def _api_key(self) -> str:
        return os.getenv("GEMINI_API_KEY", "").strip()

    @property
    def _model_name(self) -> str:
        return os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

    @property
    def _fallback_model(self) -> str:
        return os.getenv("GEMINI_FALLBACK_MODEL", "").strip()

    @property
    def _read_timeout_sec(self) -> float:
        raw = os.getenv("GEMINI_TIMEOUT_S", str(DEFAULT_READ_TIMEOUT_SEC)).strip()
        try:
            return max(5.0, float(raw))
        except ValueError:
            return DEFAULT_READ_TIMEOUT_SEC

    @property
    def is_busy(self) -> bool:
        """Return True while a Gemini request is currently in flight."""
        return self._active_worker is not None

    @property
    def ollama_enabled(self) -> bool:
        return is_ollama_enabled()

    def has_api_key(self) -> bool:
        return bool(self._api_key)

    def can_answer(self) -> bool:
        return self.ollama_enabled or self.has_api_key()

    def log_mode_decision(self, detail: str) -> None:
        """Log mode, connectivity check result, and chosen backend to logs/eman.log."""
        self._logger.info("ModeDecision %s", detail)

    def cancel_current(self) -> None:
        """Cancel the active in-flight request, invalidate stale callbacks, and clear queued items."""
        self._queue.clear()
        self._latest_request_id += 1
        if self._active_worker is not None:
            self._active_worker.cancel()
            self._active_worker = None

    @staticmethod
    def _close_log_handlers() -> None:
        """Close and remove file handlers attached by GeminiBackend."""
        logger = logging.getLogger("eman.gemini_backend")
        for handler in list(logger.handlers):
            if getattr(handler, "_eman_owned", False) or isinstance(handler, logging.FileHandler):
                logger.removeHandler(handler)
                handler.close()
        try:
            import google.genai._api_client as sdk_api_client

            sdk_logger = sdk_api_client.logger
            for handler in list(sdk_logger.handlers):
                if getattr(handler, "_eman_safe_retry", False):
                    sdk_logger.removeHandler(handler)
                    handler.close()
        except (ImportError, AttributeError):
            pass

    def shutdown(self) -> None:
        """Cancel active requests, close the Gemini client, and release log file handles."""
        self.cancel_current()
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None
        self._close_log_handlers()

    def generate_reply(
        self,
        messages: list[dict[str, str]],
        language: str,
        *,
        allow_gemini_fallback: bool = True,
    ) -> None:
        """Enqueue an LLM request; runs strictly one request at a time in FIFO order."""
        if not self.can_answer():
            self.error_occurred.emit(tr_key("brain.no_key"))
            return

        self._queue.append((list(messages), language, allow_gemini_fallback))
        if self._active_worker is None:
            self._dispatch_next()

    def _dispatch_next(self) -> None:
        if not self._queue or self._active_worker is not None:
            return

        item = self._queue.popleft()
        if len(item) == 3:
            messages, _language, allow_gemini_fallback = item
        else:
            messages, _language = item
            allow_gemini_fallback = True
        read_timeout = self._read_timeout_sec
        if self._client is None and self.has_api_key():
            # Separate connect (10s) and read (GEMINI_TIMEOUT_S) via httpx.Timeout when available
            try:
                import httpx

                http_opts = types.HttpOptions(
                    timeout=int((CONNECT_TIMEOUT_SEC + read_timeout) * 1000),
                    client_args={"timeout": httpx.Timeout(read_timeout, connect=CONNECT_TIMEOUT_SEC)},
                )
            except Exception:  # noqa: BLE001
                http_opts = types.HttpOptions(timeout=int(read_timeout * 1000))

            self._client = genai.Client(api_key=self._api_key, http_options=http_opts)

        self._request_counter += 1
        self._latest_request_id = self._request_counter
        req_id = self._request_counter
        worker = _GeminiWorker(
            client=self._client,
            api_key=self._api_key,
            model_name=self._model_name,
            fallback_model=self._fallback_model,
            messages=messages,
            request_id=req_id,
            read_timeout_sec=read_timeout,
            logger=self._logger,
            ollama_enabled=self.ollama_enabled,
            ollama_host=get_ollama_host(),
            ollama_model=get_ollama_model(),
            ollama_timeout_sec=get_ollama_timeout_sec(),
            allow_gemini_fallback=allow_gemini_fallback,
            offline_fallback_reply=tr_key("brain.offline_local_reply"),
        )
        self._active_worker = worker
        worker.signals.finished.connect(
            lambda reply, w=worker: self._on_worker_done(w, reply=reply)
        )
        worker.signals.failed.connect(
            lambda err, w=worker: self._on_worker_done(w, error=err)
        )
        worker.signals.cancelled.connect(
            lambda w=worker: self._on_worker_done(w, cancelled=True)
        )
        worker.signals.first_chunk.connect(
            lambda rid=req_id: self._emit_if_current(rid, self.first_chunk.emit)
        )
        worker.signals.chunk_received.connect(
            lambda chunk, rid=req_id: self._emit_if_current(rid, self.chunk_received.emit, chunk)
        )
        worker.signals.retry.connect(
            lambda reason, rid=req_id: self._emit_if_current(rid, self.retry_occurred.emit, reason)
        )
        worker.signals.backend_used.connect(
            lambda name, rid=req_id: self._emit_if_current(rid, self.backend_used.emit, name)
        )
        QThreadPool.globalInstance().start(worker)

    def _emit_if_current(self, req_id: int, fn, *args: object) -> None:
        if req_id == self._latest_request_id:
            fn(*args)

    def _on_worker_done(
        self,
        worker: _GeminiWorker,
        reply: str | None = None,
        error: str | None = None,
        cancelled: bool = False,
    ) -> None:
        if self._active_worker is worker:
            self._active_worker = None
        if worker._request_id != self._latest_request_id:
            self._logger.info("req=#%d stale worker result ignored", worker._request_id)
            if cancelled:
                self.request_cancelled.emit()
            if self._queue:
                self._dispatch_next()
            return
        if cancelled:
            self.request_cancelled.emit()
        elif reply is not None:
            self.reply_ready.emit(reply)
        elif error is not None:
            self.error_occurred.emit(error)
        if self._queue:
            self._dispatch_next()
