# Eman — Voice-First AI Desktop Assistant (UI Foundation)

Desktop UI foundation for **Eman**, a voice-first AI assistant for Windows,
built with **Python + PySide6 (Qt)**.

## Project structure

```
eman voice assistent/
├── main.py                     # Application entry point
├── requirements.txt            # PySide6
├── README.md
├── core/
│   ├── __init__.py
│   ├── settings.py             # QSettings-backed persistence
│   ├── hotkey.py               # Global hotkey (Win32 RegisterHotKey, no extra deps)
│   └── assistant.py            # Assistant state machine (audio/LLM stubbed)
├── ui/
│   ├── __init__.py
│   ├── styles.qss              # Dark navy/slate theme + cyan accents
│   ├── main_window.py          # Main Window: sidebar (Chat/History/Settings),
│   │                           # conversation panel, text input + mic button
│   ├── floating_card.py        # Floating Card: 360x200 frameless translucent card
│   ├── mini_orb.py             # Mini Orb: always-on-top circular state widget
│   └── widgets/
│       ├── __init__.py
│       ├── accent_button.py    # Primary/ghost styled buttons
│       ├── language_selector.py# Assistant language dropdown
│       ├── status_chip.py      # Connectivity status chip
│       └── transcript_area.py  # Read-only live transcript
└── assets/
    ├── __init__.py
    ├── mic.svg
    ├── send.svg
    └── settings.svg
```

## Three UI layers

1. **Mini Orb** — circular always-on-top widget parked in a screen corner
   (bottom-right by default). Glows cyan/teal while listening/processing/speaking,
   slate when idle. Draggable; position persisted. Click (or **Ctrl+Shift+E**)
   expands the Floating Card.

2. **Floating Card** — default 360×200 frameless, draggable, translucent dark-mode
   card, always-on-top by default. Contains: live transcript area, short response
   display, connectivity status chip, language selector, and
   **"Bari window mein kholo"** (open in bigger window) / **"Band karo"** (close)
   buttons. Size, position and always-on-top preference are persisted.

3. **Main Window** — expandable full desktop view with a sidebar (Chat / History
   with search / Settings), a main conversation panel with text input + mic button,
   and a Settings view (language, connectivity mode, global hotkey, always-on-top,
   orb opacity).

## Design

- Background `#0B132B`, surface `#1C2541`, accent glow `#00F5D4` (cyan/teal).
- Persisted via `QSettings` ("Eman"/"EmanAssistant"): window size & position,
  selected language, connectivity mode, hotkey, always-on-top, orb position/opacity.

## Global hotkey

- Default: **Ctrl+Shift+E** (does not conflict with standard Windows shortcuts;
  Win+E opens Explorer, Ctrl+Shift+E is unassigned by default).
- Implemented with Win32 `RegisterHotKey` through `ctypes` — no `pynput`/`keyboard`
  dependency required. Customisable from Settings view; invalid combos fall back
  to the previous registration.

## Run

```powershell
# Create venv (recommended)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install PySide6

python main.py
```

> **Note for this environment:** the sandbox has no outbound network access, so
> `pip install PySide6` cannot run here. Install PySide6 from an offline wheel or
> on a machine with network access, then run `python main.py`. All Python files
> have been syntax-checked locally (`python -m py_compile`).

## Next layers (not implemented yet)

- Real audio capture / playback (microphone input, TTS output)
- LLM integration behind `core.assistant.AssistantCore`
- History persistence and search backend
- Wake-word detection

## State machine, animated Orb, chimes & tray (this phase)

### Central finite state machine (`core/state_machine.py`)
Single source of truth for assistant state with five states:
- `IDLE` — "Sukoon se tayyar"
- `LISTENING` — "Aap ki baat sun raha hoon..."
- `THINKING` — "Soch raha hoon..."
- `SPEAKING` — "Jawab de raha hoon..."
- `ERROR` — "Masla hua - dobara koshish karein"

Valid transitions are enforced (e.g. IDLE→LISTENING→THINKING→SPEAKING→IDLE,
ERROR→IDLE). It emits `stateChanged`, `audioLevelChanged`, `statusTextChanged`,
`listeningStarted`/`listeningStopped`, `speakingStarted`/`speakingFinished`,
and `errorOccurred`. `core/assistant.py` now delegates to this state machine.

### Animated Orb widget (`ui/widgets/orb_widget.py`)
Reusable `QPainter` + `QPropertyAnimation` orb bound to the state machine:
- IDLE: soft slow breathing pulse, light blue-grey
- LISTENING: expanding/contracting ring, bright cyan/teal (`#00F5D4`)
- THINKING: rotating ring + amber particle, purple/amber
- SPEAKING: waveform-reactive vertical bars, green (`#10B981`)
- ERROR: short red alert pulse (`#EF4444`)
Each state also draws its status text below the graphic.

