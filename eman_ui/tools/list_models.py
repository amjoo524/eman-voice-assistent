"""Helper CLI to list Gemini models available to the configured .env API key."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from google import genai


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("GEMINI_API_KEY is not set in .env.")
        return 1

    print("Available Gemini models:")
    try:
        with genai.Client(api_key=api_key) as client:
            for model in client.models.list():
                name = getattr(model, "name", str(model))
                print(f" - {name}")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).replace(api_key, "[REDACTED]")
        print(f"Failed to list models: {msg}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
