"""CLI test for ElevenLabs TTS latency, character counts, and multilingual output."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs

DEFAULT_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"
DEFAULT_MODEL_ID = "eleven_multilingual_v2"

TEST_CASES: list[tuple[str, str]] = [
    ("english", "Hello! I am Eman, your offline-capable desktop assistant."),
    ("roman_urdu", "Main bilkul theek hoon, bataiye main aap ki kya madad kar sakti hoon?"),
    ("urdu_script", "آپ کیسے ہیں؟ میں ایمان ہوں، آپ کی آواز کی مددگار۔"),
    ("confirm", "Are you sure you want to do this?"),
    (
        "long",
        "Your project is currently seventy percent complete, and all background services "
        "including local speech recognition and system controls are ready whenever you need them.",
    ),
]


def _classify_error(exc: Exception) -> str:
    low = str(exc).lower()
    if isinstance(exc, (socket.gaierror, ConnectionError, TimeoutError, OSError)) or any(
        tok in low for tok in ("timeout", "timed out", "connection", "getaddrinfo", "network")
    ):
        return "network_or_timeout"
    if any(tok in low for tok in ("402", "paid_plan", "paid plan", "subscription", "library", "upgrade", "payment_required")):
        return "plan_or_permission"
    if any(tok in low for tok in ("401", "403", "unauthorized", "invalid api key", "invalid_api_key")):
        return "invalid_key"
    if any(tok in low for tok in ("quota", "credits", "insufficient", "limit exceeded")):
        return "quota_exceeded"
    if "429" in low or "rate limit" in low or "too many" in low:
        return "rate_limit"
    if "404" in low or "not found" in low or "voice" in low or "model" in low:
        return "voice_or_model_not_found"
    return "other"


def _scrub(text: str, key: str) -> str:
    return text.replace(key, "[REDACTED]") if key else text


def main() -> int:
    parser = argparse.ArgumentParser(description="Test ElevenLabs TTS with 5 sample sentences.")
    parser.add_argument("--voice", default=None, help="Override ELEVENLABS_VOICE_ID")
    parser.add_argument("--model", default=None, help="Override ELEVENLABS_MODEL_ID")
    parser.add_argument("--out", default=None, help="Output folder for generated MP3 files")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("ELEVENLABS_API_KEY is not set in .env.")
        return 1

    voice_id = (args.voice or os.getenv("ELEVENLABS_VOICE_ID", "") or DEFAULT_VOICE_ID).strip()
    model_id = (args.model or os.getenv("ELEVENLABS_MODEL_ID", "") or DEFAULT_MODEL_ID).strip()

    out_dir = (
        Path(args.out).expanduser()
        if args.out
        else Path(tempfile.gettempdir()) / "eman_tts_test"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Output folder: {out_dir}")
    print(f"Using voice_id={voice_id}, model_id={model_id}\n")

    client = ElevenLabs(api_key=api_key, timeout=30.0)
    total_chars = 0

    for idx, (label, text) in enumerate(TEST_CASES, start=1):
        chars = len(text)
        total_chars += chars
        out_path = out_dir / f"{idx:02d}_{label}.mp3"
        t_start = time.perf_counter()
        t_first: float | None = None

        try:
            stream = client.text_to_speech.convert(
                voice_id=voice_id,
                model_id=model_id,
                text=text,
                output_format="mp3_44100_128",
            )
            with out_path.open("wb") as f:
                for chunk in stream:
                    if chunk:
                        if t_first is None:
                            t_first = time.perf_counter() - t_start
                        f.write(chunk)
            total_s = time.perf_counter() - t_start
            ttfa_str = f"{t_first:.2f}s" if t_first is not None else "n/a"
            print(
                f"[{idx}/5 {label}] OK | chars={chars} | ttfa={ttfa_str} | "
                f"total={total_s:.2f}s | saved={out_path.name}"
            )
        except Exception as exc:  # noqa: BLE001
            total_s = time.perf_counter() - t_start
            cat = _classify_error(exc)
            print(
                f"[{idx}/5 {label}] FAIL | chars={chars} | category={cat} | "
                f"total={total_s:.2f}s | detail={_scrub(str(exc), api_key)}"
            )

    print(f"\nTotal characters sent: {total_chars}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
