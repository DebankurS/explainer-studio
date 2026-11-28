# explainer-studio

@AGENTS.md

## Claude Code specifics

- The Manim skill is pinned in `skills-lock.json`; install it and use it for Manim work. The repo's own skill, `skills/make-explainer-video/`, wraps the playbook above.
- Machine-specific notes, if present, are in `CLAUDE.local.md` (git-ignored). Follow them, and never copy them into committed files.

## Voice model operations (GPU host)

- Recording sessions live in `voice_kit/sessions/NN_name/`; `make voice-process` turns all of them into `voice_kit/clips/`.
- Retraining is versioned (`train.sh vK` on the GPU host). Always run `export_trained.py` before evaluating or using an F5 checkpoint; raw checkpoints load barely-changed EMA weights.
- The owner chooses voices by ear. Shortlist with scores (`eval_ckpts.py`, `score_dir.py`, `verify.py`), then play samples on request.
- Set up or update the GPU host with `make deploy-gpu`. Don't use `pgrep -f <name>` inside `ssh '...'`, because it matches its own command line.
