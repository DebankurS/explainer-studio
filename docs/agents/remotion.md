# Remotion playbook

How to build the scenes. The commands and gates are in [`AGENTS.md`](../../AGENTS.md) → "Make a video about X", the same as for every style. Remotion is free for individuals and companies of up to 3 people; mention the paid licence when someone sets it up for work.

`explainer new <topic> --style remotion` creates a Remotion project and `script.md`, the narration, in the format described in [`script.md`](script.md). Scenes re-time themselves once the audio exists.

- **Scenes** go in `src/scenes.tsx`: map a phrase to a component (`{match: "softmax", component: Softmax}`); unmatched lines get a word-by-word title. `cue(line, "word", fps)` gives a word's frame. `templates/remotion/` is the reference project. Put your own images in `src/` and import them.
- **A question to the viewer** (a `<!-- question: … -->` comment in the script) maps its line to `asks(["They are fixed", "From each sentence"])` from `src/Question.tsx`: it shows the line with lettered options, and stays up through the `[pause 3]` after it.
- **Animate** only with `useCurrentFrame()` and `interpolate()`, never CSS transitions.
- **Fonts:** `SANS`, `SERIF`, `MONO` and `MATH` from `src/fonts.ts`, which loads the bundled files before the first frame; never name a system font.
- **Layout:** take margins from `useSafeArea()` (or `safeArea(format)`) in `src/timeline.ts` and use percentage widths, so a scene works in landscape and vertical; headlines 84 px+, body 56 px+. `showCaptions: true` in `src/Root.tsx` adds word captions.
- **Vertical:** the canvas is 1080×1920 and scenes should stack. `--4k` renders the same layout at twice the scale, so keep designing in 1080-class pixels. A project made before version 0.18.0 needs `src/Root.tsx`, `src/Video.tsx` and `src/timeline.ts` copied from `templates/remotion/`.
- **Live preview:** `explainer draft <topic> --live` opens Remotion Studio (run it in the background).
