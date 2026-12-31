"""Lightweight streaming client for local Ollama (/api/chat) using stdlib urllib."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

DEFAULT_OLLAMA_HOST = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:1.7b"
DEFAULT_OLLAMA_CONNECT_TIMEOUT_SEC = 3.0
DEFAULT_OLLAMA_READ_TIMEOUT_SEC = 30.0

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

OLLAMA_SYSTEM_INSTRUCTION = (
    "You are Eman, a friendly and intelligent personal AI assistant. "
    "Always answer the user's question or greeting directly and naturally in 1 to 2 short sentences. "
    "NEVER repeat or echo the user's words back to them. "
    "NEVER claim you created, updated, saved, or deleted any file, or sent any message. "
    "If you cannot perform a file or system action directly, say so honestly. "
    "Match the user's language (English, Roman Urdu, Urdu, Hindi). "
    "For example, if the user says 'Salam' or 'kaise ho', reply warmly like "
    "'Walaikum Assalam! Main bilkul theek hoon, batayein main aapki kya madad kar sakti hoon?'"
)


class OllamaError(RuntimeError):
    """Raised when local Ollama is unreachable, times out, or returns an API error."""


def is_ollama_enabled() -> bool:
    """Return True unless OLLAMA_ENABLED is explicitly disabled."""
    return os.getenv("OLLAMA_ENABLED", "1").strip().lower() not in ("0", "false", "no")


def get_ollama_host() -> str:
    return (os.getenv("OLLAMA_HOST", DEFAULT_OLLAMA_HOST).strip() or DEFAULT_OLLAMA_HOST).rstrip("/")


def get_ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL).strip() or DEFAULT_OLLAMA_MODEL


def get_ollama_timeout_sec() -> float:
    raw = os.getenv("OLLAMA_TIMEOUT_S", str(DEFAULT_OLLAMA_READ_TIMEOUT_SEC)).strip()
    try:
        return max(2.0, float(raw))
    except ValueError:
        return DEFAULT_OLLAMA_READ_TIMEOUT_SEC


def strip_think_tags(text: str) -> str:
    """Remove optional <think>...</think> reasoning blocks emitted by Qwen3 models."""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    if "<think>" in cleaned.lower():
        cleaned = cleaned.split("<think>", 1)[0]
    return cleaned.strip()


def stream_ollama_chat(
    messages: list[dict[str, str]],
    system_instruction: str,
    *,
    host: str | None = None,
    model: str | None = None,
    timeout_sec: float | None = None,
    cancel_event: threading.Event | None = None,
    on_first_chunk: Callable[[], None] | None = None,
    on_chunk: Callable[[str], None] | None = None,
) -> tuple[str, float | None, float]:
    """Stream a chat completion from Ollama `/api/chat`.

    Returns (reply_text, ttfb_sec, total_sec). Raises OllamaError on failure.
    """
    base_url = (host or get_ollama_host()).rstrip("/")
    model_name = model or get_ollama_model()
    req_timeout = timeout_sec if timeout_sec is not None else get_ollama_timeout_sec()

    ollama_messages: list[dict[str, str]] = []
    if system_instruction.strip():
        ollama_messages.append({"role": "system", "content": system_instruction.strip()})
    for item in messages[-10:]:
        role = "assistant" if item.get("role") == "model" else "user"
        txt = str(item.get("text", "")).strip()
        if txt:
            ollama_messages.append({"role": role, "content": txt})

    payload = {
        "model": model_name,
        "messages": ollama_messages,
        "stream": True,
        "think": False,
        "keep_alive": "10m",
        "options": {
            "num_ctx": 2048,
            "num_predict": 160,
            "temperature": 0.6,
            "top_p": 0.9,
            "repeat_penalty": 1.15,
        },
    }
    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t_start = time.monotonic()
    t_first: float | None = None
    parts: list[str] = []
    in_think = False

    try:
        with urllib.request.urlopen(req, timeout=req_timeout) as resp:
            status = getattr(resp, "status", 200)
            if status and int(status) >= 400:
                raise OllamaError(f"Ollama HTTP {status}")
            for raw_line in resp:
                if cancel_event is not None and cancel_event.is_set():
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except ValueError as exc:
                    raise OllamaError(f"Malformed Ollama JSON chunk: {exc}") from exc
                if chunk.get("error"):
                    raise OllamaError(str(chunk["error"]))

                token = str((chunk.get("message") or {}).get("content", "") or "")
                if token:
                    # Suppress <think>...</think> blocks from streaming into voice/chat UI
                    if "<think>" in token:
                        in_think = True
                    if in_think:
                        if "</think>" in token:
                            token = token.split("</think>", 1)[1]
                            in_think = False
                        else:
                            token = ""
                    if token:
                        if t_first is None:
                            t_first = time.monotonic() - t_start
                            if on_first_chunk is not None:
                                on_first_chunk()
                        if on_chunk is not None:
                            on_chunk(token)
                        parts.append(token)
                if chunk.get("done"):
                    break
    except OllamaError:
        raise
    except urllib.error.HTTPError as exc:
        raise OllamaError(f"Ollama HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OllamaError(f"Ollama unavailable/timeout: {type(exc).__name__}") from exc

    total_sec = time.monotonic() - t_start
    reply = strip_think_tags("".join(parts))
    if not reply and (cancel_event is None or not cancel_event.is_set()):
        raise OllamaError("Ollama returned an empty response.")
    return reply, t_first, total_sec
