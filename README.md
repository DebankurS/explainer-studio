<p align="center">
  <img src="docs/assets/banner.png" alt="explainer-studio: narrated explainer videos, in your own voice" width="100%">
</p>

<p align="center">
  <a href="https://github.com/DebankurS/explainer-studio/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/DebankurS/explainer-studio/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green.svg"></a>
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-blue.svg">
  <a href="https://docs.astral.sh/uv/"><img alt="uv" src="https://img.shields.io/badge/managed%20by-uv-purple.svg"></a>
  <a href="https://www.manim.community/"><img alt="Manim Community" src="https://img.shields.io/badge/visuals-Manim-orange.svg"></a>
  <a href="https://github.com/SWivid/F5-TTS"><img alt="Voice: F5-TTS" src="https://img.shields.io/badge/voice-F5--TTS%20fine--tuned-teal.svg"></a>
</p>

<p align="center">
  Write a script. Get a narrated video, spoken in <b>your own voice</b>.<br>
  Animate it with Manim, or take the voice-over to any visual style you like.
</p>

<p align="center">
  <img src="docs/assets/dot_product.gif" alt="Animated dot product: aligned, perpendicular, opposite" width="560">
</p>

---

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Make your first video](#make-your-first-video)
- [Your voice](#your-voice)
- [Commands](#commands)
- [Project layout](#project-layout)
- [Licences](#licences)
- [Documentation](#documentation)
- [Contributing](#contributing)

## What it does

- 🎙️ **Narrates in your own voice.** A TTS model fine-tuned on a few minutes of your recordings, plus a commercially licensed alternative for published work.
- 🧩 **Works with any visual style.** Build animations in Manim, or export a voice-over track with a timeline and subtitles for slides, screen recordings, web animation, or a video editor.
- ✅ **Checks every line.** Each generated line is transcribed with Whisper and compared with the script before it's used. Bad takes are caught before you render, not after.
- ⏱️ **Times itself.** In Manim, animations wait for the narration, so editing a sentence re-times the video.
- 📈 **Grows with you.** Record more sessions and retrain; model versions never break existing videos.

<p align="center">
  <img src="docs/assets/preview.png" alt="Stills from the example attention video" width="100%">
  <br><sub>Stills from <code>videos/attention</code>: a 6½-minute explainer of transformer attention, narrated by a fine-tuned voice.</sub>
</p>

## How it works

```
                 ┌──────────────── voice core (any style) ────────────────┐
  script  ─────► │ narration lines → GPU voice model → trim → verify      │ ─────► audio per line
                 └────────────────────────────────────────────────────────┘
                                │                                │
                   Manim style  ▼                Voice-over style ▼
          animations timed to each line         voiceover.wav + timeline.json + subtitles.srt
                                │                                │
                                ▼                                ▼
                           final .mp4               slides · screen recordings · editors · …
```

Two machines are involved. One machine can do both if it has an NVIDIA GPU.

| | Role |
|---|---|
| **Local machine** (macOS here) | scripts, rendering, recording, transcription, verification |
| **GPU host** (Linux + NVIDIA, over SSH) | voice models: generation and fine-tuning |

## Quick start

**Local machine** (macOS shown):

```bash
brew install uv ffmpeg whisper.cpp && brew install --cask mactex
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio
make setup
```

`make setup` installs the Python dependencies and creates `config.env`.

You'll also need:
- the Whisper model `ggml-large-v3-turbo.bin`, saved to `voice_kit/models/`;
- the `deep-filter` binary from [DeepFilterNet releases](https://github.com/Rikorose/DeepFilterNet/releases), saved to `voice_kit/tools/`.

**GPU host:** an NVIDIA driver, [uv](https://docs.astral.sh/uv/), and passwordless SSH from the local machine. Set `GPU_HOST` and `GPU_DIR` in `config.env`, then:

```bash
make deploy-gpu
```

This syncs the scripts, installs every voice engine, and checks the GPU. It's safe to rerun.

**Your voice:** record the starter script and train a model. See [Your voice](#your-voice) and [`voice_kit/README.md`](voice_kit/README.md).

## Make your first video

**Manim style:**

```bash
make new name=gradient_descent
make draft video=gradient_descent
make narrate video=gradient_descent
make render video=gradient_descent
```

- `make new` scaffolds `videos/gradient_descent/gradient_descent.py`.
- `make draft` renders a silent 480p preview so you can check the layout.
- `make narrate` generates your voice for every line and verifies it.
- `make render` produces the final 1080p video.

```python
from manim import *
from explainer import NarratedScene


class GradientDescentExplained(NarratedScene):
    def construct(self):
        title = Text("Gradient descent", font_size=72)
        with self.vo("Let's talk about how neural networks actually learn."):
            self.play(Write(title), run_time=2)
```

**Voice-over style (any visuals):**

```bash
make new name=product_demo style=voiceover
make voiceover video=product_demo
```

Edit `videos/product_demo/script.md` (one paragraph per line), then `make voiceover` writes `out/voiceover.wav`, `out/timeline.json`, and `out/subtitles.srt`.

More on both, and on adding new styles: [`docs/STYLES.md`](docs/STYLES.md).

## Your voice

1. **Record** a session (about 5 minutes) from the starter script in `voice_kit/sessions/`.
2. **Process** it with `make voice-process`: denoise, transcribe, and cut it into verified clips.
3. **Train** on the GPU host with `train.sh v1`: fine-tune F5-TTS, about 30 minutes on a 16 GB GPU.
4. **Choose** a checkpoint: score each one, listen, and set `EXPLAINER_VOICE` in `config.env`.

Every new recording session can feed a new model version. The full guide is [`voice_kit/README.md`](voice_kit/README.md).

| Setting (`config.env`) | Default | Use for |
|---|---|---|
| `EXPLAINER_VOICE` | `mine:ft3000:s02+s05:tuned` (fine-tuned F5-TTS) | personal and non-commercial videos |
| `EXPLAINER_PUBLISH_VOICE` | `chatterbox:s02+s05` (Chatterbox zero-shot clone) | anything published or monetised |

Two more engines, **Orpheus 3B** (LoRA fine-tuning) and **Dia 1.6B** (zero-shot cloning), are installed as experiments and not yet evaluated. See [`voice_kit/engines/`](voice_kit/engines/).

## Commands

| Command | What it does |
|---|---|
| `make setup` | install dependencies, create `config.env` |
| `make deploy-gpu` | set up or update the GPU host |
| `make new name=<n> [style=voiceover]` | scaffold a new video |
| `make draft video=<n>` | quick silent preview (Manim) |
| `make narrate video=<n>` | generate and verify narration (Manim) |
| `make render video=<n>` | final 1080p render (Manim) |
| `make voiceover video=<n> [publish=1]` | voice-over track, timeline, and subtitles |
| `make voice-process` | recording sessions → training clips |
| `make check` | lint, format check, imports, and shell syntax |

## Project layout

```
explainer/          the Python package
  voice.py          voice core: voices, narration cache, scripts, voice-over assembly (any style)
  manim_style.py    NarratedScene for the Manim style
  cli.py            `explainer collect | assemble`
videos/             one folder per video
  attention/        example: transformer attention (Manim)
  hello_voiceover/  example: script → voice-over track
templates/          starters used by `make new`
scripts/            narrate.sh, new_video.sh, deploy_gpu.sh
voice_kit/          recording sessions, clip processing, training and narration scripts
gpu/                uv environments for the GPU host (F5-TTS, Chatterbox, Orpheus, Dia)
docs/               STYLES.md, TECH_NOTES.md, assets
```

## Licences

This project's code is released under the **[MIT License](LICENSE)**: use, modify, and share it freely, including commercially. The models it uses keep their own terms:

| Component | Licence | Commercial use |
|---|---|---|
| F5-TTS **weights** (the fine-tuned voice) | CC-BY-NC-4.0 | ❌ non-commercial only; credit F5-TTS |
| F5-TTS code, Vocos vocoder | MIT | ✅ |
| Chatterbox (code and weights), Perth watermarker | MIT | ✅ (output carries an inaudible watermark) |
| Orpheus 3B (experimental) | Apache-2.0, built on Llama 3.2, so the Llama 3.2 Community Licence also applies | ✅ with conditions ("Built with Llama", acceptable-use policy) |
| Dia 1.6B (experimental) | Apache-2.0 | ✅ |
| SNAC codec, Whisper, whisper.cpp | MIT | ✅ |
| DeepFilterNet | MIT / Apache-2.0 | ✅ |
| Resemblyzer | Apache-2.0 | ✅ |
| Manim | MIT | ✅ |

Use `VOICE_PUBLISH` (Chatterbox) for monetised videos. Voice recordings, clips, and checkpoints are excluded by `.gitignore`; never publish them. They're personal biometric data.

Only clone voices you have consent to use: your own, or someone who has explicitly agreed.

## Documentation

| Document | Covers |
|---|---|
| [`docs/STYLES.md`](docs/STYLES.md) | the Manim and voice-over styles, and how to add new ones |
| [`voice_kit/README.md`](voice_kit/README.md) | recording, processing, training, and choosing your voice |
| [`docs/TECH_NOTES.md`](docs/TECH_NOTES.md) | internals, formats, parameters, versions, decisions, troubleshooting |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | development setup and conventions |
| [`CHANGELOG.md`](CHANGELOG.md) | release history |

## Contributing

Issues and pull requests are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md). Run `make check` before opening a PR.
