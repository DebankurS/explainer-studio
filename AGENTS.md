# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. `README.md` is the human-facing overview. This file holds what every task needs and points to a playbook for each kind of task.

## Setup check (do this first)

If `AGENTS.local.md` exists (machine-specific notes, git-ignored), read it first and follow it; never copy it into committed files. Then `make setup`, `make models`, and `make check`, which must pass. Manim's `MathTex` needs LaTeX (MacTeX on macOS, TeX Live on Linux; on Windows, TeX Live inside WSL2, not a Windows TeX install) and Remotion needs Node.js 20.19+; if one is missing, tell the user rather than working around it.

## Make a video about X

Work through these steps in order. Each 🔍 is a quality gate: a step is done only when its gate passes.

1. **Agree on the video.** Follow [`docs/agents/baseline.md`](docs/agents/baseline.md): a conversation, one question per message, about how the video should explain the topic and what the viewer already knows. A style, length or format the user already named is settled. When they hand you a finished script, agree only on how the video should look, save it unchanged as `.work/<topic>/narration.md`, and skip step 2.
   - 🔍 The user has said yes to a plain description of the whole video, and `.work/<topic>/baseline.md` is saved.
2. **Write the script in a subagent,** never in the main thread, including rewrites after feedback. Give it the topic, any source files, and the instruction to follow [`docs/agents/script.md`](docs/agents/script.md); it writes `.work/<topic>/narration.md` and returns an outline. If you can't start subagents, tell the user and ask how to proceed. Rewording a single line later is yours.
   - 🔍 Show the user the outline next to the baseline, in plain words: where each gap and misconception is handled, and what gets only a recap. If they're available, wait for their yes before building visuals.
3. **Build it.** Read the style's playbook before writing any code, then follow it through its last 🔍. `make new` keeps the baseline and turns `narration.md` into `script.md` (Remotion and voice-over); in Manim, put its lines into the scene's `vo()` blocks.

   | Style | Output | Use it for | Playbook |
   |---|---|---|---|
   | **Manim** | `.mp4`: animations timed to narration | math, ML, algorithms, anything you can draw | [`docs/agents/manim.md`](docs/agents/manim.md) |
   | **Remotion** | `.mp4`: React scenes timed to narration | kinetic text, UI and product demos, charts, web-style motion | [`docs/agents/remotion.md`](docs/agents/remotion.md) |
   | **Voice-over** | `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json` | slides, screen recordings, visuals made elsewhere | [`docs/agents/voiceover.md`](docs/agents/voiceover.md) |

   - **Pronunciations are your job, not the user's,** and happen before narrating: the user often runs narration and rendering alone, with no agent. `explainer/pronunciations.json` respells names for the voice only; subtitles and captions keep the real spelling. Once the narration is in the script or scene, run `make names video=<topic>` (narrates nothing). It lists acronyms and mixed-case names with no entry; it can't see names that look like ordinary words (Ollama, Mixtral, Triton), so also check the script for product and project names yourself. For each, add the name itself if voices read it fine as written ("GPU": "GPU"), or a spoken form from what you know of how people say it ("Ollama": "oh lah muh"). Voices differ, so an entry can instead map voice engines to forms, with `*` for the rest: `"vLLM": {"*": "vLLM", "chatterbox": "vee el el em"}`. Respell only for the engine that misreads the name. Whisper can't confirm names it doesn't know, so verification won't catch a wrong guess for those. Ask the user only about names you can't know (an internal project, a brand-new library). Entries apply to every video. If a name is still missing, `make narrate` stops before generating anything.
4. **Fix individual lines.** The same text always produces the same audio, so rerunning changes nothing, unless the voice itself changed (a retrained model, a new reference clip, an updated engine): `make narrate` then makes the affected lines again and says why. Fixes need the working files in `.work/<topic>/`, which a successful final render deletes unless it had `keep=1`.
   - **Bad take:** `make redo video=<topic> match="<phrase>"` gives those lines a new take.
   - **Mispronounced word:** change or add its entry in `explainer/pronunciations.json` (try a different spoken form, e.g. split a compound: "paged attention"), then narrate again. Only lines containing the word are regenerated, and every later video gets the fix.
   - **Everything:** add `fresh=1`.
   - **Line that fails the check:** `make narrate` tries it twice more by itself, then shows the words that differ. Reword it. If only a product or project name differs, the voice may still be saying it wrong, and what was heard doesn't settle that: ask the user before adding the name to `explainer/pronunciations.json` just to get the line through, because a listed name is matched loosely in every video.
   - **Line that may not sound right:** narration finishes and lists lines with the right words but a long pause, an odd pace, a cut-off last word or sound after it. Tell the user which lines and what was measured, so they can listen before the final render. GPU voices already tried new takes; `make redo` gives another. For Kokoro, reword the line or change its punctuation. `make voiceover` and `make finish` keep the working files when they list such lines; once the user is happy, `make voiceover` or `make render` deletes them.
   - Kokoro (the default voice) is deterministic: reword instead of redoing.
5. **Hand over.** Tell the user the output path (`output/<topic>.mp4`, `output/<topic>.vertical.mp4` and so on, or `output/<topic>/` for a voice-over), the files that came with it (`.chapters.txt`, `.transcript.txt` and `.srt` next to an mp4), the duration, whether `.work/<topic>/` was kept, and anything you weren't sure about. Open or play files only when asked.

## Voice model work (GPU host)

Recording, training, evaluating or deploying a voice: read [`docs/agents/voice-model.md`](docs/agents/voice-model.md) first.

## Rules

- **uv only:** `uv add`, `uv run`. Never pip or the system Python.
- Use `make` targets (`make help`). Run `make check` after code changes.
- Before opening or updating a PR, and after any change to a command, flag, default, template, file format or API, re-sync the agent docs by following [`.claude/skills/sync-agent-docs/SKILL.md`](.claude/skills/sync-agent-docs/SKILL.md) (`/sync-agent-docs` in Claude Code).
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, `AGENTS.local.md` or `CLAUDE.local.md`.
- **Releases:** never edit the version or `CHANGELOG.md` in a PR. A PR that changes shipped files adds a note to `changes/` (see [`changes/README.md`](changes/README.md)). Run `uv run python -S -P scripts/dev.py release` only when the maintainer asks for a release.
- Before anything leaves the machine (commit, push, PR, issue, comment), check it for private details and credentials by following [`.claude/skills/privacy-check/SKILL.md`](.claude/skills/privacy-check/SKILL.md) (`/privacy-check` in Claude Code).
- **Merging:** merge a PR only when the maintainer has asked you to for that piece of work, and only one opened under the maintainer's name. Otherwise leave it open and say it's ready. Never approve a waiting review step, post a `merge-gate` status, or switch off or suggest switching off a rule to get past a finding; fix the finding, or tell the maintainer why you think it's wrong.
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
