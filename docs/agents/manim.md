# Manim playbook

Follow this after the outline is approved (`AGENTS.md` → "Make a video"). It's done when the final render's sheet passes its 🔍.

## Build

`make new name=<topic> style=manim` creates `.work/<topic>/<topic>.py`, a `NarratedScene` subclass. Reuse the helpers in `examples/attention/attention.py` (vectors, matrices, bubbles, token rows).

- One method per chapter, called from `construct()`, with `self.clear_scene()` between chapters. Start each with `self.chapter("Title")`: the titles become `output/<topic>.chapters.txt`. YouTube needs at least 3 chapters of 10 s or more.
- Each narration line is a `vo()` block: animations inside it play during the line, and the block waits for the line to end. `line.cue("word")` lands an animation on a word (`line.cue("word", 2)` for its second occurrence):
  ```python
  with self.vo("Softmax turns these scores into weights.") as line:
      self.play(Write(scores))
      line.cue("weights")
      self.play(TransformMatchingTex(scores, weights))
  ```
- Keep the animation time inside a block shorter than the line (about 2.6 words per second).
- `Text(..., disable_ligatures=True)` always, and `MathTex` for math (never Unicode subscripts in `Text`).
- **Fonts:** text defaults to the bundled TeX Gyre Heros (a Helvetica clone). For other faces use `SERIF` (TeX Gyre Pagella, a Palatino clone) or `MONO` (JetBrains Mono NL) from `explainer.manim_style`, never a font name: a font that isn't installed is silently replaced, so the video would look different on another machine.
- Lay out rows with `VGroup(...).arrange(RIGHT, buff=...)`, never fixed x positions.
- **Layout minimums:** text inside a 0.5-unit safe margin, `font_size` 24+ (titles 48+, body 32+) after `.scale()`. Drafts print a `layout [...]` warning for each violation.

## Gates

1. `make draft video=<topic>` renders a silent 480p draft. 🔍 `make sheet video=<topic>` and view the sheets; fix overlaps, off-screen labels, small text, empty frames and every `layout` warning, then re-draft.
2. `make narrate video=<topic>`. 🔍 It must end with `[]` (no failed lines); reword a line that still fails and rerun.
3. `make render video=<topic>` writes `output/<topic>.mp4` (add `where=remote` for the GPU host; if `GPU_HOST` is set and the user hasn't said where, ask first; with `COMPUTE=local`, `where=remote` is refused because the GPU host is this machine, so render without it), then deletes `.work/<topic>/`, scene code included. Add `keep=1` if the user may still want changes. 🔍 Sheet it again, confirm the duration and audio track, and fix any `chapters:` warning that matters for where the video will be published.

For published or monetised videos, set `VOICE = VOICE_PUBLISH` in the scene.
