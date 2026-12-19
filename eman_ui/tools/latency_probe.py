"""Run three timing samples for Eman's brain, local brain, STT WAVs, and TTS."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def summary(name: str, samples: list[tuple[float, float | None]], errors: list[str]) -> None:
    if samples:
        totals = [x[0] for x in samples]
        firsts = [x[1] for x in samples if x[1] is not None]
        print(f"{name}: total min/median/max={min(totals):.3f}/{statistics.median(totals):.3f}/{max(totals):.3f}s; "
              f"first min/median/max={'/'.join(f'{v:.3f}' for v in (min(firsts), statistics.median(firsts), max(firsts))) if firsts else 'not measured'}")
    else:
        print(f"{name}: not measured" + (f" ({'; '.join(errors)})" if errors else ""))


def probe_gemini_direct(runs: int) -> None:
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types

    load_dotenv(ROOT / ".env")
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        summary("Gemini direct", [], ["GEMINI_API_KEY not configured"])
        return
    client = genai.Client(api_key=key)
    model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    samples, errors = [], []
    try:
        for _ in range(runs):
            start, first = time.perf_counter(), None
            try:
                stream = client.models.generate_content_stream(
                    model=model,
                    contents="Reply with exactly OK.",
                    config=types.GenerateContentConfig(max_output_tokens=16),
                )
                for chunk in stream:
                    if getattr(chunk, "text", None) and first is None:
                        first = time.perf_counter() - start
                samples.append((time.perf_counter() - start, first))
            except Exception as exc:
                errors.append(type(exc).__name__)
    finally:
        client.close()
    summary(f"Gemini direct ({model})", samples, errors)


def probe_app_brain(runs: int) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from core.gemini_backend import GeminiBackend

    app = QApplication.instance() or QApplication([])
    backend = GeminiBackend(ROOT)
    if not backend.has_api_key():
        summary("App brain path", [], ["GEMINI_API_KEY not configured"])
        return
    samples, errors = [], []
    try:
        for _ in range(runs):
            loop, values = QEventLoop(), {"start": time.perf_counter(), "first": None, "failed": False}
            def first_chunk() -> None:
                if values["first"] is None:
                    values["first"] = time.perf_counter() - values["start"]
            def done(_reply: str = "") -> None:
                if not _reply:
                    values["failed"] = True
                values["total"] = time.perf_counter() - values["start"]
                loop.quit()
            def failed(msg: str) -> None:
                errors.append(msg[:90])
                values["failed"] = True
                done("error")
            def timed_out() -> None:
                errors.append("probe timeout")
                values["failed"] = True
                done("timeout")
            backend.first_chunk.connect(first_chunk)
            backend.reply_ready.connect(done)
            backend.error_occurred.connect(failed)
            watchdog = QTimer()
            watchdog.setSingleShot(True)
            watchdog.timeout.connect(timed_out)
            watchdog.start(90000)
            backend.generate_reply([{"role": "user", "text": "Reply with exactly OK."}], "English")
            loop.exec()
            backend.first_chunk.disconnect(first_chunk)
            backend.reply_ready.disconnect(done)
            backend.error_occurred.disconnect(failed)
            watchdog.stop()
            if "total" in values and not values["failed"]:
                samples.append((values["total"], values["first"]))
    finally:
        app.processEvents()
    summary("App brain path", samples, errors)


def probe_local(runs: int) -> None:
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "")
    if not model:
        summary("Local brain", [], ["OLLAMA_MODEL not configured"])
        return
    samples, errors = [], []
    for _ in range(runs):
        start, first = time.perf_counter(), None
        request = urllib.request.Request(
            f"{host}/api/chat",
            data=json.dumps({"model": model, "messages": [{"role": "user", "content": "Reply with exactly OK."}], "stream": True}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                for line in response:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if data.get("message", {}).get("content") and first is None:
                        first = time.perf_counter() - start
                    if data.get("done"):
                        total = time.perf_counter() - start
                        count, duration = data.get("eval_count"), data.get("eval_duration")
                        tps = count / (duration / 1e9) if count and duration else None
                        samples.append((total, first))
                        print(f"  local tokens/second: {tps:.2f}" if tps is not None else "  local tokens/second: not measured")
        except Exception as exc:
            errors.append(type(exc).__name__)
    summary(f"Local brain ({model})", samples, errors)


def probe_stt(runs: int) -> None:
    import numpy as np
    import wave
    from core.voice_stt import get_shared_whisper_model

    audio_dir = ROOT / "tests" / "audio"
    wavs = sorted(audio_dir.glob("*.wav")) if audio_dir.exists() else []
    if not wavs:
        summary("Speech engine", [], ["no WAV files in tests/audio"])
        return
    samples, errors = [], []
    try:
        model = get_shared_whisper_model()
        path = wavs[0]
        with wave.open(str(path), "rb") as wf:
            if wf.getframerate() != 16000 or wf.getnchannels() != 1:
                summary("Speech engine", [], [f"{path.name}: expected 16kHz mono"])
                return
            audio = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        for _ in range(runs):
            start = time.perf_counter()
            try:
                segments, _info = model.transcribe(audio, beam_size=1, vad_filter=True)
                first = None
                for segment in segments:
                    if first is None:
                        first = time.perf_counter() - start
                samples.append((time.perf_counter() - start, first))
            except StopIteration:
                samples.append((time.perf_counter() - start, None))
            except Exception as exc:
                errors.append(type(exc).__name__)
    except Exception as exc:
        errors.append(type(exc).__name__)
    summary("Speech engine (faster-whisper)", samples, errors)


def probe_tts(runs: int) -> None:
    from PySide6.QtCore import QEventLoop, QTimer
    from core.elevenlabs_tts import ElevenLabsTTS

    if os.getenv("EMAN_USE_MOCK_TTS", "0").strip().lower() in {"1", "true", "yes"}:
        summary("TTS", [], ["skipped because EMAN_USE_MOCK_TTS=1"])
        return
    tts = ElevenLabsTTS(ROOT)
    if not tts.has_api_key:
        summary("TTS", [], ["ElevenLabs key not configured"])
        return
    samples, errors = [], []
    for _ in range(runs):
        loop, values = QEventLoop(), {"start": time.perf_counter(), "first": None}
        def first_audio(_level: float) -> None:
            if values["first"] is None:
                values["first"] = time.perf_counter() - values["start"]
        def finished() -> None:
            values["total"] = time.perf_counter() - values["start"]
            loop.quit()
        tts.audio_level_changed.connect(first_audio)
        tts.speaking_finished.connect(finished)
        watchdog = QTimer()
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(lambda: (errors.append("TTS timeout"), tts.cancel(), loop.quit()))
        watchdog.start(45000)
        if not tts.speak("OK.", "English"):
            errors.append("TTS unavailable")
            watchdog.stop()
            tts.audio_level_changed.disconnect(first_audio)
            tts.speaking_finished.disconnect(finished)
            break
        loop.exec()
        watchdog.stop()
        tts.audio_level_changed.disconnect(first_audio)
        tts.speaking_finished.disconnect(finished)
        if "total" in values:
            samples.append((values["total"], values["first"]))
    summary("TTS (ElevenLabs)", samples, errors)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs != 3:
        parser.error("This diagnostic uses exactly three runs per engine.")
    for fn in (probe_gemini_direct, probe_app_brain, probe_local, probe_stt, probe_tts):
        try:
            fn(args.runs)
        except Exception as exc:
            print(f"{fn.__name__}: not measured ({type(exc).__name__})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
