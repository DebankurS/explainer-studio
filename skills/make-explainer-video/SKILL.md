---
name: make-explainer-video
description: |
  Make a narrated explainer video with explainer-studio: plan a script, build Manim or Remotion visuals or a voice-over track, generate and verify narration, and render. Trigger when the user asks to make, script, narrate, or render an explainer, tutorial, or educational video, or mentions explainer-studio, NarratedScene, `make narrate`, or `make voiceover`.
---

# Make an explainer video

You are working in an [explainer-studio](https://github.com/DebankurS/explainer-studio) checkout (look for `explainer/voice.py` and `AGENTS.md` at the repo root). If you aren't, offer to clone it:

```bash
git clone https://github.com/DebankurS/explainer-studio.git && cd explainer-studio && make setup && make models
```

`make models` downloads the Whisper model (verification) and the Kokoro voice. Kokoro runs locally on the CPU, so no GPU is needed to get started.

## Workflow

Follow `AGENTS.md` → "Playbook". In short:

1. **Script first.** Short paragraphs, one idea each, written for the ear, with symbols spelled out ("W Q", "x squared"). About 150 words per minute.
2. **Choose the style.**
   - Manim (technical topics): `make new name=<topic>`, then fill in `videos/<topic>/<topic>.py` using `with self.vo("…"):` blocks.
   - Remotion (kinetic text, UI, web-style motion; needs Node.js): `make new name=<topic> style=remotion`, write `script.md`, run `make voiceover` first, then build scenes in `src/scenes.tsx`.
   - Voice-over (any visuals): `make new name=<topic> style=voiceover`, then write `videos/<topic>/script.md`.
3. **Draft and look.** Run `make draft video=<topic>`, then `make sheet video=<topic>`, view the sheets, and fix overlaps or off-screen text. In Manim, fix every `layout [...]` warning the draft prints before narrating.
4. **Narrate.** `make narrate video=<topic>` or `make voiceover video=<topic>`. It must finish with `[]` (every line verified by Whisper); reword any failed line and rerun.
5. **Render** (Manim or Remotion): `make render video=<topic>`, then `make sheet video=<topic>` and check the duration and audio it prints.
6. **Hand over** the output path and duration. Don't open or play files unless asked.

## Quality bar

- Every line verified (`[]`) before the final render.
- No overlapping or clipped text in any frame you've looked at.
- Animation time inside each `vo()` block should be shorter than its narration (about 2.6 words per second). To hit a specific word, use `with self.vo(...) as line:` and `line.cue("word")` (Remotion: `cue(line, "word", fps)`).
- Text stays inside the safe area and at `font_size` 24 or more (Remotion at 1080p: 100 px margins, body text 56 px or more).
- Use the publish voice (`publish=1` / `VOICE = VOICE_PUBLISH`) for anything monetised, and check licences in `README.md`.

## Reference

- Worked Manim example: `videos/attention/attention.py`, a 6½-minute explainer on transformer attention.
- Voice-over example: `videos/hello_voiceover/script.md`.
- Styles and extending them: `docs/STYLES.md`. Internals and troubleshooting: `docs/TECH_NOTES.md`.
