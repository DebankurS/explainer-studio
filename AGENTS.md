# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. `README.md` is the human-facing overview.

## Styles

| Style | Output | Use it for |
|---|---|---|
| **Manim** | `.mp4`: Python animations timed to narration | math, ML, algorithms, diagrams |
| **Remotion** | `.mp4`: React scenes timed to narration | kinetic text, UI and product demos, charts, web-style motion |
| **Voice-over** | `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json` | slides, screen recordings, visuals made elsewhere |

Each style's commands, APIs and authoring rules are in `docs/STYLES.md`. Read the section for your style before building visuals. The voice comes from `EXPLAINER_VOICE` in `config.env` (Kokoro by default, on the CPU); the commands are the same for every voice.

## Setup

`make setup`, `make models`, then `make check`, which must pass. Manim needs LaTeX and Remotion needs Node.js 20.19+; if one is missing, tell the user rather than working around it.

## Playbook: "Make a video about X"

Don't skip the quality gates (🔍).

1. **Plan.** Choose the style, length and audience. Write the narration first: short paragraphs, one idea each, about 150 words per minute, conversational. Spell symbols the way they're spoken ("W Q", "x squared"). 🔍 Show the user the outline if they're around.
2. **Scaffold.** `make new name=<topic> [style=remotion|voiceover]` (Manim is the default).
3. **Narrate and build.**
   - Manim: write the scene with `with self.vo("…") as line:` blocks, using `line.cue("word")` to land animations on words. Narrate after the draft looks right.
   - Remotion and voice-over: write `script.md`, then run `make voiceover video=<topic>` first, because the visuals are timed from the real audio.
   - 🔍 Narration (`make narrate` or `make voiceover`) must end with `[]`, meaning every line passed Whisper verification. Reword failed lines and rerun; only changed lines regenerate.
4. **Draft and look.** `make draft video=<topic>`, then `make sheet video=<topic>`, and view the sheets in `videos/<topic>/out/sheets/`. 🔍 Fix overlapping, clipped, tiny or empty frames, plus any `layout [...]` warnings, until it's clean.
5. **Render.** `make render video=<topic>`. 🔍 Sheet it again and confirm the duration and audio track it prints.
6. **Hand over** the output path, the duration, and anything you weren't sure about. Don't open or play files unless asked.

Fixing lines: the same text always gives the same audio. For a bad take, run `make redo video=<topic> match="<phrase>"`. For a mispronounced word, reword it or spell it phonetically. `fresh=1` regenerates everything. Kokoro is deterministic, so reword rather than redo.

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
- **Voices:** only clone voices with the owner's consent. Never imitate a real person. For published or monetised videos, use the publish voice (`publish=1`, or `VOICE = VOICE_PUBLISH` in a Manim scene) and check the licence table in `README.md`.
- Long jobs (training, renders) belong in the background. Wait on a command that exits when the job does.
- Keep `explainer/voice.py` and `explainer/words.py` free of style-specific imports, because every style depends on them.
- Remotion is free for individuals and companies of up to 3 people; bigger companies need a paid licence. Mention this when someone sets it up for work.
- Code style: Ruff (`make format`), no code comments; explain in commit messages and docs.

## Where things are

| Need | Look at |
|---|---|
| Style commands, APIs, authoring rules; adding a style | `docs/STYLES.md` |
| Examples | `videos/attention/attention.py` (Manim), `videos/hello_voiceover/script.md` (voice-over), `templates/remotion/` (Remotion) |
| Recording and training the owner's voice | `voice_kit/README.md` |
| Internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| Machine-specific notes (if present, never commit) | `CLAUDE.local.md` |
