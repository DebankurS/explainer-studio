# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. `README.md` is the human-facing overview. This file holds what every task needs and points to a playbook for each kind of task.

## Setup check (do this first)

If `AGENTS.local.md` exists (machine-specific notes, git-ignored), read it first and follow it; never copy it into committed files. Then `make setup`, `make models`, and `make check`, which must pass. Manim's `MathTex` needs LaTeX (MacTeX on macOS, TeX Live on Linux; on Windows, TeX Live inside WSL2, not a Windows TeX install) and Remotion needs Node.js 20.19+; if one is missing, tell the user rather than working around it.

## Make a video about X

Work through these steps in order. Each 🔍 is a quality gate: a step is done only when its gate passes.

1. **Plan the script.**
   - **Style:** use the one the user named. Otherwise ask them to choose from the table in step 2, with a one-line recommendation for their topic; never pick silently.
   - Decide the length, the audience and the format (landscape unless the user asks for vertical).
   - Write the narration first: short paragraphs of 1–4 sentences, one idea each, conversational, about 150 words per minute.
   - **Spell symbols the way they're spoken:** "W Q", "root d k", "x squared". The voice reads text literally.
   - **Write names as they're written** ("vLLM", "KV", "GPU"), not letter by letter: spaced letters sound choppy.
   - **Pronunciations are your job, not the user's,** and happen while you write the script: the user often runs narration and rendering alone, with no agent. `explainer/pronunciations.json` respells names for the voice only; subtitles and captions keep the real spelling. Once the script is written, run `make names video=<topic>` (narrates nothing). It lists acronyms and mixed-case names with no entry; it can't see names that look like ordinary words (Ollama, Mixtral, Triton), so also check the script for product and project names yourself. For each, add the name itself if voices read it fine as written ("GPU": "GPU"), or a spoken form from what you know of how people say it ("Ollama": "oh lah muh"). Voices differ, so an entry can instead map voice engines to forms, with `*` for the rest: `"vLLM": {"*": "vLLM", "chatterbox": "vee el el em"}`. Respell only for the engine that misreads the name. Whisper can't confirm names it doesn't know, so verification won't catch a wrong guess for those. Ask the user only about names you can't know (an internal project, a brand-new library). Entries apply to every video. If a name is still missing, `make narrate` stops before generating anything.
   - 🔍 Show the user the outline before building visuals, if they're available.
2. **Build it.** Read the style's playbook before writing any code, then follow it through its last 🔍.

   | Style | Output | Use it for | Playbook |
   |---|---|---|---|
   | **Manim** | `.mp4`: animations timed to narration | math, ML, algorithms, anything you can draw | [`docs/agents/manim.md`](docs/agents/manim.md) |
   | **Remotion** | `.mp4`: React scenes timed to narration | kinetic text, UI and product demos, charts, web-style motion | [`docs/agents/remotion.md`](docs/agents/remotion.md) |
   | **Voice-over** | `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json` | slides, screen recordings, visuals made elsewhere | [`docs/agents/voiceover.md`](docs/agents/voiceover.md) |

3. **Fix individual lines.** The same text always produces the same audio, so rerunning changes nothing. Fixes need the working files in `.work/<topic>/`, which a successful final render deletes unless it had `keep=1`.
   - **Bad take:** `make redo video=<topic> match="<phrase>"` gives those lines a new take.
   - **Mispronounced word:** change or add its entry in `explainer/pronunciations.json` (try a different spoken form, e.g. split a compound: "paged attention"), then narrate again. Only lines containing the word are regenerated, and every later video gets the fix.
   - **Everything:** add `fresh=1`.
   - Kokoro (the default voice) is deterministic: reword instead of redoing.
4. **Hand over.** Tell the user the output path (`output/<topic>.mp4`, `output/<topic>.vertical.mp4` and so on, or `output/<topic>/` for a voice-over), the files that came with it (`.chapters.txt`, `.transcript.txt` and `.srt` next to an mp4), the duration, whether `.work/<topic>/` was kept, and anything you weren't sure about. Open or play files only when asked.

## Voice model work (GPU host)

Recording, training, evaluating or deploying a voice: read [`docs/agents/voice-model.md`](docs/agents/voice-model.md) first.

## Rules

- **uv only:** `uv add`, `uv run`. Never pip or the system Python.
- Use `make` targets (`make help`). Run `make check` after code changes.
- Before opening or updating a PR, and after any change to a command, flag, default, template, file format or API, re-sync the agent docs by following [`.claude/skills/sync-agent-docs/SKILL.md`](.claude/skills/sync-agent-docs/SKILL.md) (`/sync-agent-docs` in Claude Code).
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, `AGENTS.local.md` or `CLAUDE.local.md`.
- **Releases:** a PR with user-facing changes adds its `CHANGELOG.md` entries and runs `make bump part=patch|minor` before merging; merging releases it.
- Before anything leaves the machine (commit, push, PR, issue, comment), check it for private details by following [`.claude/skills/privacy-check/SKILL.md`](.claude/skills/privacy-check/SKILL.md) (`/privacy-check` in Claude Code).
- **Voices:** clone only with the owner's consent; never imitate a real person. For published or monetised videos, use the publish voice and check the licence table in `README.md`.
- **Long jobs** (`make deploy-gpu`, `make finish`, training): offer the user one command to run in their own terminal (in Claude Code, `! <command>`) and wait for them to say it finished; then read its log once. Don't poll. If they'd rather you ran it, run it in the background and wait on a command that exits when the job does.
- Keep `explainer/voice.py` and `explainer/words.py` free of Manim imports; other styles depend on them.
- Code style: Ruff (`make format`), no code comments.

## Where things are

| Need | Look at |
|---|---|
| How styles work, output formats, where files go (`.work/<name>/` while you make a video, `output/` for results), adding a style | `docs/STYLES.md` |
| Internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| Skills that wrap these playbooks | `skills/make-explainer-video/` (videos), `skills/record-voice-session/` (voice recording) |
| Machine-specific notes, if present | `AGENTS.local.md` (for Claude Code, make `CLAUDE.local.md` a symlink to it: `ln -s AGENTS.local.md CLAUDE.local.md`) |
