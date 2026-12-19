# Local commands

Eman tries the local command matcher before the selected brain. Commands are handled offline in Auto, Online, and Offline modes. Messages that do not match a confident local intent continue to the existing brain path; unmatched Offline messages receive a short local-mode hint. Matching uses normalized tokens, action/object groups, `difflib` similarity for spelling variants, a configurable confidence threshold, and an ambiguity margin. No network request is made by the command matcher.

## Supported commands

| Intent | English | Roman Urdu | Urdu | Hindi |
| --- | --- | --- | --- | --- |
| Volume down/up | “turn the volume down/up” | “volume kam/barhao karo” | “آواز کم/بڑھاؤ کرو” | “आवाज़ कम/बढ़ाओ करो” |
| Mute | “mute” | “mute kar do” | “mute کر دو” | “म्यूट करो” |
| Play music | “play a song”, “play <song name>” | “koi gaana chalao” | “گانا چلاؤ” | “गाना चलाओ” |
| Open app/folder | “open Notepad”, “open Music folder” | “notepad kholo”, “music folder kholo” | “نوٹ پیڈ کھولو” | “नोटपैड खोलो” |
| Time/date/status | “what time is it”, “today’s date”, “show CPU usage” | “abhi kitne baje”, “aaj ki tareekh”, “cpu kitna use” | “ابھی کتنے بجے”, “آج کی تاریخ” | “अभी कितने बजे”, “आज की तारीख” |
| Notes tasks | “show today’s tasks” | “aaj ke tasks dikhao” | “آج کے کام دکھاؤ” | “आज के काम दिखाओ” |
| Remember stub | “remember that …” | “yaad rakho ke …” | “یاد رکھو کہ …” | “याद रखो कि …” |
| Delete demo | “delete file <name>”, “delete folder <name>” | English action with a file/folder target | English action with a file/folder target | English action with a file/folder target |

Urdu and Hindi spoken phrase examples are provided for matching, but their naturalness has not been reviewed by native speakers. Time/date replies use the computer clock. System status uses `psutil` if available. `remember` is a Phase 1 stub; facts are not saved until the later notes phase.

## Configuration

Edit `config/local_commands.json` (relative to `eman_ui/`):

- `enabled`: enable or disable local matching.
- `confidence_threshold`: minimum score, default `0.75`. If the best two intents are within `0.1`, neither is selected.
- `apps`: strict alias-to-existing-app-key whitelist. Add an alias to an existing key to recognize another app name; unknown/free-text executables are never launched.
- `folders`: aliases for the existing known folders.
- `music_dir`: folder searched first for music. Set it to an empty string to disable music and receive the setup hint. The existing Music, Downloads, and Desktop search locations remain fallback locations.
- `allow_real_delete` and `allow_power_commands`: both default to `false`. Confirm still opens; confirming with either flag off performs no operation and returns the demo-mode message. Setting a flag to `true` enables the pre-existing callback behavior. Review that behavior before enabling it.
- `legacy_substring_fallback`: default `false`; legacy raw substring matching is not used.

To add an app, first add its alias under an existing, reviewed key in `apps`, and only add an executable mapping in `core/actions.py` if you intentionally approve that application. Never use a command string supplied by the user. To add a phrase, add action/object vocabulary and any necessary guard conditions in `core/intents.py`, then add positive and explanatory negative examples to `tests/test_intents.py`.

## Dry-run

Set `EMAN_ACTIONS_DRY_RUN=1` before running tests or demos that exercise commands. This prevents media-key, app, folder, and music actions. Delete and power confirmation callbacks also return dry-run output when their safety flags are enabled.

## Platform/API references

- Microsoft Learn, [Virtual-Key Codes](https://learn.microsoft.com/windows/win32/inputdev/virtual-key-codes): `VK_VOLUME_MUTE=0xAD`, `VK_VOLUME_DOWN=0xAE`, and `VK_VOLUME_UP=0xAF`.
- Microsoft Learn, [`keybd_event`](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-keybd_event): confirms the virtual-key and key-up flag parameters. Microsoft marks this API as superseded by `SendInput`; this phase retains the existing implementation to preserve the current behavior.
- Python 3.14, [`os.startfile`](https://docs.python.org/3.14/library/os.html#os.startfile): Windows opens a file with its associated application.
- Python 3.14, [`subprocess.Popen`](https://docs.python.org/3.14/library/subprocess.html#subprocess.Popen): app execution uses argument lists with `shell=False`.
