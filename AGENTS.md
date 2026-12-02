# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. Read this file first, then `README.md` for the human-facing overview.

## What you can build here

| Style | Output | Use it for |
|---|---|---|
| **Manim** | a rendered `.mp4`: animations timed to narration | math, ML, algorithms, anything you can draw |
| **Remotion** | a rendered `.mp4`: React scenes timed to narration | kinetic text, UI and product demos, charts, web-style motion graphics |
| **Voice-over** | `voiceover.wav` + `timeline.json` + `subtitles.srt` + `captions.json` | slides, screen recordings, any visuals the user makes elsewhere |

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

- Ask, or decide, the style (Manim by default for math and diagrams; Remotion for text-heavy, UI or web-style motion), the target length, and the audience.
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
- To land an animation on a spoken word, cue it. `vo()` yields the line, and `line.cue("word")` waits until that word is spoken (`line.cue("word", 2)` for its second occurrence):
  ```python
  with self.vo("Softmax turns these scores into weights.") as line:
      self.play(Write(scores))
      line.cue("weights")
      self.play(TransformMatchingTex(scores, weights))
  ```
  Word times come from Whisper after `make narrate`; drafts estimate them.
- Reuse the helpers in `videos/attention/attention.py` (vectors, matrices, bubbles, token rows) instead of reinventing them.
- `Text(..., disable_ligatures=True)` always, and `MathTex` for math (never Unicode subscripts in `Text`).
- Lay out rows with `VGroup(...).arrange(RIGHT, buff=...)`, never fixed x positions; long words collide.
- **Layout minimums:** keep text inside a 0.5-unit safe margin (about 70 px at 1080p), and use `font_size` 24 or more for any text (48+ for titles, 32+ for body). Check the effective size after `.scale()`. Drafts print a `layout [...]` warning for every line that breaks these rules; fix them all before narrating.

```bash
make draft video=<topic>
```

This renders a silent 480p draft at estimated timings.

🔍 **Look at the frames before going further.** Make contact sheets and view them:

```bash
make sheet video=<topic>
```

It samples the newest render every 5 s (`every=2` for short videos) into 3×3 sheets in `videos/<topic>/out/sheets/`, and prints the duration and audio track. Check for overlapping text, labels running off screen, unreadable sizes, and empty frames. Fix and re-draft until it's clean, with no `layout` warnings.

```bash
make narrate video=<topic>
make render video=<topic>
```

`make narrate` generates the voice for every line, trims leaks, and verifies with Whisper. 🔍 It must end with `[]` (no failed lines). If a line fails, reword it (usually an unusual word or symbol) and rerun; only failed or changed lines regenerate. `make render` then produces the final 1080p video.

🔍 Run `make sheet video=<topic>` on the final render too, and confirm the duration and the audio track it prints.

**Fixing individual lines.** The same text always produces the same audio (a fixed seed), so regenerating alone changes nothing.
- **Bad take** (odd emphasis, glitch): `make redo video=<topic> match="<phrase from the line>"` gives only those lines a new take with a new seed, verifies them, and you re-render.
- **Mispronounced word:** reword it, or spell it phonetically, then `make narrate`.
- **Regenerate everything:** `make narrate video=<topic> fresh=1`.
- Kokoro is deterministic: reword instead of redoing.

### 2b. Remotion style

Needs Node.js 20.19+. Narration comes first here, because the scenes are timed from the real audio.

```bash
make new name=<topic> style=remotion
```

This creates `videos/<topic>/`: a Remotion project plus `script.md` (same format as the voice-over style below).

