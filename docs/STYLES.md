# Making videos

How to make a video in each style, and how to add a style. The narration is made the same way in all of them; they differ in how the pictures follow it.

| Style | Visuals made with | Timing comes from |
|---|---|---|
| [**Manim**](#manim-style) | Python animations ([Manim Community](https://www.manim.community/)) | each `self.vo()` block waits for its line |
| [**Remotion**](#remotion-style) | React components ([Remotion](https://www.remotion.dev/)) | `timeline.json`: one `<Sequence>` for each line, with the time of every word |
| [**Voice-over**](#voice-over-style) | anything: slides, screen recordings, a video editor | `timeline.json`, `subtitles.srt` and `captions.json` in the result |

## Making a video, in any style

```bash
explainer new my_topic --style manim
explainer draft my_topic
explainer sheet my_topic
explainer narrate my_topic
explainer render my_topic
```

The [README](../README.md#commands) lists the options, and `explainer finish my_topic` does the last two steps in one go.

- **Drafts** work before and after narrating. A line without audio is silent and gets an estimated length, and names without a pronunciation are listed. `--lines` counts narration lines from 1.
- **Only checked lines get into a result.** If you add or change a line and don't narrate it, `render` stops and names it. Finished lines are reused until the line or its voice changes.
- **The working files are deleted** after a render that worked, unless you add `--keep`. A failed render deletes nothing.
- **When lines may not sound right,** `finish` still makes the result, lists the lines and keeps the working files, also when you run it again. Listen to them, then run `explainer render my_topic` on its own.
- **For published work,** add `--publish` to `narrate` or `finish` once. It uses `EXPLAINER_PUBLISH_VOICE`, and saves that voice in `.work/my_topic/video.json` for every later step. To go back to the default voice, take `voice` out of that file.
- **A voice-over has no pictures.** It skips `draft` and `sheet`, and can't take `--vertical`, `--landscape` or `--4k`. `finish` refuses these options when any of its videos is a voice-over, so finish voice-overs in a command of their own. `finish --remote` narrates a voice-over on the GPU worker and puts it together here; `render --remote` has nothing to do for one, and refuses.
- **When `finish` fails,** its log is `.work/my_topic/finish.log`.

## Where files go

| Folder | Holds |
|---|---|
| `.work/<name>/` | everything while you make a video: what you write, the plan and narration when an agent helps (`baseline.md`, `narration.md`), and what is generated, such as the audio in `voice/` |
| `output/` | finished results: `<name>.mp4` with its [text files](#chapters-transcript-and-subtitles), or the folder `<name>/` for a voice-over. They can also be in [folders of your own](#folders-in-output) |

Git ignores both. After the final render only the result remains, so changing a finished video means making it again.

`explainer new` also accepts a `.work/<name>/` that holds only `baseline.md` and `narration.md`. It keeps the baseline, and for Remotion and voice-overs `narration.md` becomes `script.md`.

### Folders in output

You can group finished videos, for example the parts of a series. The folder is then [a playlist in the player](#watching-finished-videos). Nobody has to: without folders, everything stays directly in `output/`.

```bash
explainer move gradient_descent backpropagation --to basics
explainer move attention --to basics/2_transformers
explainer move gradient_descent --to output
```

The first command makes `output/basics/` if needed. The second puts a video in a part of that playlist, for a long series, and the last takes a video out again. Every shape and size of a video moves together with its text files, and a voice-over moves as a whole. A folder that is empty afterwards is removed.

- **Rendering again** writes the result where the video already is. A new video goes directly into `output/`. `explainer sheet` finds videos in folders too.
- **A folder with a `voiceover.wav` is a voice-over.** Any other folder directly in `output/` is a playlist, and a folder inside a playlist is one of its parts. Folders inside a part aren't used, and the player says which ones it skipped.
- **Names have to be clear.** A voice-over and a folder can't share a name, and a video can't be in two places. `move`, `render` and `finish` then stop, and say what to rename. `move` never replaces a file. When one video of several can't be moved, none is.

## Manim style

You write `.work/my_topic/my_topic.py`, a `NarratedScene` with both the lines and the animations. `examples/attention/attention.py` is a complete example.

- **`with self.vo("…") as line:`** speaks a line while the animations in the block run, then waits until the line ends. `line` is its length in seconds.
- **`line.cue("word")`** waits until that word is spoken, and `line.at("word")` gives its time within the line. Add `2` for the second occurrence. The times are estimated until you narrate.
- **`self.ask("Question?", ["first option", "second option"])`** speaks a question, shows it with lettered options, then holds 3 s of silence (`think=` changes it). It returns the card, whose items are the question and each option, so a later line can highlight the answer. The card stays until you clear it.
- **`self.chapter("Title")`** starts a chapter.
- **Layout warnings:** each block prints a `layout [...]` warning for text outside the safe area (0.5 units from each edge, and [more in a vertical video](#vertical-and-4k)) or with a `font_size` below 24. `CHECK_LAYOUT = False` on the scene turns this off.
- **Drafts** are 480p. A draft of only some lines is silent, also for lines that have audio.
- **`VOICE`:** a scene that sets it keeps that voice, so `--publish` stops and says so.

## Remotion style

You write `.work/my_topic/script.md`, the lines, in the [format of a voice-over](#voice-over-style), and `.work/my_topic/src/scenes.tsx`, the pictures.

- **Scenes:** `src/scenes.tsx` maps a phrase from a line to the component that draws it. Other lines get a word-by-word title. A scene gets its line with times relative to the scene, and `cue(line, "word", fps)` gives a word's frame. Put your own images in `src/` and import them.
- **Questions:** `asks(["first option", "second option"])` from `src/Question.tsx` shows its line as a question with lettered options. Put `[pause 3]` after the line in `script.md` to leave time to think.
- **Drafts** are a quarter of the size. `explainer draft my_topic --live` opens Remotion Studio instead.
- **Packages:** `explainer new` installs them into one `node_modules/` at the root of the repo, shared by all videos.
- **A project from an older version** needs newer files from `templates/remotion/`: `src/Root.tsx`, `src/Video.tsx` and `src/timeline.ts` if it was made before 0.18.0, and `src/Question.tsx` before 0.21.0.
- **Remotion's licence** is free only for individuals and companies of up to 3 people.

## Voice-over style

You write `.work/my_topic/script.md`, the lines. `examples/hello_voiceover/` is a working example. After `explainer narrate`, listen to `.work/my_topic/track/voiceover.wav`; `explainer render` writes everything into `output/my_topic/`.

Script format (`script.md`):
- Each paragraph is one narration line.
- `#` is the video's title, and each `##` heading starts a chapter. Headings and `<!-- comments -->` aren't spoken.
- `[pause 1.5]` on its own line adds 1.5 s of silence.

Output (`output/my_topic/`):

| File | Contents |
|---|---|
| `voiceover.wav` | the full narration (0.5 s lead-in, 0.6 s between lines) |
| `timeline.json` | `[{index, start, end, text, file, words}]`, times in seconds; `words` is `[{text, start, end}]` |
| `captions.json` | a caption for each word, in Remotion's `Caption` format (`text`, `startMs`, `endMs`, `timestampMs`, `confidence`) |
| `subtitles.srt`, `chapters.txt`, `transcript.txt` | [see below](#chapters-transcript-and-subtitles) |

## Chapters, transcript and subtitles

A voice-over's text files are in its folder. A video's are next to it, with its whole name: `output/my_topic.chapters.txt`, `.transcript.txt` and `.srt`, or `output/my_topic.vertical.srt`.

- **Chapters** are lines such as `0:00 Intro`, ready to paste into a YouTube description. They come from the `##` headings, or from `self.chapter()` in Manim. A heading with no narration under it is left out, and a script without chapters gets no file. YouTube needs at least 3 chapters of 10 s or more; a warning names what breaks that.
- **The transcript** has each chapter's title followed by its lines, in normal spelling.
- **Subtitles** have one cue for each narration line.

## Watching finished videos

`explainer play` opens a library in your browser with every video and voice-over in `output/`. Its first page shows your playlists, then all other videos, newest first. `explainer play my_topic` opens that video, `explainer play basics` a playlist, and `explainer play basics/2_transformers` one of its parts. It prints the address too, in case the browser doesn't open. Press Ctrl+C to stop it.

- **Chapters and subtitles** come from the text files next to a video. Click a chapter to jump to it. Subtitles are off until you switch them on in the video's controls. A video without these files just plays.
- **Shapes and sizes** of one video are one entry, with a choice of version.
- **Playlists** are the [folders in `output/`](#folders-in-output), and their parts open and close. Next to a video is the list of its playlist.
- **The order in a playlist** is by name, with numbers in counting order (`2` before `10`). To choose it, number the names: `ml_01_intro`, `ml_02_training`, and `1_basics` for a part. Videos that aren't in a part come first.
- **Titles** come from the names: `kv_cache` is shown as "KV cache". In a playlist, the numbers of a series are left out, so `ml_01_intro` is "Intro". Capitals and spaces in a folder's name are kept, so you can call one `Machine Learning`. Names such as "GPU" are spelled as in `explainer/pronunciations.json`.
- **"Next video"** goes to the next video of a playlist, also into its next part. A video stops at its end, and nothing starts by itself.
- **Pictures and lengths** need ffmpeg. Without it, the videos still play.
- **When a video and a playlist share a name,** put a slash after it to open the playlist: `explainer play basics/`.
- **New results** appear when you reload the page.
- **It only reads:** nothing in `output/` changes, and no other computer can open the page.

## Vertical and 4K

`explainer new my_topic --vertical` starts a video for a phone held upright, and saves that shape with it. `--vertical` or `--landscape` on `draft`, `render` and `finish` gives the other shape once. Every video is 30 fps.

| Options, for a landscape video | Size | Output |
|---|---|---|
| none | 1920×1080 | `output/my_topic.mp4` |
| `--4k` | 3840×2160 | `output/my_topic.4k.mp4` |
| `--vertical` | 1080×1920 | `output/my_topic.vertical.mp4` |
| `--vertical --4k` | 2160×3840 | `output/my_topic.vertical.4k.mp4` |

- **Several results of one video:** use `--keep` on every render but the last.
- **A vertical video needs its own layout,** for a narrow column. Its safe area is smaller on the right and at the bottom, where phone apps draw their buttons.
- **Manim's** frame is 14.22×8 units, or 8×14.22 in vertical. Keep vertical content 0.5 units from the left, 1.1 from the right, 1.5 from the top and 3.0 from the bottom.
- **Remotion** scenes get their margins from `useSafeArea()` in `src/timeline.ts`: 100 px on every side in landscape; 60 left, 150 right, 200 top and 400 bottom in vertical. 4K is the same layout at twice the scale.
- **An mp4 with the wrong size or frame rate** fails the render, and is kept as `.work/my_topic/wrong-size.mp4`.

## Working on the GPU worker

`--remote` does the heavy work of a command on the machine in `GPU_HOST` ([how to set it up](../voice_kit/README.md#set-up-the-gpu-worker)), so this computer stays free. Jobs there [wait their turn](TECH_NOTES.md#jobs-wait-their-turn).

**To always work there,** set `EXPLAINER_REMOTE=yes` in `config.env`. Every command below then does what it does with `--remote`. To work on this computer once, put `EXPLAINER_REMOTE=no` in front: `EXPLAINER_REMOTE=no explainer draft my_topic`. `draft --live` and `render` of a voice-over have nothing to do there, so they run here and aren't refused. The setting needs `GPU_HOST`: without it, or with `COMPUTE=local` or `kaggle`, the commands stop and say how to run them here once.

| Command | With `--remote` | The machine needs |
|---|---|---|
| `narrate`, `redo` | makes and checks the audio there, also with Kokoro, and first runs a Manim scene there to read its lines | `explainer setup --gpu`, once; for Manim also the tools below |
| `render` | renders there and copies the mp4 back. It uses that machine's CPU, so it isn't always faster | the tools below |
| `finish` | both | both |
| `draft` | draws the draft there and copies it back, also with that machine's CPU | the tools below |

If the machine is only set up for rendering, narrate here and then use `render --remote`. To render, draft or run a scene, it needs Python 3 for every style, and:

| Style | On Ubuntu 24.04 |
|---|---|
| Manim | `uv`, and `sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm libpango1.0-dev libcairo2-dev pkg-config` |
| Remotion | Node.js 20.19 or later, and the libraries of its browser, which WSL2 often lacks: `sudo apt install libnss3 libdbus-1-3 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 libgbm1 libasound2t64 libxrandr2 libxkbcommon0 libxfixes3 libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2` |

Each job uses a new folder in `~/explainer-render` there (`RENDER_DIR` in `config.env`), which is deleted afterwards.

With `--remote`, a draft, a render or a narration needs no LaTeX, Node.js or Remotion packages on this computer. Without it, narrating a Manim video runs its scene here. A remote draft ends up where a local draft would be, so `explainer sheet` finds it. `--live` always opens here.

With `--remote`, narrating a Manim video always needs the machine, even when no line is new, because the scene has to run to give its lines. If the machine is off, the command stops and shows the one that does the same here. `narrate --names-only` takes `--remote` too.

## Adding a new style

A style needs only two things from `explainer.voice`:

```python
from explainer.voice import VOICE_MINE, tts, voice_dir_of

voice_dir = voice_dir_of(".work/my_topic")
path, seconds = tts("A line of narration.", VOICE_MINE, voice_dir)
```

- `path` is `None` until the line is narrated and has passed the check, and `seconds` is then an estimate. If your style makes a final video, stop when `path` is `None`.
- Time your visuals by the length of each line, as in Manim, or make the track first and read `timeline.json`, as in Remotion.
- Put a template in `templates/<style>/`, add the style to `STYLES` and `write_files()` in `explainer/new.py`, and describe it here.
