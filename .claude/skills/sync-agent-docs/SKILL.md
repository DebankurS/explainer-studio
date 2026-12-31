---
name: sync-agent-docs
description: Re-sync AGENTS.md, docs/agents/ and the skills in skills/ with the code. Use before opening or updating a pull request, when reviewing one, or after changing a command, flag, default, template, file format or API.
metadata:
  internal: true
---

# Sync the agent docs

The agent docs are `AGENTS.md` (`CLAUDE.md` is a symlink to it), `docs/agents/*.md` and `skills/*/SKILL.md`. `scripts/dev.py check` already catches what code can prove:

- `scripts/check_agent_docs.py`: old `make` commands, dead `explainer` commands and options, paths, scene methods, links to headings, names of files, constants and functions that no longer exist, settings that no document describes, and guides missing from the README. It doesn't notice a path whose first folder isn't in the repo, such as one in a folder that was deleted, or a name inside a code block.
- `scripts/doc_tables.py`: the command tables in `README.md`. `uv run python scripts/dev.py docs` writes them from the commands.
- `tests/test_doc_facts.py`: the numbers and defaults in its list.

This pass catches the drift a script can't see: changed behaviour, and numbers that aren't in the list.

Pick the mode first:

| Situation | Mode |
|---|---|
| Your own branch, before opening or updating a PR | **Fix**: edit the docs, then commit them with the change |
| Someone else's PR | **Review**: change no files; report findings as one PR comment |

1. **List what changed.** Read the diff against the base branch (`git diff origin/main...HEAD`, or the PR's base), plus uncommitted changes in fix mode. Done when you have every changed behaviour: commands, flags, defaults, thresholds, templates, file formats, scene or Remotion APIs, new styles or workflows.
2. **Trace each change into the docs.** Grep the agent docs for the behaviour and its old wording. Done when each changed behaviour has a matching doc line (fixed, or flagged in review mode) or a stated reason it needs none.
   - Numbers the docs quote (narration pace, layout margins, font and pixel sizes, the Node.js version) match their source in code. One that people or agents act on has a line in `tests/test_doc_facts.py`; delete one that nobody acts on.
   - A changed command, option or help text: run `uv run python scripts/dev.py docs`, and check the text around the tables.
   - A new style or workflow gets its own playbook in `docs/agents/` and one pointer in `AGENTS.md`.
   - The human-facing copies (`README.md`, `docs/STYLES.md`, `voice_kit/README.md`) match too.
3. **Keep the shape.** Apply to every line the PR adds or touches in the agent docs:
   - `AGENTS.md` holds only what every task needs; what one path needs lives in that path's playbook.
   - Each instruction lives in one file, and other files point to it. The skill points to `AGENTS.md` and restates nothing.
   - A line that repeats a one-command lookup (`explainer --help`, `config.env`) or something the agent does by default gets deleted.
4. **Verify and report.**
   - Fix mode: `uv run python scripts/dev.py check` passes. Tell the user each doc you changed, with the behaviour behind it.
   - Review mode: `python3 scripts/check_agent_docs.py` passes or its failures are in your comment. Write one comment listing each stale line as `file:line`, what changed in the code, and the replacement text. Post it with `gh pr comment`. When nothing is stale, post nothing. Either way, end with a one-line verdict: in sync, or how many lines are stale.
