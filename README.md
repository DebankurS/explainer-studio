<p align="center">
  <img src="docs/assets/banner.png" alt="explainer-studio: narrated explainer videos, in your own voice" width="100%">
</p>

<p align="center">
  <a href="https://github.com/DebankurS/explainer-studio/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/DebankurS/explainer-studio/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green.svg"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-blue.svg">
  <a href="https://docs.astral.sh/uv/"><img alt="uv" src="https://img.shields.io/badge/managed%20by-uv-purple.svg"></a>
  <img alt="Platforms: macOS, Linux, Windows (WSL2)" src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows%20(WSL2)-lightgrey.svg">
  <img alt="Visuals: Manim, Remotion, voice-over" src="https://img.shields.io/badge/visuals-Manim%20%7C%20Remotion%20%7C%20voice--over-orange.svg">
  <img alt="Voices: Kokoro, F5-TTS, Chatterbox" src="https://img.shields.io/badge/voice-Kokoro%20%7C%20F5--TTS%20%7C%20Chatterbox-teal.svg">
</p>

<p align="center">
  Write a script. Get a narrated video, spoken in <b>your own voice</b>.<br>
  Animate it with Manim or Remotion, or take the voice-over to any visual style you like.
</p>

<p align="center">
  <img src="docs/assets/dot_product.gif" alt="Animated dot product: aligned, perpendicular, opposite" width="560">
</p>

## What it does

- 🎙️ **Speaks your script,** with a ready-made voice on your laptop, or in your own voice, trained on a few minutes of your recordings.
- 🧩 **Works with any visual style.** Animate in Manim or Remotion, or take the voice-over, with its timeline and subtitles, to slides, a screen recording or a video editor.
- ✅ **Checks every line.** Whisper writes down what the voice said, and it is compared with your script word by word. A missing "not" or a different number fails the line, which is then tried again up to twice. Lines with long pauses, an odd pace or a cut-off ending are listed for you. **It can't catch** odd emphasis, noise behind the words, a name said almost right, or a mistake that Whisper hides by writing the word it expected, so listen to the result before you publish it.
- ⏱️ **Times itself.** The pictures wait for the narration, so when you edit a sentence, the video follows.

<p align="center">
  <img src="docs/assets/preview.png" alt="Stills from the example attention video" width="100%">
  <br><sub>Stills from <code>examples/attention</code>: a 6½-minute explainer of transformer attention, narrated by a cloned voice.</sub>
</p>

https://github.com/user-attachments/assets/f9609d94-0af8-45fa-bf9f-603777584e02

<p align="center"><sub>A minute from the same video, with sound: the dot product, then the attention grid. Narrated by a Chatterbox clone of the author's voice.</sub></p>

## Getting started

