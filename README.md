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

---

## Quick start

Get a copy and set it up, once:

```bash
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio
uv run explainer setup
```

Start a video. This one is made with Manim; without `--style`, the command asks:

```bash
explainer new gradient_descent --style manim
```

Now write the video, in the file that `new` names. It holds the lines to say and what they look like. The style decides what you write:

| Style | You write | Good for |
|---|---|---|
| `manim` | Python animations | math, algorithms, diagrams |
| `remotion` | a script, and scenes in React | moving text, product demos, charts |
| `voiceover` | only a script | the sound for slides or a screen recording |

Then preview it as often as you like, and finish it:

```bash
explainer draft gradient_descent
explainer finish gradient_descent
```

`finish` speaks every line, checks it, and renders the video to `output/gradient_descent.mp4`. Then it deletes the working files; add `--keep` if you may still want changes. A voice-over has no pictures, so it skips `draft`, and its result is a folder, `output/<name>/`.

It all runs on a laptop, without a GPU, and with a ready-made voice; [your own voice](#your-voice) can come later. You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and a few free tools; `setup` lists the ones you don't have, with the command that installs each. [Set up your computer](#set-up-your-computer) has the details; on Linux, install the packages listed there first.

You can also [let a coding agent do all of it](#use-it-with-an-ai-agent), from the script to the finished video.

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Set up your computer](#set-up-your-computer)
- [Use it with an AI agent](#use-it-with-an-ai-agent)
- [Make your first video](#make-your-first-video)
- [Your voice](#your-voice)
- [Commands](#commands)
- [Project layout](#project-layout)
- [Licences](#licences)
- [Documentation](#documentation)
- [Contributing](#contributing)

## What it does

- 🎙️ **Narrates in your own voice.** A TTS model fine-tuned on a few minutes of your recordings, plus a commercially licensed alternative for published work.
- 🧩 **Works with any visual style.** Build animations in Manim, React scenes in Remotion, or export a voice-over track with a timeline and subtitles for slides, screen recordings, web animation, or a video editor.
- ✅ **Checks every line.** Each generated line is transcribed with Whisper and compared with the script before it's used. The two are compared word by word: a missing "not", a different number, or any word that sounds different or is missing fails the line. Different spellings of the same sound ("cache" and "cash") pass, and so does a missing "the", "a", "an", "of" or "and". A line that fails gets up to two more tries by itself: new takes with a GPU voice (F5 or Chatterbox), slightly different speeds with Kokoro. If it still fails, you see which words differ and what to do. A line with the right words is also checked for long pauses, a pace far from normal, a last word that is cut off, and sound after the last word. A GPU voice makes a new take of such a line; if that doesn't help, or with Kokoro, the audio is kept and the line is listed for you to listen to. **What it can't catch:** a mistake Whisper hides by writing the word it expected, a name that is said wrong but sounds close to right, odd emphasis, and noise behind the words. Listen to the result before you publish it. Only lines that passed are kept, and the final render stops and names any line without checked audio.
- ⏱️ **Times itself.** In Manim, animations wait for the narration, so editing a sentence re-times the video.
- 📈 **Grows with you.** Record more sessions and retrain; model versions never break existing videos. If a voice you use changes, `explainer narrate` makes the affected lines again and says why.

<p align="center">
  <img src="docs/assets/preview.png" alt="Stills from the example attention video" width="100%">
  <br><sub>Stills from <code>examples/attention</code>: a 6½-minute explainer of transformer attention, narrated by a cloned voice.</sub>
</p>

https://github.com/user-attachments/assets/f9609d94-0af8-45fa-bf9f-603777584e02

<p align="center"><sub>A minute from the same video, with sound: the dot product, then the attention grid. Narrated by a Chatterbox clone of the author's voice.</sub></p>

## How it works

```
                 ┌──────────────────── voice core (every style) ─────────────────────┐
  script  ─────► │ narration lines → voice → trim → verify (Whisper) → word timings  │ ─────► audio per line
                 │   voice: Kokoro on the local CPU (default), or your own voice on  │
                 │          a GPU host (F5-TTS fine-tune, Chatterbox clone)          │
                 └───────────────────────────────────────────────────────────────────┘
                          │                        │                         │
            Manim style   ▼        Remotion style  ▼       Voice-over style  ▼
       Python animations timed    React scenes, one         voiceover.wav + timeline.json
       to each line               <Sequence> per line       + subtitles.srt + captions.json
                          │                        │                         │
                          ▼                        ▼                         ▼
                     final .mp4               final .mp4        slides · screen recordings · editors · …
```

| | Role | Runs on |
|---|---|---|
| **Local machine** | scripts, rendering (by default), the starter voice, recording, transcription, verification | macOS, Linux, or Windows via WSL2 (Ubuntu). The voice recorder also runs natively on Windows. |
| **GPU host** (optional) | your own voice: generation and fine-tuning; rendering, when you ask for it with `--remote` | any Linux machine with an NVIDIA GPU—either this machine (`COMPUTE=local` in `config.env`) or over SSH (`GPU_HOST`, including a Windows PC running Linux in WSL2, tested in #13) |

## Set up your computer

Everything up to a finished, narrated video works **on a laptop, with no GPU**. The starter voice (Kokoro) runs locally. Your own fine-tuned voice is an upgrade you can add later.

Install the tools for your system. Only Manim needs LaTeX (`mactex`, `texlive`), and only Remotion needs Node.js:

| System | Command |
|---|---|
| macOS | `brew install uv ffmpeg whisper.cpp node && brew install --cask mactex` |
| Linux (Debian, Ubuntu) | `sudo apt install ffmpeg texlive-latex-extra texlive-fonts-extra libcairo2-dev libpango1.0-dev pkg-config cmake build-essential`, install [uv](https://docs.astral.sh/uv/getting-started/installation/), and build [whisper.cpp](https://github.com/ggml-org/whisper.cpp) so `whisper-cli` is on your `PATH`: `git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp && cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release && cmake --build whisper.cpp/build -j --target whisper-cli`, then add `whisper.cpp/build/bin` to your `PATH`. With an NVIDIA GPU and the CUDA toolkit (`nvcc`), add `-DGGML_CUDA=ON` to the first `cmake`; transcription is much faster than on the CPU |
| Windows (WSL2 Ubuntu) | Same packages inside WSL2 Ubuntu (TeX Live, Node.js 20.19+, `uv`, `whisper-cli`). Install the NVIDIA driver **on Windows only**, never inside WSL, and clone the repo in the WSL filesystem (`~/explainer-studio`), not `/mnt/c` |

The Remotion style also needs Node.js 20.19 or later (Homebrew's `node` on macOS; on Linux, use [nodejs.org](https://nodejs.org/) or nvm, since distribution packages are often older).

**Windows (WSL2) notes:**
- Install the NVIDIA driver on Windows only; WSL2 exposes it to Ubuntu automatically. Never install a Linux NVIDIA driver inside WSL. (RTX 50-series Blackwell GPUs need PyTorch 2.7+ with CUDA 12.8+; the GPU environments already pin PyTorch 2.15+cu132.)
- Keep the clone inside the WSL Linux filesystem (`~/explainer-studio`), not `/mnt/c/...`, for filesystem speed.
- To record natively on Windows, the Windows side needs its own uv and its own clone. Install uv in PowerShell (`winget install astral-sh.uv`), clone the repo a second time on a Windows drive (for example `C:\explainer-studio`), and run `uv run python voice_kit/record.py <session> <take>` there. Don't run uv from a `\\wsl$\...` path: its virtualenv doesn't work across that share. The Windows clone is only for recording. Copy the session folder into the WSL clone (inside WSL: `cp -r /mnt/c/explainer-studio/voice_kit/sessions/<session> voice_kit/sessions/`), then run `explainer voice record <session> <take> --check` inside WSL. A WAV from any other Windows recorder (mono, 48 kHz, 24-bit) goes the same way.
- Or record inside WSL2 through WSLg: `sudo apt install libportaudio2 pulseaudio-utils`, then `explainer voice record` as on Linux.

Then run `uv run explainer setup` in your copy of this repo. You can run it again at any time, and `explainer setup --check` only shows what is ready and what is missing. Setup:

- installs the Python packages into the copy, in the versions of its lock file;
- creates `config.env`, your settings (starter voice: Kokoro);
- downloads Whisper, which checks the narration, and the Kokoro voice, about 2 GB, into `voice_kit/`;
- lists the tools that are missing, with the command that installs each one;
- adds the shortcut, so that you can type just `explainer`, in any folder.

**What the shortcut installs:** one tiny program named `explainer`, as a uv tool called `explainer-launcher`. It has no packages of its own. It only starts the command in your copy of this repo, so the versions in the lock file always apply. Inside a copy where you ran setup, it uses that copy; anywhere else, the one where you ran setup last. In a copy where you never ran setup, it stops and tells you, so that a downloaded folder can't run its own code.

- **`explainer` isn't found?** Put `uv run` in front, inside the copy: `uv run explainer draft my_topic`. Setup also tells you if the shortcut's folder isn't on your `PATH`.
- **You moved or deleted that copy?** Run `uv run explainer setup` in the new place.
- **To remove the shortcut,** run `uv tool uninstall explainer-launcher`.

**Try it with an example.** This one is a short voice-over, and needs neither LaTeX nor Node.js. The result is in `output/hello_voiceover/`:

```bash
mkdir -p .work && cp -r examples/hello_voiceover .work/
explainer finish hello_voiceover
```

`examples/attention` is a complete Manim video of 6½ minutes. Build it the same way.

**Upgrade to your own voice** (optional): you need an NVIDIA GPU on Linux—either on this same machine or over SSH (your workstation, a Windows PC running Linux in WSL2, or a rented cloud GPU). Install `uv`, `rsync`, `ffmpeg` and a C compiler (`apt install rsync ffmpeg build-essential cmake` on Ubuntu). In `config.env`, set `COMPUTE=local` to run on this machine, or set `GPU_HOST` (that selects `COMPUTE=ssh`; for a non-default port, use a `Host` alias in `~/.ssh/config`). To run GPU jobs (narration engines, F5 training, and evaluation) inside `gpu/Dockerfile` instead of installing Python GPU environments on the host, also set `GPU_RUNTIME=docker` (uses the NVIDIA Container Toolkit on Linux, or Docker Desktop's WSL2 backend on Windows—Docker Desktop is free for personal use, education, and small businesses, paid for larger companies; Docker on macOS cannot reach Metal, so Macs keep running natively). Then:

```bash
explainer setup --gpu
```

This installs the voice engines and Whisper on the GPU host and checks the GPU. It also says which voice clips on the host it replaces. Lines generated there are also checked there, so narration barely uses your machine.

**Render on the GPU host too** (optional): `explainer render <name> --remote` copies the video and its narration to the host, renders it there and copies the mp4 back to `output/<name>.mp4`, so your laptop stays free. Rendering uses the CPU, not the GPU, so it isn't always faster; it frees your machine. The host (Linux, or Linux in WSL2 on Windows) needs:

| Style | On the host |
|---|---|
| Manim | `uv`, LaTeX, and the Pango and Cairo headers (Manim's text library has no Linux wheels, so it compiles on first install): `sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm libpango1.0-dev libcairo2-dev pkg-config` |
| Remotion | Node.js 20.19+ (nvm works) and the libraries for Remotion's headless browser, which minimal installs such as WSL2's Ubuntu often lack: `sudo apt install libnss3 libdbus-1-3 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 libgbm1 libasound2t64 libxrandr2 libxkbcommon0 libxfixes3 libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2` (Ubuntu 24.04 names) |

Each render runs in a fresh folder under `~/explainer-render` on the host (`RENDER_DIR` in `config.env`) that is deleted afterwards, so the host keeps no render state between runs.

Then record, train, and switch. See [Your voice](#your-voice).

## Use it with an AI agent

The repo is set up for AI coding agents. [`AGENTS.md`](AGENTS.md), which Claude Code, Codex, Cursor, Gemini CLI, and others read automatically, holds the workflow every video shares (plan, script, draft, narration, render), with a quality gate at each step. It points to a playbook for each style in [`docs/agents/`](docs/agents/).

There are also two installable skills, packaged as a plugin for each agent: `make-explainer-video` and `record-voice-session` (recording your voice for a custom voice model). Install them the way your agent does:

| Agent | Install |
|---|---|
| Any skill-aware agent (Cursor, Codex, Gemini CLI, Amp, Cline, OpenCode and more) | `npx skills add DebankurS/explainer-studio --skill make-explainer-video` (add `--skill record-voice-session` for voice recording) |
| Claude Code | `/plugin install explainer-studio --marketplace DebankurS/explainer-studio` |
| GitHub Copilot CLI | `copilot plugin marketplace add DebankurS/explainer-studio`, then `copilot plugin install explainer-studio@explainer-studio` |
| Codex | `codex plugin marketplace add DebankurS/explainer-studio`, then `codex plugin add explainer-studio@explainer-studio` |
| Antigravity CLI | `agy plugin install https://github.com/DebankurS/explainer-studio` |
| Gemini CLI | `gemini extensions install https://github.com/DebankurS/explainer-studio` |

On Claude Code versions before 2.1.275, add the marketplace first: `/plugin marketplace add DebankurS/explainer-studio`, then `/plugin install explainer-studio@explainer-studio`.

The plugin brings in both skills. Videos are still made in a clone of this repo (with `uv run explainer setup`), and the skills offer to clone it if you aren't in one.

Then just ask. You don't need to know how the videos are made: the agent asks, one question at a time, how you'd like the topic explained and what you already know, then describes the whole video back to you. Once you say yes, it writes a script that builds up from what you're missing and passes quickly over what you know. What you tell it stays in `.work/<name>/baseline.md`, which is git-ignored and deleted after the final render.

For example:

> *Make a 3-minute Manim explainer on how gradient descent works, for beginners. Show me the script before building the animations.*

> *Turn `notes/kubernetes-intro.md` into a voice-over with subtitles. I'll record the screen myself.*

> *The attention video says "W Q" too fast in chapter 3. Slow that part down and re-render.*

> *Make a 60-second explainer on binary search with my publish voice, ready for YouTube.*

## Make your first video

The steps and the options are the same in every style:

```bash
explainer new gradient_descent --style manim
explainer draft gradient_descent
explainer sheet gradient_descent
explainer narrate gradient_descent
explainer render gradient_descent
```

1. **`new`** creates `.work/gradient_descent/`, the working folder. Its name starts with a dot, so file managers hide it; open it from your editor or a terminal. Without `--style`, it asks. For a phone held upright, add `--vertical`; the result is then `output/gradient_descent.vertical.mp4`.
2. **Write the video** in that folder. What you write depends on the style:

   | Style | You write | You get |
   |---|---|---|
   | `manim` | `gradient_descent.py`: Python animations, with the lines to say | `output/gradient_descent.mp4` |
   | `remotion` | `script.md`: the lines, and `src/scenes.tsx`: React scenes | `output/gradient_descent.mp4` |
   | `voiceover` | `script.md`: the lines | `output/gradient_descent/`: the sound, a timeline and subtitles, for pictures you make elsewhere |

3. **`draft`** makes a small preview. It works before you narrate: lines without audio are silent, and their lengths are estimated. `--lines 12-15` previews only those lines.
4. **`sheet`** makes pictures of the newest draft or render, to check the layout at a glance.
5. **`narrate`** speaks every line and checks it. Only new and changed lines are made again.
6. **`render`** makes the final result, then deletes the working folder. `--keep` keeps it, and `--4k` makes the video larger.

A voice-over has no pictures, so it skips `draft` and `sheet`, and `render` doesn't take `--vertical`, `--4k` or `--remote`.

**`finish` narrates and renders in one go,** also several videos: `explainer finish gradient_descent attention`.

Good to know:

- **You changed a line and didn't narrate it?** The render stops and names the line, so an old or silent line can't get into the result.
- **A line may not sound right?** `finish` still makes the result, lists the line and keeps the working folder, also when you run it again. When you're happy, run `explainer render gradient_descent` on its own.
- **A voice-over among several videos?** `finish` then refuses `--4k`, `--vertical`, `--landscape` and `--remote`. Finish the voice-overs in a command of their own.

A Manim scene looks like this. Each `self.vo()` block is one narration line, and the animations in it play while the line is spoken:

```python
from manim import *
from explainer import NarratedScene


class GradientDescentExplained(NarratedScene):
    def construct(self):
        title = Text("Gradient descent", font_size=72)
        with self.vo("Let's talk about how neural networks actually learn."):
            self.play(Write(title), run_time=2)
```

In `script.md`, each paragraph is one line, and each `##` heading starts a chapter. More on every style, and on adding new ones: [`docs/STYLES.md`](docs/STYLES.md).

## Your voice

1. **Record** a session: `explainer voice new 02_general`, then `explainer voice record 02_general` for each take. It's mostly unscripted free talk, about 10 minutes, with a live meter and a quality check after every take.
2. **Process** it with `explainer voice process`: denoise, transcribe, and cut it into verified clips.
3. **Train** on the GPU host with `explainer voice train v1`: fine-tune F5-TTS, about 30 minutes on a 16 GB GPU. `explainer voice status v1` shows progress.
4. **Choose** a checkpoint: `explainer voice eval v1` lists them, and with `--checkpoints 1800 2400` exports those, compares them with the original F5 model on sentences kept out of training, and copies the samples back; listen, then set `EXPLAINER_VOICE` in `config.env`. To compare it with other engines on one scale, run `explainer voice eval --voices <voice> <voice>...` ([how to read the table](voice_kit/README.md#4-pick-the-best-checkpoint)).

Every new recording session can feed a new model version. The full guide is [`voice_kit/README.md`](voice_kit/README.md).

| Voice string | Engine | Runs on | Use for |
|---|---|---|---|
| `kokoro:af_heart` (**default for new setups**) | Kokoro: 54 stock voices (`af_heart`, `am_michael`, `bm_george`, …) | your laptop, CPU | getting started; publishing (Apache-2.0) |
| `mine:ft3000:s02+s05:tuned` | F5-TTS fine-tuned on your voice | GPU host | personal and non-commercial videos in your voice |
| `chatterbox:s02+s05` | Chatterbox zero-shot clone of your voice | GPU host | published or monetised videos in your voice |

Set `EXPLAINER_VOICE` (default voice) and `EXPLAINER_PUBLISH_VOICE` (used with `--publish`) in `config.env`. `explainer narrate` and `explainer finish` save the publish voice with the video, so you give `--publish` once. To use another voice just once, put it in front: `EXPLAINER_VOICE=kokoro:bm_george explainer finish my_topic`.

Two more engines, **Orpheus 3B** (LoRA fine-tuning) and **Dia 1.6B** (zero-shot cloning), are installed as experiments and not yet evaluated. See [`voice_kit/engines/`](voice_kit/engines/).

## Commands

Every command has `--help`, and `--json` prints its result for a program to read.

**Making videos**

| Command | What it does |
|---|---|
| `explainer new <name> [--style manim\|remotion\|voiceover] [--vertical]` | starts a video (without `--style`, it asks) |
| `explainer draft <name> [--lines 12-15] [--vertical\|--landscape]` | makes a quick preview, of the whole video or only those lines. `--live` opens Remotion's live preview instead |
| `explainer finish <name> [<name>…] [--publish]` | narrates and renders one or more videos, with the options of `render`. When a video fails, its log is `.work/<name>/finish.log` |
| `explainer sheet <name>` | makes pictures of the newest render or draft, to check the layout |
| `explainer narrate <name> [--publish] [--fresh]` | speaks and checks every line. `--publish` uses your publish voice from now on, and `--fresh` makes every line again |
| `explainer narrate <name> --names-only` | lists names that have no pronunciation yet, and narrates nothing |
| `explainer redo <name> "<phrase>"` | gives the lines with a phrase a new take |
| `explainer render <name> [--vertical\|--landscape] [--4k] [--remote] [--keep]` | makes the final result, 1920×1080 at 30 fps unless the video is [vertical or 4K](docs/STYLES.md#vertical-and-4k), with its chapters, transcript and subtitles. `--remote` renders on the GPU host, and `--keep` keeps the working files |
| `explainer setup [--check] [--gpu]` | gets this computer ready, or only shows what is missing (`--check`), or sets up the GPU worker (`--gpu`) |

**Making your own voice**

| Command | What it does |
|---|---|
| `explainer voice new <session>` | starts a recording session: mostly free talk, plus short texts to read |
| `explainer voice record <session> [<take>]` | records the next take, or the one you name, with a live meter. Then it checks the take, and blocks one that is too noisy to clean |
| `explainer voice process` | turns recordings into checked clips; unchanged sessions are skipped |
| `explainer voice train <version> [--epochs 300]` | fine-tunes your voice on the GPU host, in the background |
| `explainer voice status [<version>]` | shows how training is going, and the saved checkpoints |
| `explainer voice eval <version> [--checkpoints 1800 2400]` | scores checkpoints on sentences kept out of training, and copies the samples back |

**`make` still works, until the end of February 2027.** Each `make` command prints the `explainer` command to use instead. The [notes of v0.30.0](https://github.com/DebankurS/explainer-studio/releases/tag/v0.30.0) list them all.

## Project layout

```
explainer/          the Python package
  voice.py          voice core: voices, narration cache, scripts, voice-over assembly (any style)
  manim_style.py    NarratedScene for the Manim style
  config.py         reads config.env; the .work/ and output/ paths
  new.py            starts a video, for `explainer new`
  draft.py          previews for `explainer draft`
  narrate.py        narration for `explainer narrate` and `explainer redo`
  render.py         final results for `explainer render` and `explainer finish`, and the cleanup after them
  video.py          a video's folder, style and scene, for the commands above
  sheet.py          contact sheets for `explainer sheet`
  setup.py          gets this computer ready for `explainer setup`, and checks what it has
  shortcut.py       adds the `explainer` shortcut
  worker.py         runs scripts/compute.sh, for `explainer setup --gpu`
  voice_model.py    recording, training and scoring a voice, for `explainer voice`
  app.py, result.py the `explainer` command, and what it returns
  cli.py            its internal step for scripts/compute.sh
launcher/           the shortcut itself: runs `explainer` inside a copy of this repo
.work/              hidden working folder per video while you make it: script, scene code, narration, drafts, logs (git-ignored)
output/             finished videos, <name>.mp4, and voice-over tracks, <name>/ (git-ignored)
examples/           reference sources; copy one into .work/ to build it
  attention/        transformer attention (Manim)
  hello_voiceover/  script → voice-over track
templates/          starters used by `explainer new`
scripts/            compute.sh (GPU job dispatcher), dev.py (tasks for people who work on this repo), migrate.sh
voice_kit/          recording sessions, clip processing, training and narration scripts
gpu/                uv environments for the GPU host (F5-TTS, Chatterbox, Orpheus, Dia)
docs/               STYLES.md, TECH_NOTES.md, assets
package.json        npm workspace over .work/*, so Remotion videos share one node_modules/
tsconfig.json       lets Remotion, run from the repo root, compile each video's remotion.config.ts
```

Each video's working files live in `.work/<name>/` only until its final render succeeds; then that folder is deleted and only `output/` remains, so changing a finished video means making it again. `--keep` keeps them; a failed render deletes nothing.

**Videos from version 0.7 or older** live in `videos/<name>/` and `build/<name>/`. Move them once, with `bash scripts/migrate.sh`, before the end of February 2027, when that script goes away too. It moves files into `.work/<name>/` and `output/`, skips anything whose destination already exists, removes the emptied `videos/` and `build/`, and reinstalls the shared `node_modules/` for Remotion videos, moving each video's own copy to the Trash (macOS) or deleting it (elsewhere). Those versions kept no record of which lines passed the check, so the next `explainer narrate` makes the narration again, once.

## Licences

This project's code is released under the **[MIT License](LICENSE)**: use, modify, and share it freely, including commercially. The models it uses keep their own terms:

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

phonemizer and eSpeak NG turn words into sounds: Kokoro uses them to speak, and the narration and training clip checks use them to compare what was said with the script. They are installed as dependencies and are not included in this repository, whose own code stays MIT. If you distribute a bundle that contains them, such as a Docker image or an installer, that bundle must meet the GPL terms.

For monetised videos, use Kokoro or Chatterbox (set as `EXPLAINER_PUBLISH_VOICE`). Voice recordings, clips, and checkpoints are excluded by `.gitignore`; never publish them. They're personal biometric data.

Only clone voices you have consent to use: your own, or someone who has explicitly agreed.

## Documentation

| Document | Covers |
|---|---|
| [`docs/STYLES.md`](docs/STYLES.md) | the Manim, Remotion and voice-over styles, and how to add new ones |
| [`docs/agents/`](docs/agents/) | the per-style playbooks that `AGENTS.md` points coding agents to |
| [`voice_kit/README.md`](voice_kit/README.md) | recording, processing, training, and choosing your voice |
| [`docs/TECH_NOTES.md`](docs/TECH_NOTES.md) | internals, formats, parameters, versions, decisions, troubleshooting |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | development setup and conventions |
| [Releases](https://github.com/DebankurS/explainer-studio/releases) | what changed in each version |

## Contributing

Issues and pull requests are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md). Run `uv run python scripts/dev.py check` before opening a PR.
