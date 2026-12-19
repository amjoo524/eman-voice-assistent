"""Measure the configured local faster-whisper STT using live mic or WAV replay."""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.voice_stt import get_shared_whisper_model, normalize_audio, whisper_language_for  # noqa: E402

RATE = 16000
PHRASES = (
    ("English", "en", "Play a song."),
    ("English", "en", "What time is it?"),
    ("Hindi", "hi", "गाना चलाओ।"),
    ("Hindi", "hi", "आज मौसम कैसा है?"),
    ("Urdu", "ur", "گانا چلاؤ۔"),
    ("Urdu", "ur", "آج موسم کیسا ہے؟"),
    ("Urdu", "ur", "پراجیکٹ کا کام کہاں تک پہنچا؟"),
    ("Roman Urdu", "ur-Latn", "gaana chalao"),
    ("Roman Urdu", "ur-Latn", "project ka kaam kahan tak pohncha"),
)


def _script(text: str) -> str:
    if any("\u0600" <= ch <= "\u06ff" for ch in text):
        return "arabic"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "devanagari"
    return "latin"


def _wer(expected: str, heard: str) -> float | None:
    if _script(expected) != _script(heard):
        return None
    ref = re.findall(r"[^\W_]+", expected.casefold(), flags=re.UNICODE)
    hyp = re.findall(r"[^\W_]+", heard.casefold(), flags=re.UNICODE)
    if not ref:
        return None
    previous = list(range(len(hyp) + 1))
    for i, token in enumerate(ref, 1):
        current = [i]
        for j, candidate in enumerate(hyp, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (token != candidate)))
        previous = current
    return previous[-1] / len(ref)


def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getframerate() != RATE or wav.getsampwidth() != 2:
            raise ValueError(f"Expected 16 kHz mono 16-bit PCM WAV: {path}")
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
    return samples.astype(np.float32) / 32768.0


def _transcribe(model: object, audio: np.ndarray, code: str) -> tuple[str, float]:
    lang = whisper_language_for(code)
    started = time.perf_counter()
    segments, _info = model.transcribe(
        normalize_audio(audio), language=lang, beam_size=3,
        condition_on_previous_text=False, vad_filter=True,
    )
    heard = " ".join(segment.text.strip() for segment in segments).strip()
    return heard, time.perf_counter() - started


def _replay_rows(audio_dir: Path) -> list[tuple[Path, str, str]]:
    expected_path = audio_dir / "expected.csv"
    rows = []
    with expected_path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            wav_path = audio_dir / row["file"]
            if not wav_path.is_file():
                print(f"Missing WAV: {wav_path}", file=sys.stderr)
                continue
            label = row["language"].strip()
            code = {
                "english": "en", "hindi": "hi", "urdu": "ur",
                "roman urdu": "ur-Latn", "roman_urdu": "ur-Latn",
                "auto": "auto",
            }.get(label.casefold(), label)
            rows.append((wav_path, code, row.get("expected text", row.get("expected_text", ""))))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("live", "replay"))
    parser.add_argument("--model", default="base")
    parser.add_argument("--audio-dir", type=Path, default=ROOT / "tests" / "audio")
    args = parser.parse_args()

    try:
        model = get_shared_whisper_model(args.model)
    except Exception as exc:
        print(f"Could not load faster-whisper model {args.model}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if model is None:
        print("faster-whisper is not installed; install project requirements before running this test.", file=sys.stderr)
        return 1

    if args.mode == "replay":
        try:
            samples = _replay_rows(args.audio_dir)
        except OSError as exc:
            print(f"Cannot read expected.csv: {exc}", file=sys.stderr)
            return 1
    else:
        try:
            import sounddevice as sd
        except ImportError:
            print("Live mode needs sounddevice; use replay mode or install requirements.", file=sys.stderr)
            return 1
        samples = []
        for language, code, phrase in PHRASES:
            input(f"Press Enter and say [{language}]: {phrase} ")
            audio = sd.rec(4 * RATE, samplerate=RATE, channels=1, dtype="float32")
            sd.wait()
            samples.append((audio[:, 0], language, code, phrase))

    results_path = args.audio_dir / f"stt_results_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    results_path.parent.mkdir(parents=True, exist_ok=True)
    with results_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=("engine", "model", "language", "language_code", "expected_text", "heard_text", "seconds", "wer", "manual_roman_urdu_review"))
        writer.writeheader()
        for item in samples:
            if args.mode == "replay":
                path, code, expected = item
                try:
                    audio = _read_wav(path)
                except (OSError, ValueError) as exc:
                    print(f"Skipping {path.name}: {exc}")
                    continue
                language = code
            else:
                audio, language, code, expected = item
            try:
                heard, elapsed = _transcribe(model, audio, code)
                wer = None if code == "ur-Latn" else _wer(expected, heard)
                record = {"engine": "faster-whisper", "model": args.model, "language": language, "language_code": whisper_language_for(code) or "auto", "expected_text": expected, "heard_text": heard, "seconds": f"{elapsed:.3f}", "wer": "" if wer is None else f"{wer:.4f}", "manual_roman_urdu_review": "mark y/n" if code == "ur-Latn" else ""}
                writer.writerow(record)
                print(f"Engine: {record['engine']} | language code: {record['language_code']} | expected: {expected} | heard: {heard} | time: {elapsed:.2f}s | WER: {record['wer'] or 'not calculated; manual review'}")
            except Exception as exc:
                print(f"Transcription failed for {expected!r}: {type(exc).__name__}: {exc}")
    print(f"CSV results: {results_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
