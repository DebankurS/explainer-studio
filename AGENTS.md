# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. Read this file first, then `README.md` for the human-facing overview.

## What you can build here

| Style | Output | Use it for |
|---|---|---|
| **Manim** | a rendered `.mp4`: animations timed to narration | math, ML, algorithms, anything you can draw |
| **Voice-over** | `voiceover.wav` + `timeline.json` + `subtitles.srt` | slides, screen recordings, any visuals the user makes elsewhere |

The voice comes from `config.env` (`EXPLAINER_VOICE`). If there's no config, it's **Kokoro**, which runs locally on the CPU and needs nothing beyond `make models`. Some users have their own fine-tuned voice on a GPU host; the commands are the same either way.

## Setup check (do this first)

```bash
make setup
make models
make check
```

- `make setup` runs `uv sync` and creates `config.env` if it's missing.
- `make models` downloads the Whisper model (verification) and the Kokoro starter voice.
- `make check` must pass.

LaTeX is required for `MathTex`. On macOS that's MacTeX, and the Makefile already adds `/Library/TeX/texbin` to `PATH`. If `latex` is missing, tell the user to install it; don't try to work around it.

## Playbook: "Make a video about X"

Work through these steps in order. **Don't skip the quality gates (🔍).**

### 1. Plan the script

- Ask, or decide, the style (Manim by default for technical topics), the target length, and the audience.
- Write the narration first, as a list of short paragraphs. Each paragraph is one narration line: 1–4 sentences, one idea.
- Write for the ear: conversational, concrete, and "Here's the thing…"-style transitions. About 150 words per minute.
- **Spell symbols the way they're spoken:** "W Q", "root d k", "x squared". The voice reads text literally.
- 🔍 Show the user the script outline before building visuals, if they're available to review it.

### 2a. Manim style

```bash
make new name=<topic>
```

This creates `videos/<topic>/<topic>.py`, a `NarratedScene` subclass.

- One method per chapter, called from `construct()`, with `self.clear_scene()` between chapters.
- Each narration line goes in a block. The animations inside it play during the line, and the block waits for the line to end:
  ```python
  with self.vo("The dot product measures how aligned two vectors are."):
      self.play(GrowArrow(arrow), run_time=1.5)
  ```
- Keep the animation time inside a block shorter than the line (about 2.6 words per second).
- Reuse the helpers in `videos/attention/attention.py` (vectors, matrices, bubbles, token rows) instead of reinventing them.
- `Text(..., disable_ligatures=True)` always, and `MathTex` for math (never Unicode subscripts in `Text`).
- Lay out rows with `VGroup(...).arrange(RIGHT, buff=...)`, never fixed x positions; long words collide.

```bash
make draft video=<topic>
```

This renders a silent 480p draft at estimated timings.

🔍 **Look at the frames before going further.** Make a contact sheet and view it:

```bash
ffmpeg -i videos/<topic>/media/videos/<topic>/480p15/*.mp4 -vf "fps=1/5,scale=640:-1,tile=3x3" /tmp/sheet_%02d.png
```

Check for overlapping text, labels running off screen, unreadable sizes, and empty frames. Fix and re-draft until it's clean.

```bash
make narrate video=<topic>
make render video=<topic>
```

`make narrate` generates the voice for every line, trims leaks, and verifies with Whisper. 🔍 It must end with `[]` (no failed lines). If a line fails, reword it (usually an unusual word or symbol) and rerun; only failed or changed lines regenerate. `make render` then produces the final 1080p video.

🔍 Contact-sheet the final render too, and check the duration and audio track with `ffprobe`.

**Fixing individual lines.** The same text always produces the same audio (a fixed seed), so regenerating alone changes nothing.
- **Bad take** (odd emphasis, glitch): `make redo video=<topic> match="<phrase from the line>"` gives only those lines a new take with a new seed, verifies them, and you re-render.
- **Mispronounced word:** reword it, or spell it phonetically, then `make narrate`.
- **Regenerate everything:** `make narrate video=<topic> fresh=1`.
- Kokoro is deterministic: reword instead of redoing.

### 2b. Voice-over style

```bash
make new name=<topic> style=voiceover
```

Write `videos/<topic>/script.md`: one paragraph per line, `# headings` and `<!-- comments -->` aren't spoken, and `[pause 1.5]` adds silence. Then:

```bash
make voiceover video=<topic>
```

🔍 This must verify cleanly too. It writes `videos/<topic>/out/voiceover.wav`, `timeline.json` (start and end of each line), and `subtitles.srt`. Use the timeline to time slides or cuts in whatever tool makes the visuals.

### 3. Hand over

Tell the user the output path, the duration, and anything you weren't sure about. **Don't open or play files unless asked.**

## Rules

- **uv only:** `uv add`, `uv run`. Never pip, the system Python, or `uv pip install`.
- Use `make` targets (`make help`). Run `make check` after code changes.
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, or `CLAUDE.local.md`. `.gitignore` covers them; don't override it.
- **Voices:** only clone voices with the owner's consent. Never imitate a real person. For published or monetised videos, use `EXPLAINER_PUBLISH_VOICE` (`make voiceover ... publish=1`, or `VOICE = VOICE_PUBLISH` in a scene) and check the licence table in `README.md`.
- Long jobs (training, renders) belong in the background. Wait on a command that exits when the job does.
- Keep `explainer/voice.py` free of Manim imports, because other styles depend on it.
- Code style: Ruff (`make format`), no code comments; explain in commit messages and docs.

## Where things are

| Need | Look at |
|---|---|
| A worked Manim example | `videos/attention/attention.py` |
| A voice-over example | `videos/hello_voiceover/script.md` |
| How styles work, and how to add one | `docs/STYLES.md` |
| Recording and training the owner's voice | `voice_kit/README.md` |
| Internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| Machine-specific notes (if present, never commit) | `CLAUDE.local.md` |