1. Write `script.md`, then run `make voiceover video=<topic>`. 🔍 It must verify cleanly. It copies `voiceover.wav`, `timeline.json` and `captions.json` into `public/`.
2. Build scenes in `src/scenes.tsx`. Each narration line is a `<Sequence>`; the `scenes` list maps a phrase from the line to a component (`{match: "softmax", component: Softmax}`), and unmatched lines get the default word-by-word title. Inside a scene, `line.words` times are relative to the scene, and `cue(line, "word", fps)` gives the frame a word is spoken on.
3. Set `showCaptions: true` in `src/Root.tsx` for word-highlighted captions.
4. Follow the Remotion rules: animate only with `useCurrentFrame()` and `interpolate()` (never CSS transitions); at 1920×1080 keep text at least 100 px from the edges, headlines 84 px or larger and body text 56 px or larger. If the `remotion-best-practices` skill is installed (`npx skills add remotion-dev/skills`), use it.
5. `make studio video=<topic>` opens a live preview for the user (run it in the background). `make draft video=<topic>` renders a quarter-size draft; 🔍 `make sheet video=<topic>` and look.
6. `make render video=<topic>` writes `videos/<topic>/out/<topic>.mp4`. 🔍 Sheet it again.

Rewording a line changes the timeline: rerun `make voiceover`, and the scenes re-time automatically.

### 2c. Voice-over style

```bash
make new name=<topic> style=voiceover
```

Write `videos/<topic>/script.md`: one paragraph per line, `# headings` and `<!-- comments -->` aren't spoken, and `[pause 1.5]` adds silence. Then:

```bash
make voiceover video=<topic>
```

🔍 This must verify cleanly too. It writes `videos/<topic>/out/voiceover.wav`, `timeline.json` (start and end of each line, plus a `words` list with each word's start and end), `subtitles.srt` (one cue per line), and `captions.json` (word-level, in Remotion's `Caption` format). Use the timeline to time slides or cuts in whatever tool makes the visuals.

### 3. Hand over

Tell the user the output path, the duration, and anything you weren't sure about. **Don't open or play files unless asked.**

## Voice model operations (GPU host)

- Recording: `make session name=NN_name` creates `voice_kit/sessions/NN_name/`, `make record session=NN_name take=<id>` records a take, and `make voice-process` turns all sessions into `voice_kit/clips/`.
- Retraining is versioned: `make train version=vK` syncs clips and starts `train.sh` on the GPU host in the background; `make train-status version=vK` shows progress and checkpoints.
- Evaluate with `make train-eval version=vK ckpts="..."`: it runs `export_trained.py` then `eval_ckpts.py` and copies samples to `voice_kit/generated/eval/`. Never evaluate or use a raw F5 checkpoint without exporting it first; raw checkpoints load barely-changed EMA weights.
- The owner chooses voices by ear. Shortlist with scores (`make train-eval`, `score_dir.py`, `verify.py`), then play samples on request.
- Set up or update the GPU host with `make deploy-gpu`. Don't use `pgrep -f <name>` inside `ssh '...'`, because it matches its own command line.

## Rules

- **uv only:** `uv add`, `uv run`. Never pip, the system Python, or `uv pip install`.
- Use `make` targets (`make help`). Run `make check` after code changes.
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, or `CLAUDE.local.md`. `.gitignore` covers them; don't override it.
- **Voices:** only clone voices with the owner's consent. Never imitate a real person. For published or monetised videos, use `EXPLAINER_PUBLISH_VOICE` (`make voiceover ... publish=1`, or `VOICE = VOICE_PUBLISH` in a scene) and check the licence table in `README.md`.
- Long jobs (training, renders) belong in the background. Wait on a command that exits when the job does.
- Keep `explainer/voice.py` and `explainer/words.py` free of Manim imports, because other styles depend on them.
- Remotion is free for individuals and companies of up to 3 people; bigger companies need a paid licence (remotion.dev/docs/license/pricing). Mention this when someone sets up the Remotion style for work.
- Code style: Ruff (`make format`), no code comments; explain in commit messages and docs.

## Where things are

| Need | Look at |
|---|---|
| A worked Manim example | `videos/attention/attention.py` |
| A voice-over example | `videos/hello_voiceover/script.md` |
| The Remotion template | `templates/remotion/` (`src/scenes.tsx` is where scenes go) |
| How styles work, and how to add one | `docs/STYLES.md` |
| Recording and training the owner's voice | `voice_kit/README.md` |
| Internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| Machine-specific notes (if present, never commit) | `CLAUDE.local.md` |
