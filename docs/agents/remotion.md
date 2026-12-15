# Remotion playbook

Follow this after the outline is approved (`AGENTS.md` → "Make a video"). It's done when the final render's sheet passes its 🔍. Remotion is free for individuals and companies of up to 3 people; mention the paid licence when someone sets it up for work.

`make new name=<topic> style=remotion` creates a Remotion project plus `script.md`. Narrate first, because scenes are timed from the real audio.

1. Write `script.md` in the voice-over format ([`voiceover.md`](voiceover.md)), with a `##` heading for each chapter, then `make voiceover video=<topic>` (add `publish=1` for published or monetised work). 🔍 It must verify cleanly. It writes `voiceover.wav`, `timeline.json` and `captions.json` into `.work/<topic>/public/`, the project's public folder; rerun it after rewording a line and scenes re-time automatically.
2. Build scenes in `src/scenes.tsx`: map a phrase to a component (`{match: "softmax", component: Softmax}`); unmatched lines get a word-by-word title. `cue(line, "word", fps)` gives a word's frame. `templates/remotion/` is the reference project. Put your own images in `src/` and import them.
3. Animate only with `useCurrentFrame()` and `interpolate()`, never CSS transitions. Set fonts with `SANS`, `SERIF`, `MONO` and `MATH` from `src/fonts.ts`, which loads the bundled files before the first frame; never name a system font. At 1920×1080: 100 px margins, headlines 84 px+, body 56 px+. `showCaptions: true` in `src/Root.tsx` adds word captions.
4. `make studio video=<topic>` is a live preview (run it in the background). `make draft video=<topic>`, then 🔍 `make sheet video=<topic>`.
5. `make render video=<topic>` writes `output/<topic>.mp4` (add `where=remote` for the GPU host; if `GPU_HOST` is set and the user hasn't said where, ask first; with `COMPUTE=local`, `where=remote` is refused because the GPU host is this machine, so render without it), then deletes `.work/<topic>/`, source included. Add `keep=1` if the user may still want changes. 🔍 Sheet it again.
