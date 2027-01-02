# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, and others) working in **explainer-studio**: a platform that turns a script into a narrated video. `README.md` is the human-facing overview. This file holds what every task needs and points to a playbook for each kind of task.

## Setup check (do this first)

If `AGENTS.local.md` exists (machine-specific notes, git-ignored), read it first and follow it; never copy it into committed files. Then run `uv run explainer setup`. It must say that this computer is ready. It also lists missing tools with the command that installs each one: Manim needs LaTeX (on Windows, TeX Live inside WSL2, not a Windows TeX install) and Remotion needs Node.js. If the style needs a missing one, tell the user rather than working around it. On Linux, the first install compiles Manim's text library; if that fails, the user runs `sudo apt install libcairo2-dev libpango1.0-dev pkg-config build-essential`.

Setup also adds a shortcut, so that `explainer` works on its own. If it isn't found, put `uv run` in front: `uv run explainer draft <topic>`. Every command explains itself with `--help`, ends by naming the next command, and prints its result as one JSON object with `--json`. It exits with 0 for success, 1 for failure and 2 for a command typed wrongly.

## Make a video about X

Work through these steps in order. Each 🔍 is a quality gate: a step is done only when its gate passes. The `Next:` line of a command doesn't know about the gates, so follow the steps here when they ask for more.

1. **Agree on the video.** Follow [`docs/agents/baseline.md`](docs/agents/baseline.md): a conversation, one question per message, about how the video should explain the topic and what the viewer already knows. A style, length or format the user already named is settled. When they hand you a finished script, agree only on how the video should look, save it unchanged as `.work/<topic>/narration.md`, and skip step 2.
   - 🔍 The user has said yes to a plain description of the whole video, and `.work/<topic>/baseline.md` is saved.
2. **Write the script in a subagent,** never in the main thread, including rewrites after feedback. Give it the topic, any source files, and the instruction to follow [`docs/agents/script.md`](docs/agents/script.md); it writes `.work/<topic>/narration.md` and returns an outline. If you can't start subagents, tell the user and ask how to proceed. Rewording a single line later is yours.
   - 🔍 Show the user the outline next to the baseline, in plain words: where each gap and misconception is handled, and what gets only a recap. If they're available, wait for their yes before building visuals.
3. **Start it.** `explainer new <topic> --style <style>`, with `--vertical` for a phone held upright; the video remembers its shape, and its result is `output/<topic>.vertical.mp4`. It keeps the baseline.

   | Style | You get | Use it for | How to build it |
   |---|---|---|---|
   | `manim` | `output/<topic>.mp4` | math, ML, algorithms, anything you can draw | [`docs/agents/manim.md`](docs/agents/manim.md) |
   | `remotion` | `output/<topic>.mp4` | kinetic text, UI and product demos, charts, web-style motion | [`docs/agents/remotion.md`](docs/agents/remotion.md) |
   | `voiceover` | `output/<topic>/`: the sound, its timeline and subtitles | slides, screen recordings, visuals made elsewhere | [`docs/agents/voiceover.md`](docs/agents/voiceover.md) |

4. **Build it.** Read the style's playbook before writing any code. In Manim, put the lines of `narration.md` into the scene's `vo()` blocks. In Remotion and voice-over, `narration.md` has become `script.md`.
5. **Check the names,** before narrating. Pronunciations are your job, not the user's: the user often runs `explainer finish` alone, with no agent. `explainer/pronunciations.json` respells names for the voice only; subtitles and captions keep the real spelling.
   - `explainer narrate <topic> --names-only` lists acronyms and mixed-case names with no entry. It can't see names that look like ordinary words (Ollama, Mixtral, Triton), so also check the script for product and project names yourself. For a Manim video, `--remote` reads the scene on the GPU worker; ask as for `render --remote`.
   - For each, add the name itself if voices read it fine as written ("GPU": "GPU"), or a spoken form from what you know of how people say it ("Ollama": "oh lah muh"). Voices differ, so an entry can instead map voice engines to forms, with `*` for the rest: `"vLLM": {"*": "vLLM", "chatterbox": "vee el el em"}`. Respell only for the engine that misreads the name.
   - Whisper can't confirm names it doesn't know, so the check of the audio won't catch a wrong guess for those. Ask the user only about names you can't know (an internal project, a brand-new library). Entries apply to every video. If a name is still missing, `explainer narrate` stops before generating anything.