Used in both the **Mini Orb** (compact, circle only, status in tooltip) and the
**Floating Card** (compact orb in header + status label).

### Chimes (`core/sound.py`)
Subtle rising double chime when listening begins and a falling double chime
when it ends, played on a background `QThread` via Windows `winsound` so the
UI never blocks.

### System tray + mic privacy indicator (`main.py`)
A `QSystemTrayIcon` with a drawn mic icon appears when available. When the mic
is listening, the tray icon gains a red privacy dot and the tooltip reads
"Eman — Microphone active"; it reverts when listening stops. Tray menu offers
"Show Floating Card", "Show Main Window", and "Exit".

### Connectivity Mode & Language Selector (this phase)

#### Connectivity Mode Chip — Floating Card header & Settings
Shown in the Floating Card header (top bar, next to the orb/mic) and in
Settings. Displays status with icon, colour and clear Urdu/Roman Urdu text:
- 🟢 `Internet se jura` — Online (cyan/teal)
- 🔴 `Sirf is computer par` — Offline (red)
- 🟡 `Auto (network ke mutabiq)` — follows real network state

Clicking the chip opens a quick switcher:
- `Auto` — follow the live connection
- `Hamesha Online` — force online mode
- `Hamesha Sirf Computer Par (Offline)` — force offline / local-only

#### Network listener + offline banner
A background `NetworkMonitor` (QThread) pings `8.8.8.8:53` every 5 seconds.
When the internet drops, a subtle non-intrusive banner appears in the Floating
Card explaining which offline PC commands still work locally:
> "Internet nahi hai. Yeh commands ab bhi local kaam karenge: mic on/off,
> language switch, volume up/down, shut down PC."

#### Language Selector — Floating Card header & Settings
A globe icon in the Floating Card header opens the language dropdown. The
full list is also in Settings. Languages display in their native scripts:
- English (`en`)
- हिन्दी (Hindi) (`hi`)
- اردو (Urdu) (`ur`)
- Roman Urdu (`ru`)
- بلتی (Balti) (`balti`)
- شینا (Shina) (`shina`)
- بروشسکی (Burushaski) (`burushaski`)

Switching via UI click **or** voice command, e.g.:
- "Eman, Urdu mein baat karo" → switches to Urdu
- "Eman, Hindi mein baat karo" → switches to Hindi
- "Eman, English bolo" → switches to English

The chosen language is saved to `QSettings` and persists across restarts.

### Command Router, Safety Confirmation & Permissions (this phase)

#### Command Router (`core/command_router.py`)
Routes every transcript through modular offline handlers, split into:

**Safe commands** (execute immediately, no confirmation):
- **Open apps/folders**: browser, Word, Excel, PowerPoint, Notepad, Calculator, Documents, Downloads, Desktop, Projects
- **Media & system**: play/pause music, volume up/down, system lock, study timer (25 min default)
- **Project context**: "Project ka status batao" — searches local `.md`/`.txt`/`.py`/`.json` files for status keywords

**Sensitive commands** (require safety confirmation):
- File/folder delete
- System shutdown/restart
- Send message/email
- Change system settings

#### Safety Confirmation Popup (`ui/widgets/safety_confirmation.py`)
High-visibility red modal shown before any sensitive/destructive action:
- Displays exact action details (e.g. `Folder "Project" delete karna`)
- Two buttons: **"Haan, karo"** (Red, confirm) and **"Nahi, rukein"** (Neutral, cancel)
- Voice confirmation support via optional callback
- Emits `confirmed`/`cancelled` signals

#### Permissions Screen (`ui/widgets/permissions_screen.py`)
Transparent permissions panel in Settings with toggles and explanations:

| Permission | Why it's needed | Default |
|---|---|---|
| Microphone | Zaroori hai taaki Eman aapki awaz sun sake aur voice commands follow kar sake. | On |
| System Control | Eman ko system lock, volume, aur media controls chalane ke liye zaroori hai. | Off |
| Files | Local project files/notes padhne aur 'Project ka status batao' jaise jawab dene ke liye zaroori hai. | Off |
| Apps Access | Browser, Word, Excel, jaise apps kholne ke liye zaroori hai. | Off |

Permission states persist via QSettings. The CommandRouter checks permissions before executing any command — if a required permission is off, the command is blocked with a clear Urdu message telling the user to enable it in Settings.

### Run
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install PySide6
python main.py
```
