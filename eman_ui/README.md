# Eman — Offline-Capable AI Voice Assistant UI

Desktop UI prototype for **Eman** built with Python 3.11+ and PySide6.
All voice, AI, and system control logic is stubbed by a mock backend.

## Setup

```bash
cd eman_ui
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
python main.py
```

## Assets

Place `silhouette.png` (white figure on transparent background) in `eman_ui/assets/silhouette.png`.
If missing, `HoloFigureWidget` falls back to a procedural head-and-shoulders silhouette.

## Shortcuts (Phase 1 Test Window)

- `F5`: Cycle state (`Ready` -> `Listening` -> `Thinking` -> `Speaking`)
- `F6`: Trigger demo confirmation overlay
- `Ctrl+D`: Toggle FPS & particle count debug overlay

## Setting up the Gemini key

1. Copy `.env.example` to `.env` inside `eman_ui/`.
2. Set `GEMINI_API_KEY` to your Gemini API key and `GEMINI_MODEL` (default `gemini-3.8-flash`).
3. Never commit `.env` (it is listed in `.gitignore`).
4. To check which models are available to your key, run:
   ```bash
   python eman_ui/tools/list_models.py
   ```

## Local brain setup (measurement phase)

Install Ollama for Windows from [ollama.com/download/windows](https://ollama.com/download/windows), then open the Ollama app. Install `psutil` for RAM measurements: `python -m pip install psutil`. Set `OLLAMA_MODEL=qwen3:4b` in `eman_ui/.env` or pass `--model`.

Compare the small candidates (no 7B/8B models):

```powershell
ollama pull qwen3:4b
ollama pull llama3.2:3b
ollama pull gemma4:e4b
python eman_ui/tools/local_llm_test.py --model qwen3:4b
python eman_ui/tools/local_llm_test.py --model llama3.2:3b
python eman_ui/tools/local_llm_test.py --model gemma4:e4b
```

`gemma4:e4b` is optional and carries a warning: its published download is approximately 6.6–9.5 GB, so it is unlikely to fit the available memory described for this laptop. The 4B Qwen and 3B Llama library entries are approximately 2.5 GB and 2.0 GB, respectively. With 7.4 GB total RAM and roughly 3 GB free during normal use, a small local model may run, but actual speed and usability must be measured with this script. Plan for roughly 8 GB RAM or more for a practical local model workload. Answers in Urdu and Roman Urdu may be weaker than Gemini's. The script records full answers and errors in `eman_ui/results/`, measures peak Ollama process RAM when `psutil` permits, and reports API tokens/second only when Ollama supplies the required metrics; otherwise it prints `not measured`. It does not pull models automatically. Use `--idle-minutes N` to set Ollama's idle keep-alive/unload duration for the test.

Fill out [tools/local_llm_compare.md](tools/local_llm_compare.md) by hand; Urdu quality is for you to judge.
