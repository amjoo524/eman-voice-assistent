"""Record local wake-word evaluation WAVs; recordings never leave this computer."""

from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

RATE = 16000
PHRASES = (
    ("wake_eman", "Eman"),
    ("wake_play_song", "Eman, play a song"),
    ("wake_volume", "Eman, volume kam karo"),
    ("background_talk", "background talk without the word Eman"),
    ("silence", "silence"),
    ("near_iman", "Iman"),
    ("near_amaan", "Amaan"),
    ("near_aiman", "Aiman"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-n", "--repeats", type=int, default=3, help="record each phrase this many times")
    parser.add_argument("--seconds", type=float, default=3.0, help="clip duration per phrase")
    args = parser.parse_args()
    if args.repeats < 1 or args.seconds <= 0:
        parser.error("--repeats and --seconds must be positive")
    out_dir = Path(__file__).resolve().parents[1] / "tests" / "audio"
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, phrase in PHRASES:
        for index in range(1, args.repeats + 1):
            input(f"Press Enter, then say: {phrase} ({index}/{args.repeats}) ")
            samples = sd.rec(int(args.seconds * RATE), samplerate=RATE, channels=1, dtype="int16")
            sd.wait()
            path = out_dir / f"{name}_{index:02}.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(RATE)
                wav.writeframes(np.asarray(samples, dtype=np.int16).tobytes())
            print(f"Saved local recording: {path}")
    print("Recordings stayed on this computer in eman_ui/tests/audio/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
