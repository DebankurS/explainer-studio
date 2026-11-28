# Changelog

## 0.1.0 (2026-11-29)

First release.

### Videos
- **Attention: queries, keys, values**: a 6½-minute Manim explainer of transformer attention, narrated by a fine-tuned voice (`videos/attention`).
- **Hello, voice-over**: a minimal example of the voice-over style (`videos/hello_voiceover`).

### Platform
- `explainer` package with a style-independent voice core (`explainer.voice`) and a Manim adapter (`NarratedScene`).
- **Voice-over style:** Markdown script → `voiceover.wav` + `timeline.json` + `subtitles.srt`.
- `scripts/narrate.sh`: one-command narration with reference-leak trimming and Whisper verification.
- `scripts/new_video.sh` and templates for both styles; `scripts/deploy_gpu.sh` for GPU-host setup.
- A `Makefile` with commands for the whole workflow.

### Voice
- Recording sessions with automatic denoising, transcription, take selection, and clip cutting (`voice_kit/process.py`).
- Versioned F5-TTS fine-tuning (`train.sh`), checkpoint export (fixing the EMA-weights issue), and scoring (similarity and pitch spread).
- Engines: F5-TTS (fine-tuned, default), Chatterbox (publishing voice), and Orpheus 3B and Dia 1.6B (experimental).
