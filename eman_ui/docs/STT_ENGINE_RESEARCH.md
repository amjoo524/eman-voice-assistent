# Speech recognition engine comparison (research only)

No engine was switched or called online for this comparison. Machine-specific recognition quality, RAM use, install footprint, and speed are **not measured**. The user-supplied Whisper Urdu WER figures are treated as hypotheses; their paper/source has not been independently verified in this task.

| Option | Language and hardware fit | Cost / privacy | Status |
|---|---|---|---|
| Current faster-whisper (`base`, CPU int8) | Already integrated; forced `en`, `ur`, `hi`, or Urdu for Roman Urdu now. The existing settings permit a smaller `tiny` model but quality impact is not measured. Project installation size and this laptop's RAM/speed are not measured. | Local inference; audio is processed on the PC. | Language routing tested. Recognition quality and performance not tested. |
| Small local Whisper-family via faster-whisper | The project's model loader uses `device="cpu"`, `compute_type="int8"`; this avoids requiring a dedicated GPU. It is a plausible offline option under the stated hardware ceiling, but real memory/speed and language quality must be measured locally. | Initial model download required; exact on-disk size depends on model/cache and is not measured here. Audio stays local. | Do not infer laptop performance from unrelated benchmarks. Run `python eman_ui/tools/stt_test.py live --model tiny` and `... --model base`; replay mode uses `--model` similarly. |
| ElevenLabs Scribe | Online batch transcription supports a `language_code`; Scribe v3 supports 90+ languages according to its docs. It may be a strong candidate for Urdu/Hindi, but exact Roman Urdu script behavior and this user's accuracy are not tested. | Audio leaves the PC. Pricing page currently lists speech-to-text as credit-metered; the user reports these credits are shared with TTS. A shared usage counter / graceful cap is a Step 4 requirement, not implemented here. | API and language support researched; no request made. |
| Gemini audio transcription | Official Gemini audio documentation describes transcription as an audio-understanding task. This could reuse the existing Gemini setup, but no exact model/latency/quality comparison was run. | Online and consumes the user's limited Gemini request quota; audio leaves the PC. Use only as an explicit optional route, never wake detection. | No request made; optional only. |

## Official references

- faster-whisper project and its CPU int8 benchmark methodology: https://github.com/SYSTRAN/faster-whisper. Published benchmark numbers use different hardware and a 13-minute test clip; they are not estimates for this laptop. Its README describes faster-whisper's CTranslate2 backend and int8 option. It does not give a general installed size for this app's selected Whisper model.
- ElevenLabs transcription overview (Scribe models and supported languages): https://elevenlabs.io/docs/overview/capabilities/speech-to-text
- ElevenLabs create-transcript API (POST `/v1/speech-to-text`, `model_id`, optional `language_code`, multipart file): https://elevenlabs.io/docs/api-reference/speech-to-text/convert
- ElevenLabs current plan and credit pricing: https://elevenlabs.io/pricing. Prices/credits can change; check your account's current quota before enabling live transcription.
- Gemini audio understanding and transcription capability: https://ai.google.dev/gemini-api/docs/audio

## Recommendation boundary

The next useful choice depends on replay/live results from the user's own samples. The current option has explicit language routing but its Urdu WER is unknown. Scribe is a plausible accuracy comparison at a recurring credit/audio-privacy cost. Gemini is a limited optional fallback. Nothing in this research establishes which engine performs best on this laptop or these speakers.
