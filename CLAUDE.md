# explainer-studio

@AGENTS.md

## Claude Code specifics

- Use the style's skill, both pinned in `skills-lock.json` (install with `npx skills install`): `manimce-best-practices` for Manim, `remotion-best-practices` for Remotion. `skills/make-explainer-video/` wraps the playbook above.
- Machine-specific notes, if present, are in `CLAUDE.local.md` (git-ignored). Follow them, and never copy them into committed files.
