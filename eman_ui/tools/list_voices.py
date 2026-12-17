"""CLI helper to list ElevenLabs voices available to the configured .env API key."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from elevenlabs.client import ElevenLabs


def _scrub(text: str, key: str) -> str:
    return text.replace(key, "[REDACTED]") if key else text


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        print("ELEVENLABS_API_KEY is not set in .env.")
        return 1

    try:
        client = ElevenLabs(api_key=api_key)
        response = client.voices.get_all()
        voices = getattr(response, "voices", []) or []
        print(f"Found {len(voices)} voices:")
        for voice in voices:
            name = getattr(voice, "name", "Unknown")
            vid = getattr(voice, "voice_id", "")
            labels = getattr(voice, "labels", None) or {}
            lang = labels.get("language", labels.get("accent", "-")) if isinstance(labels, dict) else "-"
            gender = labels.get("gender", "-") if isinstance(labels, dict) else "-"
            print(f" - {name} | id={vid} | lang={lang} | gender={gender}")
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to list voices: {_scrub(str(exc), api_key)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