It all runs on a laptop, without a GPU. You can do the steps below yourself, or [let a coding agent make the video](#use-it-with-an-ai-agent).

### 1. Install the tools

Only Manim needs LaTeX (`mactex`, `texlive`), and only Remotion needs Node.js, 20.19 or later.

| System | What to install |
|---|---|
| macOS | `brew install uv ffmpeg whisper.cpp node && brew install --cask mactex` |
| Linux (Debian, Ubuntu) | [uv](https://docs.astral.sh/uv/getting-started/installation/), and `sudo apt install git ffmpeg texlive-latex-extra texlive-fonts-extra dvisvgm libcairo2-dev libpango1.0-dev pkg-config cmake build-essential`. Take Node.js from [nodejs.org](https://nodejs.org/) or nvm, because distribution packages are often too old. Setup, below, shows the command that builds whisper.cpp; with an NVIDIA GPU and the CUDA toolkit, add `-DGGML_CUDA=ON` to its first `cmake`, which makes checking much faster |
| Windows | the same as Linux, inside WSL2 Ubuntu. Clone the repo in the WSL file system (`~/explainer-studio`), because `/mnt/c` is slow. Install an NVIDIA driver on Windows only, never inside WSL |

### 2. Set it up

```bash
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio
uv run explainer setup
```

Setup installs the Python packages, creates `config.env` with your settings, and downloads Whisper and the starter voice, about 2 GB. It lists the tools that are still missing, with the command that installs each. You can run it again at any time.

It also adds a shortcut, so that you can type just `explainer`, in any folder. The shortcut is a tiny uv tool that starts the copy you're in, or else the one where you ran setup last; it never runs a copy you didn't set up.

- **`explainer` isn't found?** Put `uv run` in front, inside the copy: `uv run explainer draft my_topic`.
- **You moved or deleted the copy?** Run `uv run explainer setup` in the new place.
- **To remove the shortcut,** run `uv tool uninstall explainer-launcher`.

### 3. Try an example

This one is a short voice-over, and needs neither LaTeX nor Node.js. The result is in `output/hello_voiceover/`:

```bash
mkdir -p .work && cp -r examples/hello_voiceover .work/
explainer finish hello_voiceover
```

`examples/attention`, the Manim video shown above, is made the same way.

### 4. Make your first video

```bash
explainer new gradient_descent --style manim
```

This creates `.work/gradient_descent/`. The folder is hidden in file managers, so open it from your editor or a terminal. What you write in it depends on the style:

| Style | You write | Good for |
|---|---|---|
| `manim` | `gradient_descent.py`: Python animations, with the lines to say | math, algorithms, diagrams |
| `remotion` | `script.md`: the lines, and `src/scenes.tsx`: scenes in React | moving text, product demos, charts |
| `voiceover` | `script.md`: the lines | the sound for slides or a screen recording |

In `script.md`, each paragraph is one line. In a Manim scene, each `self.vo()` block is one line, and the animations in it play while it is spoken:

```python
from manim import *
from explainer import NarratedScene


class GradientDescentExplained(NarratedScene):
    def construct(self):
        title = Text("Gradient descent", font_size=72)
        with self.vo("Let's talk about how neural networks actually learn."):
            self.play(Write(title), run_time=2)
```

Preview it as often as you like, then finish it. A voice-over has no pictures, so it skips the preview:

```bash
explainer draft gradient_descent
explainer finish gradient_descent
```

`finish` speaks and checks every line, renders the video to `output/gradient_descent.mp4`, and deletes the working files. Add `--keep` if you may still want changes. To watch it, run `explainer play gradient_descent`. [`docs/STYLES.md`](docs/STYLES.md) explains every step and style.

## Use it with an AI agent

Open the repo in Claude Code, Codex, Cursor, Gemini CLI or another coding agent, and ask. They read [`AGENTS.md`](AGENTS.md), which takes them from the plan to the finished video. The agent asks how you'd like the topic explained and what you already know, describes the whole video back to you, and starts once you say yes.

> *Make a 3-minute Manim explainer on how gradient descent works, for beginners. Show me the script before building the animations.*

> *Turn `notes/kubernetes-intro.md` into a voice-over with subtitles. I'll record the screen myself.*

> *The attention video says "W Q" too fast in chapter 3. Slow that part down and re-render.*

To start from any folder, install the two skills, `make-explainer-video` and `record-voice-session`. They offer to clone this repo when you aren't in a copy:

| Agent | Install |
|---|---|
| Any skill-aware agent (Cursor, Codex, Gemini CLI, Amp, Cline, OpenCode and more) | `npx skills add DebankurS/explainer-studio --skill make-explainer-video` (add `--skill record-voice-session` for voice recording) |
| Claude Code | `/plugin install explainer-studio --marketplace DebankurS/explainer-studio`. Before version 2.1.275: `/plugin marketplace add DebankurS/explainer-studio`, then `/plugin install explainer-studio@explainer-studio` |
| GitHub Copilot CLI | `copilot plugin marketplace add DebankurS/explainer-studio`, then `copilot plugin install explainer-studio@explainer-studio` |
| Codex | `codex plugin marketplace add DebankurS/explainer-studio`, then `codex plugin add explainer-studio@explainer-studio` |
| Antigravity CLI | `agy plugin install https://github.com/DebankurS/explainer-studio` |
| Gemini CLI | `gemini extensions install https://github.com/DebankurS/explainer-studio` |

## Your voice

| Voice string | Engine | Runs on | Use for |
|---|---|---|---|
| `kokoro:af_heart` (the default) | Kokoro, with 54 ready-made voices (`af_heart`, `am_michael`, `bm_george`, …) | your laptop, CPU, or the GPU worker with `--remote` or `EXPLAINER_REMOTE=yes` | any video |
| `chatterbox:s02+s05` | Chatterbox, a clone of your voice from a few seconds of it | GPU worker | any video, also published or monetised |
| `mine:ftv2-2400:s02+s05:tuned` | F5-TTS, trained on your recordings | GPU worker | **personal and non-commercial videos only** |

Set `EXPLAINER_VOICE`, your normal voice, and `EXPLAINER_PUBLISH_VOICE`, the one for `--publish`, in `config.env`. To use another voice once, put it in front: `EXPLAINER_VOICE=kokoro:bm_george explainer finish my_topic`.

For your own voice you need recordings, and a Linux machine with an NVIDIA GPU: this one, one you reach over SSH, or a rented one. [`voice_kit/README.md`](voice_kit/README.md) goes through all of it. Two more engines, Orpheus 3B and Dia 1.6B, are in [`voice_kit/engines/`](voice_kit/engines/) as experiments.

**Only clone a voice with consent:** your own, or that of someone who has explicitly agreed. Recordings, clips and trained voices are personal biometric data. Git ignores them; never publish them.

## Commands

Every command has `--help`, which explains its options, and `--json` prints its result for a program to read. Below, `[ ]` marks what you can leave out, `|` a choice, and `…` that more can follow. When a command needs something that you left out, such as the video's name, it asks you for it.

**Making videos**

<!-- commands: videos (written by scripts/dev.py docs) -->

| Command | What it does |
|---|---|
| `explainer new [<name>] [--style manim\|remotion\|voiceover] [--vertical]` | start a video |
| `explainer draft [<name>] [--lines 12-15] [--vertical\|--landscape] [--live] [--remote]` | make a quick preview |
| `explainer finish [<name> …] [--publish] [--vertical\|--landscape] [--4k] [--remote] [--keep]` | narrate and render one or more videos |
| `explainer narrate [<name>] [--publish] [--fresh] [--remote] [--names-only]` | speak and check new and changed lines |
| `explainer redo [<name>] ["<phrase>"] [--remote]` | give the lines with a phrase a new take |
| `explainer render [<name>] [--vertical\|--landscape] [--4k] [--remote] [--keep]` | make the final result |
| `explainer sheet [<name>]` | make pictures of the newest render or draft, to check the layout |
| `explainer play [<name>]` | watch finished videos in the browser, until you press Ctrl+C |
| `explainer move [<name> …] [--to <folder>]` | put finished videos in a folder |
| `explainer setup [--check] [--gpu]` | get this computer ready to make videos |

<!-- end of commands: videos -->

- **`explainer play`** opens [your video library](docs/STYLES.md#watching-finished-videos), or only the video or playlist you name.
- **`explainer move`** puts videos in [a folder inside `output/`](docs/STYLES.md#folders-in-output), which is a playlist in the player. `--to <folder>/<part>` makes a part of it, and `--to output` takes videos out again.
- **`--remote`** does the work on the GPU worker, and `explainer setup --gpu` sets that up. To use it without typing `--remote` each time, [set `EXPLAINER_REMOTE=yes`](docs/STYLES.md#working-on-the-gpu-worker) in `config.env`.

**Making your own voice**

<!-- commands: voice (written by scripts/dev.py docs) -->

| Command | What it does |
|---|---|
| `explainer voice new [<name>] [--packs core …] [--talk 5] [--prompts story …]` | start a recording session |
| `explainer voice record [<session>] [<take>] [--check] [--choose-mic]` | record and check a take |
| `explainer voice process [--fresh]` | turn recordings into checked clips |
| `explainer voice train [<version>] [--epochs 300]` | train your voice on the GPU worker, in the background |
| `explainer voice status [<version>]` | show how training is going, and the saved checkpoints |
| `explainer voice eval [<version>] [--checkpoints 1800 …] [--refs 02_s02+02_s05] [--voices kokoro:af_heart …]` | score checkpoints, or compare voices of any engine |

<!-- end of commands: voice -->

Without a take, `explainer voice record` records the next one. Without `--checkpoints`, `explainer voice eval` lists the checkpoints. [`voice_kit/README.md`](voice_kit/README.md) explains every step.

Some options don't go together, such as `--live` and `--remote`, or `--voices` and a version; the command then says so and does nothing.

**`make` still works, until the end of February 2027.** Each `make` command prints the `explainer` command to use instead. The [notes of v0.30.0](https://github.com/DebankurS/explainer-studio/releases/tag/v0.30.0) list them all.

**Videos from version 0.7 or older,** in `videos/` and `build/`, need `bash scripts/migrate.sh` once, before the end of February 2027. It moves them into `.work/` and `output/` and skips anything that already exists there. Their narration is then made again once. For Remotion videos it installs the packages again, and moves each video's own `node_modules/` to the Trash (macOS) or deletes it (elsewhere).

## Project layout

| Folder | What it holds |
|---|---|
| `explainer/` | the `explainer` command and everything that makes a video. [From script to video](docs/TECH_NOTES.md#from-script-to-video) shows which file does what |
| `voice_kit/`, `gpu/` | recording and training a voice, the voice engines, and their environments for the GPU worker |
| `templates/`, `examples/` | what `explainer new` starts from, and two complete videos |
| `scripts/`, `launcher/` | GPU jobs and tasks for people who work on this repo, and the `explainer` shortcut |
| `docs/`, `skills/` | the guides, and the skills for coding agents |
| `.work/`, `output/` | [your videos](docs/STYLES.md#where-files-go): working files, and finished results. Git ignores both |

## Licences

This project's code is released under the **[MIT License](LICENSE)**: use, modify, and share it freely, including commercially. What it uses keeps its own terms:

| Component | Licence | Commercial use |
|---|---|---|
| F5-TTS **weights** (the fine-tuned voice) | CC-BY-NC-4.0 | ❌ non-commercial only; credit F5-TTS |
| F5-TTS code, Vocos vocoder | MIT | ✅ |
| Chatterbox (code and weights), Perth watermarker | MIT | ✅ (output carries an inaudible watermark) |
| Orpheus 3B (experimental) | Apache-2.0, built on Llama 3.2, so the Llama 3.2 Community Licence also applies | ✅ with conditions ("Built with Llama", acceptable-use policy) |
| Dia 1.6B (experimental) | Apache-2.0 | ✅ |
| Kokoro-82M (starter voice), kokoro-onnx | Apache-2.0 / MIT | ✅ |
| SNAC codec, Whisper, whisper.cpp | MIT | ✅ |
| DeepFilterNet | MIT / Apache-2.0 | ✅ |
| Resemblyzer | Apache-2.0 | ✅ |
| Manim | MIT | ✅ |
| phonemizer 3.6.0, and eSpeak NG 1.52.0 (installed by `espeakng-loader`, itself MIT) | GPL-3.0-or-later | ✅ |
| Bundled fonts: Inter, JetBrains Mono NL / TeX Gyre Heros, Pagella | SIL Open Font License / GUST Font License | ✅ |
| Remotion (optional style) | Remotion Licence | ✅ free for individuals and companies of up to 3 people; bigger companies need a paid licence |

phonemizer and eSpeak NG turn words into sounds: Kokoro uses them to speak, and the narration and training clip checks use them to compare what was said with the script. They are installed as dependencies and are not included in this repository, whose own code stays MIT. If you distribute a bundle that contains them, such as a Docker image or an installer, that bundle must meet the GPL terms. For monetised videos, use Kokoro or Chatterbox as `EXPLAINER_PUBLISH_VOICE`.

## Documentation

| Document | Covers |
|---|---|
| [`docs/STYLES.md`](docs/STYLES.md) | making a video in each style, and adding a style |
| [`voice_kit/README.md`](voice_kit/README.md) | making your own voice |
| [`docs/agents/`](docs/agents/) | the per-style playbooks that `AGENTS.md` points coding agents to |
| [`docs/TECH_NOTES.md`](docs/TECH_NOTES.md) | how a script becomes a video, file formats, limits and their reasons, troubleshooting |
| [`docs/PR_REVIEW.md`](docs/PR_REVIEW.md) | how the automatic pull request review works, how to test it, and how to renew its token |
| [`docs/UPKEEP.md`](docs/UPKEEP.md) | for the maintainer: how the upkeep bots work, their commands and limits, and how to stop them |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | working on this repo |
| [`SECURITY.md`](SECURITY.md) | reporting a security problem privately |
| [Releases](https://github.com/DebankurS/explainer-studio/releases) | what changed in each version |

Issues and pull requests are welcome.
