"""Measure candidate Ollama models locally; never pulls models automatically."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

BASE = Path(__file__).resolve().parents[1]
SYSTEM = "You are Eman, a friendly voice assistant. Reply in the same language the user writes in. Keep answers to 1 to 3 short sentences."
PROMPTS = [
    ("English", "What is the capital of France?"),
    ("English", "Explain in two sentences what a wake word is."),
    ("Hindi", "भारत की राजधानी क्या है?"),
    ("Urdu", "پاکستان کا دارالحکومت کون سا شہر ہے؟"),
    ("Urdu", "مجھے ایک چھوٹا سا لطیفہ سناؤ۔"),
    ("Roman Urdu", "Eman, volume thora kam karo."),
    ("Roman Urdu", "Project ka kaam kahan tak pohncha?"),
    ("Roman Urdu", "2 aur 2 kitne hotay hain?"),
    ("Roman Urdu", "Mujhe apna naam bata aur ye bhi bata ke tum kya kar sakti ho."),
    ("Mixed", "Hey Eman, aaj ka mausam kaisa hoga?"),
]


def post_json(url: str, payload: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as response:
        return json.loads(response.read())


def main() -> int:
    if load_dotenv:
        load_dotenv(BASE / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=os.getenv("OLLAMA_MODEL", "qwen3:4b"))
    parser.add_argument("--idle-minutes", type=int, default=5, help="Unload model after this idle duration")
    args = parser.parse_args()
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")

    if psutil:
        vm = psutil.virtual_memory()
        free_gb = vm.available / 1024**3
        print(f"Available RAM before load: {free_gb:.2f} GB")
        estimated_gb = {"qwen3:4b": 2.5, "llama3.2:3b": 2.0, "gemma4:e4b": 9.5}.get(args.model)
        if estimated_gb and free_gb < estimated_gb + 1.5:
            print(f"WARNING: available RAM is below estimated model size + 1.5 GB ({estimated_gb + 1.5:.1f} GB).")
        if args.model == "gemma4:e4b":
            print("WARNING: gemma4:e4b is listed at approximately 6.6–9.5 GB; it is unlikely to fit this laptop.")
    else:
        print("Available RAM before load: not measured (install psutil to measure).")

    try:
        listing = post_json(f"{host}/api/tags", {}) if False else None
        req = urllib.request.Request(f"{host}/api/tags")
        with urllib.request.urlopen(req, timeout=5) as response:
            listing = json.loads(response.read())
    except Exception as exc:
        print(f"Ollama is not responding at {host}: {exc}")
        print("Start Ollama from the Windows Start menu, then rerun this script.")
        return 2

    installed = {m.get("name", "") for m in listing.get("models", [])}
    if args.model not in installed:
        print(f"Model not installed: {args.model}")
        print(f"Run: ollama pull {args.model}")
        return 2

    process = None
    if psutil:
        for proc in psutil.process_iter(["name"]):
            if (proc.info.get("name") or "").lower() == "ollama.exe":
                process = proc
                break
    peak_mb = 0.0
    results = []
    out_dir = BASE / "results"
    out_dir.mkdir(exist_ok=True)
    report = out_dir / f"local_llm_{args.model.replace(':', '_')}_{time.strftime('%Y%m%d_%H%M%S')}.txt"
    with report.open("w", encoding="utf-8") as out:
        out.write(f"Model: {args.model}\nHost: {host}\nIdle unload: {args.idle_minutes} minutes\n\n")
        for i, (language, prompt) in enumerate(PROMPTS, 1):
            print(f"[{i}/{len(PROMPTS)}] {language}: {prompt}")
            started = time.perf_counter()
            first_token = None
            answer = ""
            api_tokens_per_second = "not measured"
            error = ""
            try:
                payload = {"model": args.model, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}], "stream": True,
                           "options": {"num_ctx": 2048, "num_predict": 96}, "keep_alive": f"{max(0,args.idle_minutes)}m"}
                request = urllib.request.Request(f"{host}/api/chat", json.dumps(payload).encode(), {"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=180) as response:
                    for line in response:
                        if not line.strip():
                            continue
                        chunk = json.loads(line)
                        token = chunk.get("message", {}).get("content", "")
                        if token and first_token is None:
                            first_token = time.perf_counter() - started
                        answer += token
                        if process:
                            try:
                                peak_mb = max(peak_mb, process.memory_info().rss / 1024**2)
                            except (psutil.Error, OSError):
                                pass
                        if chunk.get("done"):
                            count = chunk.get("eval_count")
                            duration = chunk.get("eval_duration")
                            if count and duration:
                                api_tokens_per_second = f"{count / (duration / 1e9):.2f}"
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            total = time.perf_counter() - started
            row = {"prompt": prompt, "answer": answer, "first_token": f"{first_token:.2f}s" if first_token is not None else "not measured", "total": f"{total:.2f}s", "tps": api_tokens_per_second, "error": error}
            results.append(row)
            out.write(f"PROMPT {i} ({language}): {prompt}\nANSWER: {answer or '[no answer]'}\nFirst token: {row['first_token']}\nTotal: {row['total']}\nTokens/sec: {row['tps']}\nError: {error or 'none'}\n\n")
            print(f"  first token {row['first_token']} | total {row['total']} | tokens/sec {row['tps']}")

        out.write(f"Peak Ollama process RAM: {peak_mb:.0f} MB\n" if peak_mb else "Peak Ollama process RAM: not measured\n")
        out.write("Laptop realistic for local brain: based only on measurements, see summary in console.\n")
    print("\nSummary: # | first token | total | tokens/s | result")
    for i, r in enumerate(results, 1):
        print(f"{i:2} | {r['first_token']:>12} | {r['total']:>8} | {r['tps']:>9} | {'ERROR' if r['error'] else 'ok'}")
    avg = statistics.mean(float(r["total"].removesuffix("s")) for r in results if not r["error"]) if any(not r["error"] for r in results) else None
    peak_text = f"{peak_mb:.0f} MB" if peak_mb else "not measured"
    print(f"Peak Ollama process RAM: {peak_text}")
    print("Laptop realistic for local brain: " + (f"measured successfully; average response {avg:.2f}s and peak Ollama RAM {peak_text}." if avg is not None else "not assessed from measurements (no successful prompts)."))
    print(f"Full results: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
