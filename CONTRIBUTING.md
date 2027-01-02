# Contributing

Bug reports, ideas, new visual styles and voice engines are all welcome.

## Development setup

[Set up the project](README.md#getting-started) as for making videos, then run every check that CI runs:

```bash
uv run python scripts/dev.py check
```

You don't need a GPU or a voice model for most of the project: `explainer draft <name>` works without narration, and the code for the GPU worker (`voice_kit/narrate.py`, `voice_kit/engines/`) can be linted anywhere. [From script to video](docs/TECH_NOTES.md#from-script-to-video) shows which file does what.

## Conventions

- **Python environments:** uv only (`uv add`, `uv run`). No pip, no `requirements.txt`, and no bare `python3` in scripts. The one exception is `scripts/worker_queue.py`: it runs with the worker's own `python3` (3.8 or later, standard library only), because a worker that only renders Remotion videos has no uv. Versions are pinned: 3.13 for the main project, 3.12 for the GPU engines (`requires-python` in each `pyproject.toml`).
- **Style:** `uv run python scripts/dev.py format` (Ruff, 140 columns). Code is written without comments; explain the why in commit messages and docs.
- **Manim text:** use `Text(..., disable_ligatures=True)`, and `MathTex` for math.
- **Narration:** spell symbols as they're spoken ("W Q", not "W_Q"), and write names as they're written ("vLLM"). How a voice says a name goes into `explainer/pronunciations.json`, never into one script.
- **Never commit** voice recordings, clips, checkpoints, generated audio or video, or `config.env`. `.gitignore` already excludes them; please keep it that way.
- **Documents:** each fact has one home, and other documents link to it.

To add a visual style, see [`docs/STYLES.md`](docs/STYLES.md#adding-a-new-style).

## Adding a voice engine

1. Create a uv project in `gpu/engines/<name>/` (`pyproject.toml` + `uv.lock`). Use the `pytorch-cu132` index pattern from the existing engines.
2. Add `voice_kit/engines/<name>*.py`, which reads a [pending JSON list](docs/TECH_NOTES.md#pendingjson) and writes `<out_dir>/<key>.wav`. Call `save_usage()` from `voice_kit/usage.py` at the end, so that its speed and memory can be compared.
3. Add the engine to `voice_kit/run_pending.sh`, to `ENGINES` in `explainer/voice.py`, and its voice string to `VOICE_STRING` in `explainer/voice_commands.py`.
4. [Compare it](voice_kit/README.md#compare-voices-of-different-engines) with the current voice.
5. Add its licence to the README table.

## Plugin packaging

- **`skills/`** is for people who use explainer-studio. It ships to every agent, through the manifests below and `npx skills`.
- **`.claude/skills/`** is for working on this repo and never ships. Each skill there has `metadata: internal: true` in its frontmatter, which hides it from `npx skills`.

| File | Read by |
|---|---|
| `plugin.json` ([Agent Plugins](https://agent-plugins.org) format) | Codex, GitHub Copilot CLI, Antigravity CLI |
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Claude Code (Copilot CLI also reads the marketplace) |
| `.agents/plugins/marketplace.json` | Codex |
| `gemini-extension.json` | Gemini CLI |
| `assets/icon.png` | plugin directory listings |

`scripts/dev.py check` fails when a skill has the wrong flag.

## Releases

Every night, `.github/workflows/release.yml` releases what was merged since the last version. The titles of the pull requests, as they were when merged, decide the number, and the biggest change counts:

| Title | Version |
|---|---|
| `feat!: remove the old commands` | major: something people use breaks |
| `feat: add vertical videos` | minor: something new |
| `Fix the subtitle timing`, or anything else | patch |

- **Nothing to edit:** the number is written only into the tagged copy, so `gemini-extension.json` always says `0.0.0` on `main`.
- **Claude Code and Codex don't wait for a release:** their manifests have no version, so they update to the newest commit on `main`.
- **To release straight away,** run `gh workflow run release.yml`.
- **If the checks failed on `main`,** nothing is released, and the next night tries again.
- **After 60 days without activity,** GitHub switches the schedule off. Switch it on again under Actions → Release.

## Benchmarking a speed change

Every `explainer narrate` and `explainer render` prints its timings and adds them to `.work/<n>/timings.jsonl` ([format](docs/TECH_NOTES.md#stage-timings)). To measure a change:

1. On the base branch, run the step your change touches two or three times on one video, narration with `--fresh` and renders with `--keep`.
2. Do the same on your branch. The same takes are made again, so the runs are comparable.
3. Compare the records: `tail -n 6 .work/<n>/timings.jsonl | jq -c '{total, stages: [.stages[] | {stage, seconds}]}'`, and quote both in the pull request.

Leave out the first run after a reboot or an `explainer setup --gpu`, because it loads the models from disk.

## Pull requests

- Keep changes focused, and describe what you changed and why.
- Start the title with `feat: ` or `feat!: ` when it fits (see [Releases](#releases)).
- Run `uv run python scripts/dev.py check` before opening a PR. CI runs the same check on each push.
- Re-sync the agent docs by following `.claude/skills/sync-agent-docs/SKILL.md` (`/sync-agent-docs` in Claude Code). The check finds what code can prove, such as a command, file, setting or number that no longer matches. Changed behaviour is yours to find.
- After changing a command or an option, run `uv run python scripts/dev.py docs`, which writes the command tables in the README.
- When you document a new number that people or agents act on, add a line for it to `tests/test_doc_facts.py`.
- For changes to visuals or voice, include a short clip or screenshot if you can.

### The automatic review

Claude reviews every pull request that isn't a draft and posts one comment, which it updates on each push.

- **Serious problems block the merge.** Critical and High findings stop it for everyone, the maintainer included. Medium and Low ones are only reported. A review that failed or didn't finish blocks too, until it is run again.
- **Some files get an extra security check:** `.github/`, `scripts/review/`, `scripts/bots/`, `scripts/dev.py` (the list of checks), `.claude/`, `AGENTS.md`, `CLAUDE.md` and `CONTRIBUTING.md`. Changes to the first four also need the maintainer's approval.
- **If you're not the maintainer,** work from a fork. The review starts by itself, unless there have been many that day. If it passes, the maintainer reads it and decides whether to approve your change.
- **Pull requests from bots aren't reviewed,** so they stay blocked. A person has to make the change in their own pull request.
- **A second comment names lines in the documents** that your change makes wrong, if there are any. Its check, `docs`, is red while one of them is in `AGENTS.md`, `docs/agents/` or `skills/`. It doesn't block the merge. Correct the line, or say why it is fine.
- **If you think a finding is wrong,** say so in the pull request. There is no label or comment that skips the review.

For the maintainer: when the review misses a serious bug, or blocks a merge over a false alarm, add it as a new test case ([`docs/PR_REVIEW.md`](docs/PR_REVIEW.md#testing-the-reviewer)).
