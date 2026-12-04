# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. `README.md` is the human-facing overview.

## What you can build here

| Style | Output | Use it for |
|---|---|---|
| **Manim** | `.mp4`: animations timed to narration | math, ML, algorithms, anything you can draw |
| **Remotion** | `.mp4`: React scenes timed to narration | kinetic text, UI and product demos, charts, web-style motion |
| **Voice-over** | `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json` | slides, screen recordings, visuals made elsewhere |

The voice comes from `EXPLAINER_VOICE` in `config.env` (Kokoro by default, on the CPU). The commands are the same for every voice.

## Setup check (do this first)

`make setup`, `make models`, then `make check`, which must pass. Manim's `MathTex` needs LaTeX (MacTeX on macOS) and Remotion needs Node.js 20.19+; if one is missing, tell the user rather than working around it.

## Playbook: "Make a video about X"

Work through these steps in order. **Don't skip the quality gates (🔍).**

### 1. Plan the script

- Decide the style (Manim for math and diagrams; Remotion for text-heavy, UI or web-style motion; voice-over for visuals made elsewhere), the length, and the audience.
- Write the narration first: short paragraphs of 1–4 sentences, one idea each, conversational, about 150 words per minute.
- **Spell symbols the way they're spoken:** "W Q", "root d k", "x squared". The voice reads text literally.
- 🔍 Show the user the outline before building visuals, if they're available.

### 2a. Manim style

`make new name=<topic>` creates `videos/<topic>/<topic>.py`, a `NarratedScene` subclass.

- One method per chapter, called from `construct()`, with `self.clear_scene()` between chapters.
- Each narration line is a `vo()` block: animations inside it play during the line, and the block waits for the line to end. `line.cue("word")` lands an animation on a word (`line.cue("word", 2)` for its second occurrence):
  ```python
  with self.vo("Softmax turns these scores into weights.") as line:
      self.play(Write(scores))
      line.cue("weights")
      self.play(TransformMatchingTex(scores, weights))
  ```
- Keep the animation time inside a block shorter than the line (about 2.6 words per second).
- Reuse the helpers in `videos/attention/attention.py` (vectors, matrices, bubbles, token rows).
- `Text(..., disable_ligatures=True)` always, and `MathTex` for math (never Unicode subscripts in `Text`).
- Lay out rows with `VGroup(...).arrange(RIGHT, buff=...)`, never fixed x positions.
- **Layout minimums:** text inside a 0.5-unit safe margin, `font_size` 24+ (titles 48+, body 32+) after `.scale()`. Drafts print a `layout [...]` warning for each violation.

Then:
1. `make draft video=<topic>` renders a silent 480p draft. 🔍 `make sheet video=<topic>` and view the sheets; fix overlaps, off-screen labels, small text, empty frames and every `layout` warning, then re-draft.
2. `make narrate video=<topic>`. 🔍 It must end with `[]` (no failed lines); reword a failed line and rerun.
3. `make render video=<topic>`. 🔍 Sheet it again and confirm the duration and audio track.

### 2b. Remotion style

`make new name=<topic> style=remotion` creates a Remotion project plus `script.md` (voice-over format, below). Narrate first, because scenes are timed from the real audio.

1. Write `script.md`, then `make voiceover video=<topic>`. 🔍 It must verify cleanly. It copies `voiceover.wav`, `timeline.json` and `captions.json` into `public/`; rerun it after rewording a line and scenes re-time automatically.
2. Build scenes in `src/scenes.tsx`: map a phrase to a component (`{match: "softmax", component: Softmax}`); unmatched lines get a word-by-word title. `cue(line, "word", fps)` gives a word's frame.
3. Animate only with `useCurrentFrame()` and `interpolate()`, never CSS transitions. At 1920×1080: 100 px margins, headlines 84 px+, body 56 px+. `showCaptions: true` in `src/Root.tsx` adds word captions.
4. `make studio video=<topic>` is a live preview (run it in the background). `make draft video=<topic>`, then 🔍 `make sheet video=<topic>`.
5. `make render video=<topic>`. 🔍 Sheet it again.

### 2c. Voice-over style

`make new name=<topic> style=voiceover`, then write `videos/<topic>/script.md`: one paragraph per line; `# headings` and `<!-- comments -->` aren't spoken; `[pause 1.5]` adds silence. Then `make voiceover video=<topic>`. 🔍 It must verify cleanly.

It writes `out/voiceover.wav`, `timeline.json` (each line's and word's start and end), `subtitles.srt`, and `captions.json` (Remotion's `Caption` format). Use the timeline to time visuals made elsewhere.

### Fixing individual lines

The same text always produces the same audio, so rerunning changes nothing.
- **Bad take:** `make redo video=<topic> match="<phrase>"` gives those lines a new take.
- **Mispronounced word:** reword it or spell it phonetically, then narrate again.
- **Everything:** add `fresh=1`.
- Kokoro is deterministic: reword instead of redoing.

### 3. Hand over

Tell the user the output path, the duration, and anything you weren't sure about. **Don't open or play files unless asked.**

## Voice model operations (GPU host)

- Recording: `make session name=NN_name` creates `voice_kit/sessions/NN_name/`, `make record session=NN_name take=<id>` records a take, and `make voice-process` turns all sessions into `voice_kit/clips/`.
- Training: `make train version=vK` starts fine-tuning on the GPU host in the background; `make train-status version=vK` shows progress.
- Evaluation: `make train-eval version=vK ckpts="..."` exports, scores, and copies samples to `voice_kit/generated/eval/`. Never use a raw F5 checkpoint without `export_trained.py`; raw checkpoints load barely-changed EMA weights.
- The owner chooses voices by ear: shortlist with scores, then play samples on request.
- `make deploy-gpu` sets up the compute backend (`COMPUTE` in `config.env`; `ssh` when `GPU_HOST` is set), and `make check` reports which one is in use. Don't use `pgrep -f <name>` inside `ssh '...'`; it matches its own command line.

## Rules

- **uv only:** `uv add`, `uv run`. Never pip or the system Python.
- Use `make` targets (`make help`). Run `make check` after code changes.
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, or `CLAUDE.local.md`.
- **Voices:** clone only with the owner's consent; never imitate a real person. For published or monetised videos, use the publish voice (`make voiceover ... publish=1`, or `VOICE = VOICE_PUBLISH` in a Manim scene) and check the licence table in `README.md`.
- Long jobs (training, renders) run in the background; wait on a command that exits when the job does.
- Keep `explainer/voice.py` and `explainer/words.py` free of Manim imports; other styles depend on them.
- Remotion is free for individuals and companies of up to 3 people; mention the paid licence when someone sets it up for work.
- Code style: Ruff (`make format`), no code comments.

## Where things are

| Need | Look at |
|---|---|
| Examples | `videos/attention/attention.py` (Manim), `templates/remotion/` (Remotion), `videos/hello_voiceover/script.md` (voice-over) |
| How styles work, and how to add one | `docs/STYLES.md` |
| Recording and training a voice | `voice_kit/README.md` |
| Internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| Machine-specific notes (never commit) | `CLAUDE.local.md` |
