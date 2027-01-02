# Manim playbook

How to build the scene. The commands and gates are in [`AGENTS.md`](../../AGENTS.md) → "Make a video about X", the same as for every style.

## Build

`explainer new <topic> --style manim` creates `.work/<topic>/<topic>.py`, a `NarratedScene` subclass. Reuse the helpers in `examples/attention/attention.py` (vectors, matrices, bubbles, token rows).

- One method per chapter, called from `construct()`, with `self.clear_scene()` between chapters. Start each with `self.chapter("Title")`: the titles become `output/<topic>.chapters.txt`. YouTube needs at least 3 chapters of 10 s or more.
- Each narration line is a `vo()` block: animations inside it play during the line, and the block waits for the line to end. `line.cue("word")` lands an animation on a word (`line.cue("word", 2)` for its second occurrence):
  ```python
  with self.vo("Softmax turns these scores into weights.") as line:
      self.play(Write(scores))
      line.cue("weights")
      self.play(TransformMatchingTex(scores, weights))
  ```
- **A question to the viewer** (a `<!-- question: … -->` comment in `narration.md`) is `card = self.ask("Where do the weights come from?", ["They are fixed", "From each sentence"])`, after `self.clear_scene()`. It shows the question and lettered options, speaks only the question, then holds 3 s of silence (`think=` changes it). It returns the card, so the part that answers it can mark an option: `self.play(card[2].animate.set_color(GREEN))` is option B.
- Keep the animation time inside a block shorter than the line (about 2.6 words per second).
- `Text(..., disable_ligatures=True)` always, and `MathTex` for math (never Unicode subscripts in `Text`).
- **Fonts:** text defaults to the bundled TeX Gyre Heros (a Helvetica clone). For other faces use `SERIF` (TeX Gyre Pagella, a Palatino clone) or `MONO` (JetBrains Mono NL) from `explainer.manim_style`, never a font name: a font that isn't installed is silently replaced, so the video would look different on another machine.
- Lay out rows with `VGroup(...).arrange(RIGHT, buff=...)`, never fixed x positions.
- **Layout minimums:** text at least 0.5 units from every edge, `font_size` 24+ (titles 48+, body 32+) after `.scale()`. Drafts print a `layout [...]` warning for each violation; fix every one.

## Vertical

For a vertical video, design for it from the start; a landscape layout doesn't fit.

- The frame is 8 units wide and 14.22 high. Keep text 0.5 units from the left, 1.1 from the right, 1.5 from the top and 3.0 from the bottom: a column about 6.4 units wide, centred slightly left of and above the middle. Phone apps cover the rest.
- Stack with `.arrange(DOWN)`, and break long sentences into lines yourself.

## Drafts

A draft of only some lines (`--lines`) is always silent, also for lines that have audio. Each full draft writes `.work/<topic>/timeline.json`; after adding or removing a line, count from your edit or do a full draft first.

Leave `VOICE` out of the scene, unless the user wants a voice that differs from their settings: a scene that sets it can't use `--publish`.
