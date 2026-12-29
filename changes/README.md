# Change notes

Each pull request that changes what people get adds one small file here. The next release collects the files into `CHANGELOG.md` and works out the version from their names. Don't edit the version or the changelog yourself.

| File | Use it for |
|---|---|
| `changes/<short-name>.patch.md` | a fix |
| `changes/<short-name>.minor.md` | something new, or a changed default |
| `changes/<short-name>.major.md` | a change that breaks something people use: say what breaks and what to do |
| `changes/<short-name>.none.md` | a change nobody will notice: give the reason in one line |

Use small letters, digits and hyphens for `<short-name>`, for example `changes/faster-drafts.minor.md`.

## What to write

The text goes into the changelog exactly as you write it. Write for someone who makes videos, not for someone who reads the code: what they'll notice, what was wrong before, and anything they have to do.

```markdown
### Faster drafts
- `explainer draft` renders only the scenes you changed since the last draft (#12). Before, it rendered the whole video each time.
```

- Start with a `###` heading, then bullets. `#` and `##` headings aren't allowed, because they would end the section.
- A `none` file only needs its reason. It never appears in the changelog and never causes a release.

## When you need one

Always, except when a pull request touches only these:

- `tests/`, `.github/`, `.claude/` and `scripts/review/`
- `scripts/dev.py`, `scripts/release.py`, `scripts/check_manifests.py` and `scripts/check_agent_docs.py`
- `README.md`, `CONTRIBUTING.md`, and `docs/` other than `docs/agents/`

CI checks this. To check it yourself against `main`:

```bash
uv run python -S -P scripts/release.py check --base origin/main
```

If you change something that isn't released yet, edit its note instead of adding another. If you undo it, delete its note.
