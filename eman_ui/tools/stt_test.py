"""Interactive STT accuracy test script (English, Roman Urdu, Urdu)."""

from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
import sounddevice as sd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.voice_stt import get_shared_whisper_model, normalize_audio  # noqa: E402

SAMPLE_RATE = 16000
PHRASES: list[tuple[str, str | None, str]] = [
    ("English", "en", "Hey Eman what is the time right now"),
    ("English", "en", "Open calculator and lower the volume"),
    ("Roman Urdu", None, "Aaj ka mausam kaisa hai"),
    ("Roman Urdu", None, "Koi acha sa gaana chalao"),
    ("Urdu", "ur", "آپ کیسے ہیں"),
]


def _word_error_rate(expected: str, heard: str) -> float:
    ref = re.findall(r"\w+", expected.lower())
    hyp = re.findall(r"\w+", heard.lower())
    if not ref:
        return 0.0
    dp = [[0] * (len(hyp) + 1) for _ in range(len(ref) + 1)]
    for i in range(len(ref) + 1):
        dp[i][0] = i
    for j in range(len(hyp) + 1):
        dp[0][j] = j
    for i in range(1, len(ref) + 1):
        for j in range(1, len(hyp) + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    return dp[len(ref)][len(hyp)] / len(ref)


def main() -> int:
    model = get_shared_whisper_model("base")
    if model is None:
        print("faster-whisper is not installed.")
        return 1

    total_wer = 0.0
    for idx, (label, lang, phrase) in enumerate(PHRASES, start=1):
        input(f"\n[{idx}/{len(PHRASES)} | {label}] Press Enter and read aloud:\n  \"{phrase}\"")
        print("Recording for 4.0 seconds...")
        rec = sd.rec(int(4.0 * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32")
        sd.wait()
        audio = normalize_audio(rec[:, 0])
        t0 = time.monotonic()
        segments, _info = model.transcribe(
            audio,
            language=lang,
            beam_size=3,
            condition_on_previous_text=False,
            vad_filter=True,
        )
        heard = " ".join(s.text.strip() for s in segments).strip()
        dt = time.monotonic() - t0
        wer = _word_error_rate(phrase, heard)
        total_wer += wer
        print(f"  Expected: {phrase}")
        print(f"  Heard:    {heard or '(nothing)'}")
        print(f"  WER:      {wer * 100:.1f}%  (transcribed in {dt:.2f}s)")

    print(f"\nAverage WER across {len(PHRASES)} phrases: {(total_wer / len(PHRASES)) * 100:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
