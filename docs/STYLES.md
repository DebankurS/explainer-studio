# Visual styles

The voice pipeline doesn't care how the visuals are made. Every style produces narration the same way: script → the configured voice (Kokoro on the CPU by default, or your own model on a GPU host) → leak trimming → Whisper verification → loudness levelling (-16 LUFS). Styles differ only in how the visuals are timed to that audio.

| Style | Status | Visuals made with | Timing comes from |
|---|---|---|---|
| **Manim** | ✅ built | Python animations ([Manim Community](https://www.manim.community/)) | each `self.vo()` block waits for its line |
| **Remotion** | ✅ built | React components ([Remotion](https://www.remotion.dev/)) | `public/timeline.json`: one `<Sequence>` per line, word cues inside |
| **Voice-over** | ✅ built | anything: slides, screen recordings, a video editor, footage | `out/timeline.json`, `out/subtitles.srt`, `out/captions.json` |
| Slides | 💡 planned | Marp, reveal.js, Keynote | advance on each timeline entry |
| Web animation | 💡 planned | Motion Canvas, D3 | timeline JSON imported into the animation |
| Screen recordings | 💡 planned | OBS, QuickTime | record to the voice-over, or cut to it |
| AI visuals | 💡 planned | image and video generation models | one generated shot per narration line |

## Manim style

```bash
make new name=my_topic style=manim
make draft video=my_topic
make narrate video=my_topic
make render video=my_topic
```

- `make new` scaffolds `videos/my_topic/my_topic.py`, a `NarratedScene` subclass.
- `make draft` renders a silent 480p preview using estimated line lengths.
- `make narrate` generates, trims, and verifies your voice for every `self.vo()` line.
- `make render` produces the final 1080p video with the narration; add `where=remote` to render on the GPU host (see the README).

`with self.vo("…"):` plays the line while the animations inside the block run, then waits until the line ends. See `examples/attention/attention.py` for a complete example.

`vo()` yields the line (a float of its duration in seconds). `line.cue("word")` waits until that word is spoken, and `line.at("word")` returns its time within the line; pass `2` for the second occurrence. Word times come from Whisper after `make narrate`, and are estimated before that.

Each `vo()` block also checks the layout: text outside a 0.5-unit safe margin, or with an effective `font_size` below 24, prints one `layout [...]` warning per line. Set `CHECK_LAYOUT = False` on the scene to silence it.

## Remotion style

```bash
make new name=my_topic style=remotion
make voiceover video=my_topic
make studio video=my_topic
make draft video=my_topic
make render video=my_topic
```

- `make new` copies `templates/remotion/` into `videos/my_topic/`, adds a `script.md`, and runs `npm install`. It needs Node.js 20.19+.
- `make voiceover` narrates `script.md` as in the voice-over style, then copies `voiceover.wav`, `timeline.json` and `captions.json` into `public/`.
- The `Video` composition loads `timeline.json` in `calculateMetadata`, sets its length from the narration, and places one `<Sequence>` per line. `src/scenes.tsx` maps a phrase from a line to the component that draws it; other lines get a word-by-word title. Scene props carry the line with times relative to the scene, and `cue(line, "word", fps)` returns a word's frame.
- `make studio` runs Remotion Studio; `make draft` renders at quarter size; `make render` writes `out/my_topic.mp4` (add `where=remote` to render on the GPU host).
- Remotion's licence: free for individuals and companies of up to 3 people; bigger companies need a paid licence.

## Voice-over style

```bash
make new name=my_topic style=voiceover
make voiceover video=my_topic
```

`make new` scaffolds `videos/my_topic/script.md`; `make voiceover` writes everything into `videos/my_topic/out/`.

Script format (`script.md`):
- Each paragraph is one narration line, and each line is one generated audio clip.
- `# Headings` and `<!-- comments -->` aren't spoken.
- `[pause 1.5]` on its own line inserts 1.5 s of silence.

Output (`out/`):

| File | Contents |
|---|---|
| `voiceover.wav` | the full narration track (0.5 s lead-in, 0.6 s between lines) |
| `timeline.json` | `[{index, start, end, text, file, words}]`, times in seconds; `words` is `[{text, start, end}]` |
| `subtitles.srt` | standard subtitles, one cue per line, ready for YouTube or any editor |
| `captions.json` | word-level captions in Remotion's `Caption` format (`text`, `startMs`, `endMs`, `timestampMs`, `confidence`) |

Use `make voiceover video=my_topic publish=1` to narrate with `EXPLAINER_PUBLISH_VOICE` (Kokoro by default, or Chatterbox for your own voice) for published work. See `examples/hello_voiceover/` for a working example.

## Adding a new style

A style needs only two things from the voice core, `explainer.voice`:

```python
from explainer.voice import VOICE_MINE, tts

path, seconds = tts("A line of narration.", VOICE_MINE, voice_dir)
```

- `path` is `None` (and the line is queued in `voice_dir/pending.json`) until `scripts/narrate.sh` has generated it.
- Either drive your visuals from per-line durations (like the Manim style), or generate the track first and read `timeline.json` (like the voice-over style).
- Put a template under `templates/<style>/`, add a case to `scripts/new_video.sh`, and document it here.
