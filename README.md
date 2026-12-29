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

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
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
- 📈 **Grows with you.** Record more sessions and retrain; model versions never break existing videos. If a voice you use changes, `make narrate` makes the affected lines again and says why.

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
| **GPU host** (optional) | your own voice: generation and fine-tuning; rendering, when you ask for it with `where=remote` | any Linux machine with an NVIDIA GPU—either this machine (`COMPUTE=local` in `config.env`) or over SSH (`GPU_HOST`, including a Windows PC running Linux in WSL2, tested in #13) |

## Quick start

Everything up to a finished, narrated video works **on a laptop, with no GPU**. The starter voice (Kokoro) runs locally. Your own fine-tuned voice is an upgrade you can add later.

Install the tools for your system:

| System | Command |
|---|---|
| macOS | `brew install uv ffmpeg whisper.cpp node && brew install --cask mactex` |
| Linux (Debian, Ubuntu) | `sudo apt install ffmpeg texlive-latex-extra texlive-fonts-extra libcairo2-dev libpango1.0-dev pkg-config cmake build-essential`, install [uv](https://docs.astral.sh/uv/getting-started/installation/), and build [whisper.cpp](https://github.com/ggml-org/whisper.cpp) so `whisper-cli` is on your `PATH`: `git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp && cmake -S whisper.cpp -B whisper.cpp/build -DCMAKE_BUILD_TYPE=Release && cmake --build whisper.cpp/build -j --target whisper-cli`, then add `whisper.cpp/build/bin` to your `PATH`. With an NVIDIA GPU and the CUDA toolkit (`nvcc`), add `-DGGML_CUDA=ON` to the first `cmake`; transcription is much faster than on the CPU |
| Windows (WSL2 Ubuntu) | Same packages inside WSL2 Ubuntu (TeX Live, Node.js 20.19+, `uv`, `whisper-cli`). Install the NVIDIA driver **on Windows only**, never inside WSL, and clone the repo in the WSL filesystem (`~/explainer-studio`), not `/mnt/c` |

The Remotion style also needs Node.js 20.19 or later (Homebrew's `node` on macOS; on Linux, use [nodejs.org](https://nodejs.org/) or nvm, since distribution packages are often older).

**Windows (WSL2) notes:**
- Install the NVIDIA driver on Windows only; WSL2 exposes it to Ubuntu automatically. Never install a Linux NVIDIA driver inside WSL. (RTX 50-series Blackwell GPUs need PyTorch 2.7+ with CUDA 12.8+; the GPU environments already pin PyTorch 2.15+cu132.)
- Keep the clone inside the WSL Linux filesystem (`~/explainer-studio`), not `/mnt/c/...`, for filesystem speed.
- To record natively on Windows, the Windows side needs its own uv and its own clone. Install uv in PowerShell (`winget install astral-sh.uv`), clone the repo a second time on a Windows drive (for example `C:\explainer-studio`), and run `uv run python voice_kit/record.py <session> <take>` there. Don't run uv from a `\\wsl$\...` path: its virtualenv doesn't work across that share. The Windows clone is only for recording. Copy the session folder into the WSL clone (inside WSL: `cp -r /mnt/c/explainer-studio/voice_kit/sessions/<session> voice_kit/sessions/`), then run `make record session=<session> take=<take> check=1` inside WSL. A WAV from any other Windows recorder (mono, 48 kHz, 24-bit) goes the same way.
- Or record inside WSL2 through WSLg: `sudo apt install libportaudio2 pulseaudio-utils`, then `make record` as on Linux.

Then:

```bash
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio
make setup
make models
mkdir -p .work && cp -r examples/attention .work/
make narrate video=attention
make render video=attention
```

- `make setup` installs the dependencies and creates `config.env` (starter voice: Kokoro).
- `make models` downloads Whisper (for verification) and the Kokoro voice, about 2 GB.
- `make narrate` narrates the example video with the starter voice; every line is verified.
- `make render` renders it at 1080p to `output/attention.mp4`, then deletes the working copy in `.work/attention/` (add `keep=1` to keep it).

**Upgrade to your own voice** (optional): you need an NVIDIA GPU on Linux—either on this same machine or over SSH (your workstation, a Windows PC running Linux in WSL2, or a rented cloud GPU). Install `uv`, `rsync`, `ffmpeg` and a C compiler (`apt install rsync ffmpeg build-essential cmake` on Ubuntu). In `config.env`, set `COMPUTE=local` to run on this machine, or set `GPU_HOST` (that selects `COMPUTE=ssh`; for a non-default port, use a `Host` alias in `~/.ssh/config`). To run GPU jobs (narration engines, F5 training, and evaluation) inside `gpu/Dockerfile` instead of installing Python GPU environments on the host, also set `GPU_RUNTIME=docker` (uses the NVIDIA Container Toolkit on Linux, or Docker Desktop's WSL2 backend on Windows—Docker Desktop is free for personal use, education, and small businesses, paid for larger companies; Docker on macOS cannot reach Metal, so Macs keep running natively). Then:

```bash
make deploy-gpu
```

- `make deploy-gpu` installs the voice engines and Whisper on the GPU host and checks the GPU. It also says which voice clips on the host it replaces. Lines generated there are also checked there, so narration barely uses your machine.

**Render on the GPU host too** (optional): `make render video=<n> where=remote` copies the video and its narration to the host, renders it there and copies the mp4 back to `output/<n>.mp4`, so your laptop stays free. Rendering uses the CPU, not the GPU, so it isn't always faster; it frees your machine. The host (Linux, or Linux in WSL2 on Windows) needs:

| Style | On the host |
|---|---|
| Manim | `uv`, LaTeX, and the Pango and Cairo headers (Manim's text library has no Linux wheels, so it compiles on first install): `sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm libpango1.0-dev libcairo2-dev pkg-config` |
| Remotion | Node.js 20.19+ (nvm works) and the libraries for Remotion's headless browser, which minimal installs such as WSL2's Ubuntu often lack: `sudo apt install libnss3 libdbus-1-3 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 libgbm1 libasound2t64 libxrandr2 libxkbcommon0 libxfixes3 libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2` (Ubuntu 24.04 names) |

Each render runs in a fresh folder under `~/explainer-render` on the host (`RENDER_DIR` in `config.env`) that is deleted afterwards, so the host keeps no render state between runs.

Then record, train, and switch. See [Your voice](#your-voice).

## Use it with an AI agent

The repo is set up for AI coding agents. [`AGENTS.md`](AGENTS.md), which Claude Code, Codex, Cursor, Gemini CLI, and others read automatically, holds the workflow every video shares (planning, script, narration, hand-over) and points to a playbook for each style in [`docs/agents/`](docs/agents/): draft, frame check, then render, with a quality gate at each step.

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

The plugin brings in both skills. Videos are still made in a clone of this repo (with `make setup` and `make models`), and the skills offer to clone it if you aren't in one.

Then just ask. You don't need to know how the videos are made: the agent asks, one question at a time, how you'd like the topic explained and what you already know, then describes the whole video back to you. Once you say yes, it writes a script that builds up from what you're missing and passes quickly over what you know. What you tell it stays in `.work/<n>/baseline.md`, which is git-ignored and deleted after the final render.

For example:

> *Make a 3-minute Manim explainer on how gradient descent works, for beginners. Show me the script before building the animations.*

> *Turn `notes/kubernetes-intro.md` into a voice-over with subtitles. I'll record the screen myself.*

> *The attention video says "W Q" too fast in chapter 3. Slow that part down and re-render.*

> *Make a 60-second explainer on binary search with my publish voice, ready for YouTube.*

## Make your first video

**Manim style:**

```bash
make new name=gradient_descent style=manim
make draft video=gradient_descent
make narrate video=gradient_descent
make render video=gradient_descent
```

- `make new` scaffolds `.work/gradient_descent/gradient_descent.py`, in a hidden working folder.
- `make draft` renders a small preview so you can check the layout. It works before you narrate: lines without audio are silent, and their lengths are estimated.
- `make narrate` generates your voice for every line and verifies it.
- `make render` produces the final 1080p video, `output/gradient_descent.mp4`, and deletes `.work/gradient_descent/` (`keep=1` keeps it for more changes).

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

Edit `.work/product_demo/script.md` (one paragraph per line), then `make voiceover` writes `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json`, `transcript.txt` and, if the script has `##` headings, `chapters.txt` to `output/product_demo/` and deletes `.work/product_demo/` (`keep=1` keeps it; it stays anyway while lines may not sound right).

More on both, and on adding new styles: [`docs/STYLES.md`](docs/STYLES.md).

## Your voice

1. **Record** a session: `make session name=02_general`, then `make record …` for each take. It's mostly unscripted free talk, about 10 minutes, with a live meter and a quality check after every take.
2. **Process** it with `make voice-process`: denoise, transcribe, and cut it into verified clips.
3. **Train** on the GPU host with `make train version=v1`: fine-tune F5-TTS, about 30 minutes on a 16 GB GPU. `make train-status version=v1` shows progress.
4. **Choose** a checkpoint: `make train-eval version=v1 ckpts="…"` exports them, compares them with the original F5 model on sentences kept out of training, and copies the samples back; listen, then set `EXPLAINER_VOICE` in `config.env`. To compare it with other engines on one scale, run `uv run explainer voice eval --voices <voice> <voice>...` ([how to read the table](voice_kit/README.md#4-pick-the-best-checkpoint)).

Every new recording session can feed a new model version. The full guide is [`voice_kit/README.md`](voice_kit/README.md).

| Voice string | Engine | Runs on | Use for |
|---|---|---|---|
| `kokoro:af_heart` (**default for new setups**) | Kokoro: 54 stock voices (`af_heart`, `am_michael`, `bm_george`, …) | your laptop, CPU | getting started; publishing (Apache-2.0) |
| `mine:ft3000:s02+s05:tuned` | F5-TTS fine-tuned on your voice | GPU host | personal and non-commercial videos in your voice |
| `chatterbox:s02+s05` | Chatterbox zero-shot clone of your voice | GPU host | published or monetised videos in your voice |

Set `EXPLAINER_VOICE` (default voice) and `EXPLAINER_PUBLISH_VOICE` (used with `publish=1`) in `config.env`. `make narrate` and `make voiceover` with `publish=1` save the publish voice with the video, so you give it once. A one-off override also works, before or after the command: `EXPLAINER_VOICE=kokoro:bm_george make narrate video=my_topic` or `make narrate video=my_topic EXPLAINER_VOICE=kokoro:bm_george`.

Two more engines, **Orpheus 3B** (LoRA fine-tuning) and **Dia 1.6B** (zero-shot cloning), are installed as experiments and not yet evaluated. See [`voice_kit/engines/`](voice_kit/engines/).

## Commands

| Command | What it does |
|---|---|
| `make setup` | install dependencies, create `config.env` |
| `make models [training=1]` | download Whisper and the Kokoro starter voice (plus the denoiser for training, which is otherwise downloaded when a recording first needs it) |
| `make deploy-gpu` | set up or update the compute backend (`COMPUTE` in `config.env`) |
| `make new name=<n> style=manim\|remotion\|voiceover` | scaffold a new video (without `style=`, it asks) |
| `make draft video=<n> [from=12 to=15] [format=vertical]` | quick preview (Manim: 480p; Remotion: quarter size), of the whole video or only those narration lines, before or after narrating |
| `make narrate video=<n> [publish=1]` | generate and verify narration, in any style |
| `make render video=<n> [format=vertical] [quality=4k] [where=remote] [keep=1]` | final render to `output/<n>.mp4` (a voice-over: to `output/<n>/`), 1920×1080 at 30 fps unless the video was started as vertical or you ask for [vertical or 4K](docs/STYLES.md#vertical-and-4k), with its chapters, transcript and subtitles next to it, here or on the GPU host; then deletes `.work/<n>/` unless `keep=1` |
| `make finish video="<n> <n>" [format=vertical] [quality=4k] [where=remote] [publish=1] [fresh=1] [keep=1]` | narrate, verify and render several videos in one go, with progress, timings and a log per video (`.work/<n>/finish.log`, kept when a video fails); keeps `.work/<n>/` when lines may not sound right, until you run `make render` |
| `make studio video=<n>` | live Remotion Studio preview, before or after narrating |
| `make sheet video=<n> [every=5]` | contact sheets of the newest render or draft (in `.work/<n>/sheets/`, or a temporary folder once the working files are gone), plus its duration and audio |
| `make migrate [video=<n>]` | move videos from the older `videos/` and `build/` folders into `.work/` and `output/`; narration that has no record of being checked is made again the next time you narrate |
| `make redo video=<n> match="<phrase>"` | new take (new seed) of just the lines containing the phrase; both styles |
| `make narrate video=<n> fresh=1` | regenerate every line |
| `make names video=<n>` | list names in the script with no pronunciation entry, without narrating (the agent fills these in) |
| `make voiceover video=<n> [publish=1] [keep=1]` | voice-over track, timeline with word times, subtitles, and word-level captions (a voice-over video's `.work/<n>/` is then deleted unless `keep=1` or lines may not sound right) |
| `make session name=<n> [packs=… talk=…]` | new recording session script: mostly free-talk prompts plus short packs |
| `make record session=<n> take=<id>` | record one take from your mic: live meter, then a quality check that blocks takes too noisy to clean (`check=1` checks an existing file) |
| `make voice-process` | recording sessions → training clips; unchanged sessions are skipped (`fresh=1` rebuilds them all) |
| `make train version=v2 [epochs=300]` | fine-tune your voice on the GPU host (runs in the background) |
| `make train-status version=v2` | GPU usage, progress, saved checkpoints |
| `make train-eval version=v2 ckpts="1800 3000"` | export checkpoints, score them against zero-shot F5 on held-out sentences, then copy the samples back |
| `make check` | every code check (lint, format, imports, shell syntax, ShellCheck, tests, plugin manifests, agent docs), with a list of the ones that failed |

**Typing just `explainer`:** the `make` targets above call a command named `explainer`. `uv run explainer setup` adds a shortcut for it that works in any folder and uses the package versions in this repo's lock file. Inside a copy of the repo where you ran setup, it uses that copy; anywhere else, the one where you ran setup last. In a copy where you never ran setup, it stops and tells you, so that a downloaded folder can't run its own code. If you move or delete that copy, the shortcut stops working; run `uv run explainer setup` in the new place to repair it. When a command prints a `make` command as the next step, run that one inside the copy. To remove it, run `uv tool uninstall explainer-launcher`.

## Project layout

```
explainer/          the Python package
  voice.py          voice core: voices, narration cache, scripts, voice-over assembly (any style)
  manim_style.py    NarratedScene for the Manim style
  config.py         reads config.env; the .work/ and output/ paths
  new.py            starts a video, for `make new`
  draft.py          previews for `make draft` and `make studio`
  narrate.py        narration for `make narrate`, `voiceover`, `names` and `redo`
  render.py         final results for `make render` and `make finish`, and the cleanup after them
  video.py          a video's folder, style and scene, for the commands above
  sheet.py          contact sheets for `make sheet`
  setup.py          downloads the models for `make models`, and checks what this computer has
  shortcut.py       adds the `explainer` shortcut
  worker.py         runs scripts/compute.sh, for `make deploy-gpu`
  voice_model.py    recording, training and scoring a voice, for `make record`, `make train` and the others
  app.py, result.py the `explainer` command that the Makefile calls, and what it returns
  cli.py            its internal step for scripts/compute.sh
launcher/           the shortcut itself: runs `explainer` inside a copy of this repo
.work/              hidden working folder per video while you make it: script, scene code, narration, drafts, logs (git-ignored)
output/             finished videos, <name>.mp4, and voice-over tracks, <name>/ (git-ignored)
examples/           reference sources; copy one into .work/ to build it
  attention/        transformer attention (Manim)
  hello_voiceover/  script → voice-over track
templates/          starters used by `make new`
scripts/            compute.sh (GPU job dispatcher), migrate.sh
voice_kit/          recording sessions, clip processing, training and narration scripts
gpu/                uv environments for the GPU host (F5-TTS, Chatterbox, Orpheus, Dia)
docs/               STYLES.md, TECH_NOTES.md, assets
package.json        npm workspace over .work/*, so Remotion videos share one node_modules/
tsconfig.json       lets Remotion, run from the repo root, compile each video's remotion.config.ts
```

Each video's working files live in `.work/<n>/` only until its final render succeeds; then that folder is deleted and only `output/` remains, so changing a finished video means making it again. `keep=1` on `make render`, `make voiceover` or `make finish` keeps them; a failed render deletes nothing. `make voiceover` and `make finish` also keep them when they list lines that may not sound right.

Videos made with 0.7.x live in `videos/<n>/` and `build/<n>/`, and older ones kept everything (narration, `media/`, `out/`, `public/`, `node_modules/`) in `videos/<n>/`. Run `make migrate` once to move them into `.work/<n>/` and `output/`; it moves files, skips anything whose destination already exists, removes the emptied `videos/` and `build/`, and reinstalls the shared `node_modules/` for Remotion videos, moving each video's own copy to the Trash (macOS) or deleting it (elsewhere). Those versions kept no record of which lines passed the check, so the next `make narrate` or `make voiceover` generates the narration again, once.

To build an example, copy it into `.work/` and narrate and render it with whatever voice you have set up:

```bash
mkdir -p .work && cp -r examples/attention .work/
make narrate video=attention
make render video=attention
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
| [`CHANGELOG.md`](CHANGELOG.md) | release history |

## Contributing

Issues and pull requests are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md). Run `make check` before opening a PR.
