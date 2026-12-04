---
name: sync-agent-docs
description: Re-sync AGENTS.md, docs/agents/ and the make-explainer-video skill with the code after a change.
disable-model-invocation: true
---

# Sync the agent docs

The agent docs are `AGENTS.md`, `CLAUDE.md`, `docs/agents/*.md` and `skills/*/SKILL.md`. `make check` already catches dead make targets, arguments, paths and scene methods. This pass catches the drift a script can't see: changed behaviour, defaults and numbers.

1. **List what changed.** Read `git diff main...HEAD` plus uncommitted changes, or the range the user names. Done when you have every changed behaviour: commands, flags, defaults, thresholds, templates, file formats, scene or Remotion APIs, new styles or workflows.
2. **Trace each change into the docs.** Grep the agent docs for the behaviour and its old wording, and update every line that no longer matches. Done when each changed behaviour has an updated line or a stated reason it needs none.
   - Numbers the docs quote (2.6 words per second, the 0.5-unit margin, font and pixel sizes, the Node.js version) match their source in code.
   - A new style or workflow gets its own playbook in `docs/agents/` and one pointer in `AGENTS.md`.
   - The human-facing copies (`README.md`, `docs/STYLES.md`, `voice_kit/README.md`) match too.
3. **Keep the shape.** Apply to every line you add or touch:
   - `AGENTS.md` holds only what every task needs; what one path needs lives in that path's playbook.
   - Each instruction lives in one file, and other files point to it. The skill points to `AGENTS.md` and restates nothing.
   - A line that repeats a one-command lookup (`make help`, `config.env`) or something the agent does by default gets deleted.
4. **Verify.** `make check` passes. Report each doc you changed with the behaviour behind it, and anything you left alone on purpose.
