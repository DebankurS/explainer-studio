# Contributing

Thanks for your interest! Bug reports, ideas, new visual styles, and voice-engine integrations are all welcome.

## Development setup

```bash
uv run explainer setup
uv run python scripts/dev.py check
```

The first installs the Python packages, downloads the models and creates `config.env`. It also lists the tools you still have to install yourself, such as ffmpeg. The second runs lint, a format check, an import test, the unit tests in `tests/`, and shell script checks (syntax and ShellCheck); CI runs the same thing. The tests run in up to four processes at once.

You don't need a GPU or a voice model to work on most of the project:
- `explainer draft <name>` renders silently, at estimated line lengths (copy `examples/attention` into `.work/` for a first try).
- The `explainer` package, templates, and scripts can all be developed locally.
- GPU-host code (`voice_kit/narrate.py`, `voice_kit/engines/`) needs an NVIDIA GPU to run, but not to lint.

## Conventions

- **Python environments:** uv only (`uv add`, `uv run`). No pip, no `requirements.txt`, and no bare `python3` in scripts. Versions are pinned: 3.13 for the main project, 3.12 for the GPU engines (`requires-python` in each `pyproject.toml`).
- **Style:** `uv run python scripts/dev.py format` (Ruff, 140 columns). Code is written without comments; explain the why in commit messages and docs.
- **Manim text:** use `Text(..., disable_ligatures=True)`, and `MathTex` for math.
- **Narration:** spell symbols as they're spoken ("W Q", not "W_Q"), and write names as they're written ("vLLM"). Pronunciations live in `explainer/pronunciations.json`, which agents maintain as part of making a video (see `AGENTS.md`); don't respell a name in one script.
- **Never commit** voice recordings, clips, checkpoints, generated audio or video, or `config.env`. `.gitignore` already excludes them; please keep it that way.

## Adding a visual style

