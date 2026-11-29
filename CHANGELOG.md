# Changelog

## Unreleased

### Getting started without a GPU
- **Kokoro starter voice** (`kokoro:af_heart`, Apache-2.0) runs locally on the CPU and is the default for new setups, so a narrated video works on day one, with no GPU and no training.
- `make models` downloads Whisper and Kokoro (`training=1` adds the DeepFilterNet denoiser).
- `scripts/narrate.sh` generates Kokoro lines locally and only uses the GPU host for GPU engines. Voice settings passed on the command line now override `config.env`.

### AI agents
- `AGENTS.md`: a step-by-step playbook with quality gates for any coding agent. `CLAUDE.md` imports it.
- An installable skill, `skills/make-explainer-video` (`npx skills add DebankurS/explainer-studio --skill make-explainer-video`).
- A Claude Code plugin and marketplace (`.claude-plugin/`) that carries the same skill (`/plugin install explainer-studio --marketplace DebankurS/explainer-studio`).
- Example prompts in the README.

### Generic, free-talk-first voice sessions
- Reusable script packs in `voice_kit/scripts/` (core, conversational, emphasis, numbers) and 15 open free-talk prompts, all originally written and topic-neutral.
- `make session name=<n>` assembles a session that's mostly free talk (about 8 minutes) plus short packs (about 3 minutes). `02_general` replaces the unrecorded, ML-specific `02_expand`.
- `make record session=<n> take=<id>`: a built-in ffmpeg recorder with an instant level check. It confirms your system's default mic (or lets you pick another), remembers the choice, and switches with `mic=change`. Audacity is now optional.

### Retakes
- `make redo video=<n> match="<phrase>"` gives the matching lines a new take: a new seed and a new cache key, stored in `voice/retakes.json`. Only those lines are regenerated and verified. It works for both styles.
- `make narrate|voiceover video=<n> fresh=1` regenerates every line.
- Every line a video uses is recorded in `voice/lines.json`, so retakes can find it. Chatterbox now honours per-line seeds.

### CI
- Updated to Node 24 action versions (`actions/checkout@v7`, `astral-sh/setup-uv@v10.4.0`), which clears GitHub's Node.js 20 deprecation warning.

### Remote fine-tuning
- `make train`, `make train-status`, and `make train-eval` drive fine-tuning on any SSH-reachable GPU host, including rented cloud GPUs.
- GPU-host scripts no longer assume `~/voice_kit`.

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