6. **Draft it** (not for a voice-over, which has no pictures). `explainer draft <topic>` makes a small preview. It works before you narrate: a line without audio is silent, with an estimated length. `--remote` draws it on the GPU worker; ask as for `render --remote`.
   - 🔍 Run `explainer sheet <topic>` and view the pictures it makes. Fix overlaps, off-screen labels, small text and empty frames (a blank moment between two chapters is fine).
   - After a fix, draft only the lines you changed: `explainer draft <topic> --lines 12-15`. Line numbers are the `index` values in `timeline.json`, in `.work/<topic>/` (Manim) or `.work/<topic>/public/` (Remotion). Finish with a full draft.
7. **Narrate it.** `explainer narrate <topic>` speaks and checks every line. Add `--publish` once for published or monetised work; the video remembers the voice. `--remote` makes the audio on the GPU worker, also with Kokoro, and runs a Manim scene there to read its lines; ask as for `render --remote`.
   - 🔍 It says that the video is narrated, or that all narration was already done. If not, see "Fix individual lines" below. Then draft and sheet once more, because the real lengths move the pictures.
8. **Render it.** `explainer render <topic>` writes the result to `output/`, or to the folder in it that already has the video, then deletes `.work/<topic>/`, with everything you wrote for the video. Add `--keep` if the user may still want changes.
   - `--4k` makes it larger. `--vertical` or `--landscape` gives another shape than the saved one. For several results of one video, use `--keep` on every render but the last. `--remote` renders on the GPU worker; if `GPU_HOST` is set in `config.env` and the user hasn't said where, ask first. With `EXPLAINER_REMOTE=yes` there, every command that can use the worker already does: don't ask, and don't add `--remote`. `draft --live` and rendering a voice-over still run here. A voice-over has no pictures, so it refuses these four options.
   - A line that you added or changed and didn't narrate stops the render, which names it. Narrate again, then render.
   - 🔍 Run `explainer sheet <topic>` again, confirm the duration and the audio track, and fix any `chapters:` warning that matters for where the video will be published. For a voice-over, confirm the duration and the files.
9. **Hand over.** Tell the user the output path, the files that came with it (`.chapters.txt`, `.transcript.txt` and `.srt` next to an mp4), the duration, whether `.work/<topic>/` was kept, and anything you weren't sure about. Open or play files only when asked. To watch it in the browser, the user can run `explainer play <topic>` in a terminal of their own: it runs until Ctrl+C, so don't wait for it. For a series, `explainer move <topic> <topic> --to <folder>` makes a playlist, and `--to <folder>/<part>` a part of one; do it only when the user wants it.

`explainer finish <topic>` does steps 7 and 8 in one go, and takes several videos: `explainer finish <topic> <topic>`. It leaves out the look at the pictures after narrating, so add `--keep` unless you have already done that; otherwise nothing is left to fix. `--remote` narrates and renders on the GPU worker, which then needs `explainer setup --gpu`. It refuses `--4k`, `--vertical` and `--landscape` when a voice-over is among them, so finish voice-overs separately. When lines may not sound right, it makes the result, lists them and keeps `.work/<topic>/`, every time, until you run `explainer render <topic>` on its own.

### Fix individual lines

The same text always produces the same audio, so rerunning changes nothing, unless the voice itself changed (a retrained model, a new reference clip, an updated engine): `explainer narrate` then makes the affected lines again and says why. Fixes need the working files in `.work/<topic>/`.

