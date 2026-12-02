# explainer-studio

@AGENTS.md

## Claude Code specifics

- The Manim skill is pinned in `skills-lock.json`; install it and use it for Manim work. The repo's own skill, `skills/make-explainer-video/`, wraps the playbook above.
- Machine-specific notes, if present, are in `CLAUDE.local.md` (git-ignored). Follow them, and never copy them into committed files.

## Voice model operations (GPU host)

- Recording: `make session name=NN_name` creates `voice_kit/sessions/NN_name/`, `make record session=NN_name take=<id>` records a take, and `make voice-process` turns all sessions into `voice_kit/clips/`.
- Retraining is versioned: `make train version=vK` syncs clips and starts `train.sh` on the GPU host in the background; `make train-status version=vK` shows progress and checkpoints.
- Evaluate with `make train-eval version=vK ckpts="..."`: it runs `export_trained.py` then `eval_ckpts.py` and copies samples to `voice_kit/generated/eval/`. Never evaluate or use a raw F5 checkpoint without exporting it first; raw checkpoints load barely-changed EMA weights.
- The owner chooses voices by ear. Shortlist with scores (`make train-eval`, `score_dir.py`, `verify.py`), then play samples on request.
- Set up or update the GPU host with `make deploy-gpu`. Don't use `pgrep -f <name>` inside `ssh '...'`, because it matches its own command line.
