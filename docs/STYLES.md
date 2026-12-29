# Visual styles

The voice pipeline doesn't care how the visuals are made. Every style produces narration the same way: script → the configured voice (Kokoro on the CPU by default, or your own model on a GPU host) → Whisper transcription → leak trimming → verification → loudness levelling (-16 LUFS). Styles differ only in how the visuals are timed to that audio.

| Style | Status | Visuals made with | Timing comes from |
|---|---|---|---|
| **Manim** | ✅ built | Python animations ([Manim Community](https://www.manim.community/)) | each `self.vo()` block waits for its line |
| **Remotion** | ✅ built | React components ([Remotion](https://www.remotion.dev/)) | `.work/<name>/public/timeline.json`: one `<Sequence>` per line, word cues inside |
| **Voice-over** | ✅ built | anything: slides, screen recordings, a video editor, footage | `output/<name>/timeline.json`, `subtitles.srt`, `captions.json` |
| Slides | 💡 planned | Marp, reveal.js, Keynote | advance on each timeline entry |
| Web animation | 💡 planned | Motion Canvas, D3 | timeline JSON imported into the animation |
| Screen recordings | 💡 planned | OBS, QuickTime | record to the voice-over, or cut to it |
| AI visuals | 💡 planned | image and video generation models | one generated shot per narration line |

## Making a video, in any style

```bash
explainer new my_topic --style manim
explainer draft my_topic
explainer sheet my_topic
explainer narrate my_topic
explainer render my_topic
```

The steps, options and messages are the same in every style. Where a style differs, its section below says so.

| Step | What it does |
|---|---|
| `new` | creates `.work/my_topic/` from a template. `--style` is `manim`, `remotion` or `voiceover`; without it, the command asks. `--vertical` makes a video for a phone held upright, and is saved with the video |
| `draft` | makes a small preview, before or after narrating. Lines without audio are silent and get an estimated length. It also lists names with no pronunciation entry. `--lines 12-15` drafts only those narration lines, counting from 1, and `--lines 12` only one |
| `sheet` | makes pictures of the newest draft or render |
| `narrate` | generates, trims and checks your voice for every line. Finished lines are reused |
| `render` | makes the final result in `output/`, with its [chapters, transcript and subtitles](#chapters-transcript-and-subtitles), then deletes `.work/my_topic/` |
| `finish` | does `narrate` and `render` in one go, for one or more videos |

- **Only checked lines get into a result.** If you add or change a line and don't narrate it, `render` stops and names it, in every style.
- **To keep the working files,** add `--keep` to `render` or `finish`. A failed render deletes nothing, and no other command deletes them.
- **When lines may not sound right,** `finish` still makes the result, lists the lines and keeps the working files, also when you run it again. Listen to them, then run `explainer render my_topic` on its own.
- **For published work,** add `--publish` to `narrate` or `finish`. It uses `EXPLAINER_PUBLISH_VOICE` (Kokoro by default, or Chatterbox for your own voice). The voice is saved in `.work/my_topic/video.json`, so later runs, drafts and renders keep it; to go back to the default voice, take `voice` out of that file.
- **To render on the GPU host,** add `--remote` to `render` or `finish` (see the README).
- **A voice-over has no pictures.** It skips `draft` and `sheet`, and `render` refuses `--vertical`, `--landscape`, `--4k` and `--remote`. `finish` refuses them too when any of its videos is a voice-over, so finish voice-overs in a command of their own.

## Where files go

| Folder | Holds | In git |
|---|---|---|
| `.work/<name>/` | hidden working files while you make a video: what you write (`baseline.md` and `narration.md` when an agent plans the video, `script.md`, the Manim scene `.py`, Remotion's `src/`, `package.json` and config) and what's generated along the way (narration in `voice/`, word timings, Manim's `media/`, drafts, contact sheets in `sheets/`, `finish.log`, `timings.jsonl`, Remotion's `public/`, a voice-over's `track/`) | no |
| `output/` | finished results only: `<name>.mp4` (or `.vertical.mp4`, `.4k.mp4`, `.vertical.4k.mp4`) with its `.chapters.txt`, `.transcript.txt` and `.srt`, or `<name>/` for a voice-over | no |

A video's working files are temporary: after its final render, only the result in `output/` remains, so changing a finished video means making it again. Narration in `.work/<name>/voice/` is the one expensive thing to regenerate. Remotion videos share one `node_modules/` at the repo root (an npm workspace over `.work/*`).

`explainer new` also accepts a `.work/<name>/` that holds only `baseline.md` (what the viewer knows and wants) and `narration.md` (the written narration). It keeps the baseline, and for Remotion and voice-over `narration.md` becomes `script.md`.

## Manim style

You write `.work/my_topic/my_topic.py`, a `NarratedScene` subclass that holds both the lines and the animations. See `examples/attention/attention.py` for a complete example.

A draft is 480p and lands in `.work/my_topic/media/`. A draft of only some lines is silent, also for lines that have audio. A scene that sets `VOICE` itself keeps its own voice, so there `--publish` stops and says so.

`with self.vo("…"):` plays the line while the animations inside the block run, then waits until the line ends.

`vo()` yields the line (a float of its duration in seconds). `line.cue("word")` waits until that word is spoken, and `line.at("word")` returns its time within the line; pass `2` for the second occurrence. Word times come from Whisper after `explainer narrate`, and are estimated before that.

`self.ask("Question?", ["first option", "second option"])` shows a question with lettered options, speaks the question, then holds 3 s of silence (`think=` changes it). It returns the card, whose items are the question and then each option, so a later line can highlight the answer. The text wraps to fit landscape and vertical. The card stays on screen until you clear it.

`self.chapter("Title")` starts a chapter at the current time; call it at the start of each chapter method.

Each `vo()` block also checks the layout: text outside the safe area (0.5 units from each edge; a vertical video's is [smaller](#vertical-and-4k)), or with an effective `font_size` below 24, prints one `layout [...]` warning per line. Set `CHECK_LAYOUT = False` on the scene to silence it.

## Remotion style

You write `.work/my_topic/script.md`, the lines, in the [format of a voice-over](#voice-over-style), and `.work/my_topic/src/scenes.tsx`, the pictures.

- `explainer new` copies `templates/remotion/` into `.work/my_topic/` and runs `npm install` at the repo root, which installs every Remotion video's packages into one shared `node_modules/`. It needs Node.js 20.19+.
- The `Video` composition loads `timeline.json` in `calculateMetadata`, sets its length from the narration, and places one `<Sequence>` per line. `src/scenes.tsx` maps a phrase from a line to the component that draws it; other lines get a word-by-word title. Scene props carry the line with times relative to the scene, and `cue(line, "word", fps)` returns a word's frame. Put your own images in `src/` and import them.
- `asks(["first option", "second option"])` from `src/Question.tsx` makes a scene that shows its line as a question with lettered options. Put `[pause 3]` after the line in `script.md` to leave time to think. A project made before version 0.21.0 needs `src/Question.tsx` from `templates/remotion/`.
- `explainer draft` renders at quarter size to `.work/my_topic/draft.mp4`, with the audio that exists. `explainer draft my_topic --live` opens a live preview in Remotion Studio instead.
- `explainer draft`, `narrate` and `render` write `voiceover.wav`, `timeline.json`, `subtitles.srt`, `captions.json` and the bundled fonts into `.work/my_topic/public/`, the project's public folder (`--public-dir`).
- Remotion's licence: free for individuals and companies of up to 3 people; bigger companies need a paid licence.

## Voice-over style

You write `.work/my_topic/script.md`, the lines. `explainer narrate` puts a track to listen to in `.work/my_topic/track/`, and `explainer render` writes everything into `output/my_topic/`. See `examples/hello_voiceover/` for a working example.

Script format (`script.md`):
- Each paragraph is one narration line, and each line is one generated audio clip.
- Headings and `<!-- comments -->` aren't spoken. `#` is the video's title, and each `##` heading starts a chapter; deeper headings are ignored.
- `[pause 1.5]` on its own line inserts 1.5 s of silence.

Output (`output/my_topic/`):

| File | Contents |
|---|---|
| `voiceover.wav` | the full narration track (0.5 s lead-in, 0.6 s between lines) |
| `timeline.json` | `[{index, start, end, text, file, words}]`, times in seconds; `words` is `[{text, start, end}]` |
| `subtitles.srt` | standard subtitles, one cue per line, ready for YouTube or any editor |
| `captions.json` | word-level captions in Remotion's `Caption` format (`text`, `startMs`, `endMs`, `timestampMs`, `confidence`) |
| `chapters.txt` | chapters from the `##` headings; not written when there are none |
| `transcript.txt` | the narration as plain text, grouped by chapter |

## Chapters, transcript and subtitles

Every finished video comes with text files made from its script:

| File | Manim and Remotion | Voice-over |
|---|---|---|
| Chapters | `output/my_topic.chapters.txt` | `output/my_topic/chapters.txt` |
| Transcript | `output/my_topic.transcript.txt` | `output/my_topic/transcript.txt` |
| Subtitles | `output/my_topic.srt` | `output/my_topic/subtitles.srt` |

For a vertical or 4K video the mp4's whole base name is kept, such as `output/my_topic.vertical.srt`.

- **Chapters** are lines such as `0:00 Intro`, ready to paste into a YouTube description. They come from `##` headings in `script.md`, or from `self.chapter("Title")` calls in a Manim scene. The first always starts at 0:00. A heading with no narration under it is left out, with a warning.
- YouTube shows chapters only when there are at least 3, each at least 10 s long. If yours break a rule, a warning names it; the file is still written. A script with no chapters gets no chapters file and no warning.
- **The transcript** has each chapter's title followed by its lines, in normal spelling (not the respellings the voice reads).
- **Subtitles** have one cue per narration line.

## Vertical and 4K

`explainer new my_topic --vertical` starts a vertical video, and saves the shape with it, as `format` in `.work/my_topic/video.json`. Every later command uses that shape. `--vertical` and `--landscape` on `draft`, `render` and `finish` give the other one just once. `render` and `finish` also take `--4k`. All of this works in Manim and Remotion, on this computer and with `--remote`. Every video is 30 fps.

| Options, for a landscape video | Size | Output |
|---|---|---|
| none | 1920×1080 | `output/my_topic.mp4` |
| `--4k` | 3840×2160 | `output/my_topic.4k.mp4` |
| `--vertical` | 1080×1920 | `output/my_topic.vertical.mp4` |
| `--vertical --4k` | 2160×3840 | `output/my_topic.vertical.4k.mp4` |

- Each `explainer render` makes one output. To make several, use `--keep` on every render but the last; the render lists the others.
- A vertical video isn't a cropped landscape one: lay it out for a narrow column. Its safe area is smaller on the right and at the bottom, where phone apps draw their buttons and captions.
- Manim's frame is 14.22×8 units in landscape and 8×14.22 in vertical. The vertical safe area is 0.5 units from the left, 1.1 from the right, 1.5 from the top and 3.0 from the bottom (1 unit is 135 px at 1080×1920).
- Remotion scenes get their margins from `useSafeArea()` in `src/timeline.ts`: 100 px on every side in landscape; 60 left, 150 right, 200 top and 400 bottom in vertical. 4K renders the same layout at twice the scale, so scene code doesn't change. A project made before version 0.18.0 needs `src/Root.tsx`, `src/Video.tsx` and `src/timeline.ts` from `templates/remotion/`.
- After a render, the mp4's size and frame rate are checked. A mismatch fails the render, keeps `.work/my_topic/` and moves the mp4 there as `wrong-size.mp4`.

## Adding a new style

A style needs only two things from the voice core, `explainer.voice`:

```python
from explainer.voice import VOICE_MINE, tts, voice_dir_of

voice_dir = voice_dir_of(".work/my_topic")
path, seconds = tts("A line of narration.", VOICE_MINE, voice_dir)
```

- `voice_dir_of()` returns `.work/<name>/voice/`. `path` is `None` (and the line is queued in `voice_dir/pending.json`) until narration has generated it and it has passed the check. If your style renders a final video, stop when `path` is `None`, as `explainer render` does.
- Either drive your visuals from per-line durations (like the Manim style), or generate the track first and read `timeline.json` (like the voice-over style).
- Put a template under `templates/<style>/`, add it to `STYLES` and `write_files()` in `explainer/new.py`, and document it here.