- **Bad take:** `explainer redo <topic> "<phrase>"` gives the lines with that phrase a new take. Kokoro, the starter voice, says the same text the same way every time: reword the line instead.
- **Mispronounced word:** change or add its entry in `explainer/pronunciations.json` (try a different spoken form, e.g. split a compound: "paged attention"), then narrate again. Only lines containing the word are regenerated, and every later video gets the fix.
- **Everything:** `explainer narrate <topic> --fresh`.
- **Line that fails the check:** `explainer narrate` tries it twice more by itself, then shows the words that differ. Reword it. If only a product or project name differs, the voice may still be saying it wrong, and what was heard doesn't settle that: ask the user before adding the name to `explainer/pronunciations.json` just to get the line through, because a listed name is matched loosely in every video.
- **Line that may not sound right:** narration finishes and lists lines with the right words but a long pause, an odd pace, a cut-off last word or sound after it. Tell the user which lines and what was measured, so they can listen before the final render. GPU voices already tried new takes; `explainer redo` gives another. For Kokoro, reword the line or change its punctuation. Once the user is happy, run `explainer render <topic>`.

## Voice model work (GPU host)

Recording, training, evaluating or deploying a voice: read [`docs/agents/voice-model.md`](docs/agents/voice-model.md) first.

## Rules

- **uv only:** `uv add`, `uv run`. Never pip or the system Python.
- Use the `explainer` commands (`explainer --help`). Run `uv run python scripts/dev.py check` after code changes; `uv run python scripts/dev.py format` formats the code.
- Before opening or updating a PR, and after any change to a command, flag, default, template, file format or API, re-sync the agent docs by following [`.claude/skills/sync-agent-docs/SKILL.md`](.claude/skills/sync-agent-docs/SKILL.md) (`/sync-agent-docs` in Claude Code).
- **Never commit** recordings, clips, checkpoints, generated audio or video, `config.env`, `AGENTS.local.md` or `CLAUDE.local.md`.
- **Releases** happen by themselves every night. The pull request's title sets the version: start it with `feat: ` for something new, `feat!: ` for something that breaks what people use, and use a plain title for the rest. Never edit a version by hand.
- Before anything leaves the machine (commit, push, PR, issue, comment), check it for private details and credentials by following [`.claude/skills/privacy-check/SKILL.md`](.claude/skills/privacy-check/SKILL.md) (`/privacy-check` in Claude Code). The upkeep bots don't do this check: they see only what is public in this repo, and their code searches each text for credentials before it is posted.
- **Merging:** merge a PR only when the maintainer has asked you to for that piece of work, and only one opened under the maintainer's name. Otherwise leave it open and say it's ready. Never approve a waiting review step, post a `merge-gate` status, or switch off or suggest switching off a rule to get past a finding; fix the finding, or tell the maintainer why you think it's wrong.
- **Voices:** clone only with the owner's consent; never imitate a real person. For published or monetised videos, use the publish voice, and check that it is a Kokoro or Chatterbox voice: a `mine:` voice (F5-TTS) is for non-commercial use only.
- **Long jobs** (`explainer setup --gpu`, `explainer finish`, training): offer the user one command to run in their own terminal (in Claude Code, `! <command>`) and wait for them to say it finished; then read its log once. Don't poll. If they'd rather you ran it, run it in the background and wait on a command that exits when the job does.
- Keep `explainer/voice.py`, `explainer/script.py` and `explainer/words.py` free of Manim imports; other styles depend on them.
- Code style: Ruff, no code comments.

## Where things are

| Need | Look at |
|---|---|
| How styles work, output formats, where files go (`.work/<name>/` while you make a video, `output/` for results), adding a style | `docs/STYLES.md` |
| Which file does which step from script to video, internals, formats, troubleshooting | `docs/TECH_NOTES.md` |
| The automatic pull request review and its tests | `docs/PR_REVIEW.md` |
| The upkeep bots: `/bot` commands, limits, off switches, and the check of the documents in each pull request | `docs/UPKEEP.md` |
| Skills that wrap these playbooks | `skills/make-explainer-video/` (videos), `skills/record-voice-session/` (voice recording) |
| Machine-specific notes, if present | `AGENTS.local.md` (for Claude Code, make `CLAUDE.local.md` a symlink to it: `ln -s AGENTS.local.md CLAUDE.local.md`) |