See [`docs/STYLES.md`](docs/STYLES.md#adding-a-new-style). In short: use `explainer.voice.tts()` for per-line audio, add a template under `templates/<style>/`, add it to `STYLES` and `write_files()` in `explainer/new.py`, and document it.

## Adding a voice engine

1. Create a uv project in `gpu/engines/<name>/` (`pyproject.toml` + `uv.lock`). Use the `pytorch-cu132` index pattern from the existing engines.
2. Add `voice_kit/engines/<name>*.py`, which reads a pending JSON list of `{key, text, ref, ...}` and writes `<out_dir>/<key>.wav`. Call `save_usage()` from `voice_kit/usage.py` at the end, so that its speed and memory can be compared.
3. Add the engine to `voice_kit/run_pending.sh` and to `ENGINES` in `explainer/voice.py`.
4. Compare it with the current voice (`explainer voice eval --voices ...`, once its voice string is in `VOICE_STRING` in `explainer/app.py`). See `voice_kit/README.md`.
5. Add its licence to the README table.

## Plugin packaging

There are two kinds of skill:

| Folder | Kind | Shipped |
|---|---|---|
| `skills/` | published: for people using explainer-studio | to every agent, through the manifests below and `npx skills` |
| `.claude/skills/` | maintainer: for working on this repo (`sync-agent-docs`, `privacy-check`) | never. Each has `metadata: internal: true` in its frontmatter, which hides it from `npx skills` (it scans `.claude/skills/` too) unless `INSTALL_INTERNAL_SKILLS=1` is set. |

`scripts/dev.py check` fails when a maintainer skill lacks the flag or a published skill has it.

The skills in `skills/` ship to each agent through its own manifest:

| File | Read by |
|---|---|
| `plugin.json` ([Agent Plugins](https://agent-plugins.org) format) | Codex, GitHub Copilot CLI, Antigravity CLI |
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Claude Code (Copilot CLI also reads the marketplace) |
| `.agents/plugins/marketplace.json` | Codex |
| `gemini-extension.json` | Gemini CLI |
| `assets/icon.png` | plugin directory listings |

`scripts/dev.py check` fails when these versions, or the newest heading in `CHANGELOG.md`, differ.

## Releases

Pull requests don't change the version or `CHANGELOG.md`. Instead, a pull request that changes what people get adds a note to `changes/`, whose name says how big the change is. [`changes/README.md`](changes/README.md) shows how to write one and when you need it. CI fails if it is missing.

When there is something worth releasing, the maintainer runs:

```bash
uv run python -S -P scripts/dev.py release --dry-run
uv run python -S -P scripts/dev.py release
```

The first shows the new version and its changelog text, and changes nothing. The second opens a pull request that sets the version in all four files, adds the changelog section and removes the used notes. It needs the GitHub CLI (`gh`), signed in as the maintainer, and leaves your own branch and files alone.

- **It merges by itself** when its checks pass. If something else merges first, press "Update branch" on its page. Notes that arrive in the meantime wait for the next release.
- **After the merge,** CI tags `vX.Y.Z` and creates a GitHub release with the changelog text. The Gemini extension gallery indexes tagged repos, and Claude Code and Codex fetch updates when the version changes, so release soon after a change people should get.
- **The biggest change decides the number.** From 0.22.3, a `patch` note gives 0.22.4, and a `minor` or `major` one gives 0.23.0. From 1.0.0 on, a `major` note raises the first number.
- **Version 1.0.0** is a decision: `uv run python -S -P scripts/dev.py release 1.0.0`.
- **To correct the text of a release,** close its pull request, delete its branch, correct the note in a pull request of its own, and run the command again.

## Benchmarking a speed change

Every `explainer narrate` and `explainer render` prints a per-stage timing line and appends a record to `.work/<n>/timings.jsonl` (format in `docs/TECH_NOTES.md`). To measure a change, pick a video, keep its working files (`--keep`), and time the stages your change touches on both branches:

1. On the base branch, run the step with `--fresh` (for narration) so every line is generated, two or three times. Kokoro is deterministic, and a GPU engine with the same takes regenerates the same lines, so runs are comparable.
2. Switch to your branch and run it the same way.
3. Compare the records: `tail -n 6 .work/<n>/timings.jsonl | jq -c '{total, stages: [.stages[] | {stage, seconds}]}'`.

Quote the before and after stage times in the PR. The first run after a reboot or an `explainer setup --gpu` loads models from disk, so drop it or warm up first.

## Pull requests

- Keep changes focused, and describe what you changed and why.
- If you change what people get, add a note to `changes/` (see [Releases](#releases)).
- Run `uv run python scripts/dev.py check` before opening a PR, and re-sync the agent docs (`/sync-agent-docs` in Claude Code, or follow `.claude/skills/sync-agent-docs/SKILL.md`). Every PR runs the same check in CI, and Claude comments on any agent doc the change made stale. That review runs on every push to the PR (a newer push cancels a review still running); add the `recheck-docs` label to run it again without pushing (the label is removed once the review finishes).
- For changes to visuals or voice, include a short clip or screenshot if you can.

### The automatic review

Claude reviews every pull request that isn't a draft and posts one comment, which it updates on each push.

- **Serious problems block the merge.** Critical and High findings stop it for everyone, the maintainer included. Medium and Low ones are only reported. A review that failed or didn't finish blocks too, until it is run again.
- **Some files get an extra security check:** `.github/`, `scripts/review/`, `scripts/dev.py` (the list of checks), `scripts/release.py` (which makes releases with the maintainer's login), `.claude/`, `AGENTS.md`, `CLAUDE.md` and `CONTRIBUTING.md`. Changes to the first four also need the maintainer's approval.
- **If you're not the maintainer,** work from a fork. The review starts by itself, unless there have been many that day. If it passes, the maintainer reads it and decides whether to approve your change.
- **Pull requests from bots aren't reviewed,** so they stay blocked. A person has to make the change in their own pull request.
- **If you think a finding is wrong,** say so in the pull request. There is no label or comment that skips the review.

For the maintainer: when the review misses a serious bug, or blocks a merge over a false alarm, add it as a new test case ([`docs/PR_REVIEW.md`](docs/PR_REVIEW.md#testing-the-reviewer)).
