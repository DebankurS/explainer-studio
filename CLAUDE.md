# explainer-studio

A platform for narrated videos (explainers, tutorials, other content) in the owner's own voice. The voice core is independent of visual style; Manim is the first visual style, and a voice-over track (audio, timeline, and subtitles) serves any other style. Read `README.md` first. Styles are covered in `docs/STYLES.md`, voice work in `voice_kit/README.md`, and internals and decisions in `docs/TECH_NOTES.md`. Machine-specific notes, if any, are in `CLAUDE.local.md`.

## Environment

- uv project mode only (`uv add`, `uv run`, `uv sync`). Never use `pip`, the system Python, or `uv pip install`. The repo itself is a package (`explainer/`), installed editable by `uv sync`.
- LaTeX is MacTeX. Prefix render commands with `PATH="/Library/TeX/texbin:$PATH"`.
- `config.env` (git-ignored; template in `config.example.env`) sets `GPU_HOST`, `GPU_DIR`, and the voices.
- Install the Manim skill from `skills-lock.json` and use it for Manim work.

## Making videos

- One folder per video under `videos/`, scaffolded with `make new name=<n> [style=voiceover]`. Manim scenes subclass `explainer.NarratedScene` and use `self.vo(text)` and `self.clear_scene()`; voice-over videos are a `script.md`. Don't copy narration code into video folders.
- Keep `explainer/voice.py` free of Manim imports, because other styles depend on it.
- Use the `Makefile` targets (`make help`). Run `make check` before committing.
- Default voice: `VOICE_MINE` (personal use). Use `VOICE = VOICE_PUBLISH` for anything published.
- Narration timing comes from `vo()` blocks. Change wording, not timings.
- Draft with `-ql`, check the layout with ffmpeg contact sheets, then render at 1080p.
- Generate narration with `make narrate video=<n>` (Manim) or `make voiceover video=<n>` (any style). Both verify every line and must succeed before a final render.
- Spell symbols out in narration ("W Q", "root d k").

## Voice model

- Recording sessions live in `voice_kit/sessions/NN_name/`. `process.py` processes all of them into `voice_kit/clips/`.
- Retraining is versioned (`train.sh vK` on the GPU host). Always run `export_trained.py` before evaluating or using an F5 checkpoint; raw checkpoints load the barely-changed EMA weights.
- The owner chooses voices by ear. Shortlist with scores, then play samples.
- Set up or update the GPU host with `scripts/deploy_gpu.sh`.

## Rules

- Long jobs (training, renders) run in the background. Wait on them with a command that exits when the job exits. Don't use `pgrep -f <name>` inside `ssh '...'`, because it matches its own command line.
- Never commit recordings, clips, checkpoints, generated audio or video, `config.env`, `CLAUDE.local.md`, or `docs/private/`.
- Never clone or imitate a real person's voice without their consent. Only the owner's own voice is used here.
- Check model licences before publishing anything a model produced (see the licence table in `README.md`).

## Text gotchas

- Use `Text(..., disable_ligatures=True)`. Otherwise "fl" and "ff" become single glyphs and break character indexing.
- Use `MathTex` for math; `Text` can't render some Unicode subscripts.
