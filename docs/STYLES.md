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

## Where files go

| Folder | Holds | In git |
|---|---|---|
| `.work/<name>/` | hidden working files while you make a video: what you write (`baseline.md` and `narration.md` when an agent plans the video, `script.md`, the Manim scene `.py`, Remotion's `src/`, `package.json` and config) and what's generated along the way (narration in `voice/`, word timings, Manim's `media/`, drafts, contact sheets in `sheets/`, `finish.log`, `timings.jsonl`, Remotion's `public/`) | no |
| `output/` | finished results only: `<name>.mp4` (or `.vertical.mp4`, `.4k.mp4`, `.vertical.4k.mp4`) with its `.chapters.txt`, `.transcript.txt` and `.srt`, or `<name>/` for a voice-over | no |

A video's working files are temporary. When its final render succeeds (`make render`, `make voiceover` for a voice-over video, or `make finish`), `.work/<name>/` is deleted (unless `make voiceover` or `make finish` listed lines that may not sound right; then it stays until you run `make render`) and only the result in `output/` remains, so changing a finished video means making it again. Add `keep=1` to keep the working files while you're still iterating; a failed render deletes nothing. Drafts, `make narrate`, `make studio` and a Remotion video's `make voiceover` never delete anything.

Narration in `.work/<name>/voice/` is the one expensive thing to regenerate. Remotion videos share one `node_modules/` at the repo root (an npm workspace over `.work/*`). Videos in the older `videos/` and `build/` folders move over with `make migrate`, which moves their files; narration from those versions has no record of being checked, so it's generated again the next time you narrate.

`make new` also accepts a `.work/<name>/` that holds only `baseline.md` (what the viewer knows and wants) and `narration.md` (the written narration). It keeps the baseline, and for Remotion and voice-over `narration.md` becomes `script.md`.

## Manim style

```bash
make new name=my_topic style=manim
make draft video=my_topic
make narrate video=my_topic
make render video=my_topic
```

- `make new` scaffolds `.work/my_topic/my_topic.py`, a `NarratedScene` subclass.
- `make draft` renders a 480p preview into `.work/my_topic/media/`. Lines without audio are silent and get an estimated length. It also lists names with no pronunciation entry.
- `make draft video=my_topic from=12 to=15` drafts only those narration lines, counting `self.vo()` calls from 1 (`to=` defaults to `from=`). The draft is silent.
- `make narrate` generates, trims, and verifies your voice for every `self.vo()` line.
- `make render` stops and names any line without checked audio. Otherwise it produces the final 1080p video with the narration in `output/my_topic.mp4`, writes its [chapters, transcript and subtitles](#chapters-transcript-and-subtitles) next to it, then deletes `.work/my_topic/` (`keep=1` keeps it); add `where=remote` to render on the GPU host (see the README).

`with self.vo("…"):` plays the line while the animations inside the block run, then waits until the line ends. See `examples/attention/attention.py` for a complete example.

`vo()` yields the line (a float of its duration in seconds). `line.cue("word")` waits until that word is spoken, and `line.at("word")` returns its time within the line; pass `2` for the second occurrence. Word times come from Whisper after `make narrate`, and are estimated before that.

`self.ask("Question?", ["first option", "second option"])` shows a question with lettered options, speaks the question, then holds 3 s of silence (`think=` changes it). It returns the card, whose items are the question and then each option, so a later line can highlight the answer. The text wraps to fit landscape and vertical. The card stays on screen until you clear it.

`self.chapter("Title")` starts a chapter at the current time; call it at the start of each chapter method.

Each `vo()` block also checks the layout: text outside the safe area (0.5 units from each edge; a vertical video's is [smaller](#vertical-and-4k)), or with an effective `font_size` below 24, prints one `layout [...]` warning per line. Set `CHECK_LAYOUT = False` on the scene to silence it.

## Remotion style

```bash
make new name=my_topic style=remotion
make studio video=my_topic
make draft video=my_topic
make voiceover video=my_topic
make render video=my_topic
```

- `make new` copies `templates/remotion/` into `.work/my_topic/`, adds a `script.md`, and runs `npm install` at the repo root, which installs every Remotion video's packages into one shared `node_modules/`. It needs Node.js 20.19+.
- `make voiceover` narrates `script.md` as in the voice-over style and writes `voiceover.wav`, `timeline.json`, `subtitles.srt` and `captions.json`, plus the bundled fonts, into `.work/my_topic/public/`, the project's public folder (`--public-dir`). Put your own images in `src/` and import them.
- The `Video` composition loads `timeline.json` in `calculateMetadata`, sets its length from the narration, and places one `<Sequence>` per line. `src/scenes.tsx` maps a phrase from a line to the component that draws it; other lines get a word-by-word title. Scene props carry the line with times relative to the scene, and `cue(line, "word", fps)` returns a word's frame.
- `asks(["first option", "second option"])` from `src/Question.tsx` makes a scene that shows its line as a question with lettered options. Put `[pause 3]` after the line in `script.md` to leave time to think. A project made before version 0.21.0 needs `src/Question.tsx` from `templates/remotion/`.
- `make studio` runs Remotion Studio; `make draft` renders at quarter size to `.work/my_topic/draft.mp4`. Both work before `make voiceover`: they write the files above from the audio that exists, with silence and an estimated length for every other line. `make render` refuses estimated lines. `make draft video=my_topic from=12 to=15` drafts only those narration lines, with their audio.
- `make render` writes `output/my_topic.mp4` with its [chapters, transcript and subtitles](#chapters-transcript-and-subtitles), then deletes `.work/my_topic/` (`keep=1` keeps it; add `where=remote` to render on the GPU host).
- Remotion's licence: free for individuals and companies of up to 3 people; bigger companies need a paid licence.

## Voice-over style

```bash
make new name=my_topic style=voiceover
make voiceover video=my_topic
```

`make new` scaffolds `.work/my_topic/script.md`; `make voiceover` writes everything into `output/my_topic/`, then deletes `.work/my_topic/` (`keep=1` keeps it, and it stays while lines may not sound right).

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

In every style, add `publish=1` to `make narrate` or `make voiceover` to narrate with `EXPLAINER_PUBLISH_VOICE` (Kokoro by default, or Chatterbox for your own voice) for published work. The voice is saved in `.work/my_topic/video.json`, so later runs, drafts and renders keep it; to go back to the default voice, take `voice` out of that file. A Manim scene that sets `VOICE` itself keeps its own voice, so there `publish=1` stops and says so. See `examples/hello_voiceover/` for a working example.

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

`make draft`, `make render` and `make finish` take `format=landscape|vertical`, and `make render` and `make finish` also take `quality=1080|4k`, for Manim and Remotion, locally and with `where=remote`. Every video is 30 fps. Without `format=`, a video gets the shape saved as `format` in its `.work/my_topic/video.json`, or landscape when nothing is saved, as in the table.

| Options | Size | Output |
|---|---|---|
| none | 1920×1080 | `output/my_topic.mp4` |
| `quality=4k` | 3840×2160 | `output/my_topic.4k.mp4` |
| `format=vertical` | 1080×1920 | `output/my_topic.vertical.mp4` |
| `format=vertical quality=4k` | 2160×3840 | `output/my_topic.vertical.4k.mp4` |

- Each `make render` makes one output. To make several, use `keep=1` on every render but the last; the render lists the others.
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

- `voice_dir_of()` returns `.work/<name>/voice/`. `path` is `None` (and the line is queued in `voice_dir/pending.json`) until narration has generated it and it has passed the check. If your style renders a final video, stop when `path` is `None`, as `make render` does for Manim.
- Either drive your visuals from per-line durations (like the Manim style), or generate the track first and read `timeline.json` (like the voice-over style).
- Put a template under `templates/<style>/`, add it to `STYLES` and `write_files()` in `explainer/new.py`, and document it here.
