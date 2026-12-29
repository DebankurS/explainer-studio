# Contributing

Bug reports, ideas, new visual styles and voice engines are all welcome.

## Development setup

[Set up the project](README.md#getting-started) as for making videos, then run every check that CI runs:

```bash
uv run python scripts/dev.py check
```

You don't need a GPU or a voice model for most of the project: `explainer draft <name>` works without narration, and the code for the GPU worker (`voice_kit/narrate.py`, `voice_kit/engines/`) can be linted anywhere. [From script to video](docs/TECH_NOTES.md#from-script-to-video) shows which file does what.

## Conventions

- **Python environments:** uv only (`uv add`, `uv run`). No pip, no `requirements.txt`, and no bare `python3` in scripts. Versions are pinned: 3.13 for the main project, 3.12 for the GPU engines (`requires-python` in each `pyproject.toml`).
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

`scripts/dev.py check` fails when a skill has the wrong flag, or when these versions, or the newest heading in `CHANGELOG.md`, differ.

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

Every `explainer narrate` and `explainer render` prints its timings and adds them to `.work/<n>/timings.jsonl` ([format](docs/TECH_NOTES.md#stage-timings)). To measure a change:

1. On the base branch, run the step your change touches two or three times on one video, narration with `--fresh` and renders with `--keep`.
2. Do the same on your branch. The same takes are made again, so the runs are comparable.
3. Compare the records: `tail -n 6 .work/<n>/timings.jsonl | jq -c '{total, stages: [.stages[] | {stage, seconds}]}'`, and quote both in the pull request.

Leave out the first run after a reboot or an `explainer setup --gpu`, because it loads the models from disk.

## Pull requests

- Keep changes focused, and describe what you changed and why.
- If you change what people get, add a note to `changes/` (see [Releases](#releases)).
- Run `uv run python scripts/dev.py check` before opening a PR, and re-sync the agent docs by following `.claude/skills/sync-agent-docs/SKILL.md` (`/sync-agent-docs` in Claude Code). On each push, CI runs the same check, and Claude comments on agent docs that went stale; the `recheck-docs` label runs that review again.
- For changes to visuals or voice, include a short clip or screenshot if you can.

### The automatic review

Claude reviews every pull request that isn't a draft and posts one comment, which it updates on each push.

- **Serious problems block the merge.** Critical and High findings stop it for everyone, the maintainer included. Medium and Low ones are only reported. A review that failed or didn't finish blocks too, until it is run again.
- **Some files get an extra security check:** `.github/`, `scripts/review/`, `scripts/dev.py` (the list of checks), `scripts/release.py` (which makes releases with the maintainer's login), `.claude/`, `AGENTS.md`, `CLAUDE.md` and `CONTRIBUTING.md`. Changes to the first four also need the maintainer's approval.
- **If you're not the maintainer,** work from a fork. The review starts by itself, unless there have been many that day. If it passes, the maintainer reads it and decides whether to approve your change.
- **Pull requests from bots aren't reviewed,** so they stay blocked. A person has to make the change in their own pull request.
- **If you think a finding is wrong,** say so in the pull request. There is no label or comment that skips the review.

For the maintainer: when the review misses a serious bug, or blocks a merge over a false alarm, add it as a new test case ([`docs/PR_REVIEW.md`](docs/PR_REVIEW.md#testing-the-reviewer)).
