# Visual styles

The voice pipeline doesn't care how the visuals are made. Every style produces narration the same way: script → your voice model on the GPU host → leak trimming → Whisper verification. Styles differ only in how the visuals are timed to that audio.

| Style | Status | Visuals made with | Timing comes from |
|---|---|---|---|
| **Manim** | ✅ built | Python animations ([Manim Community](https://www.manim.community/)) | each `self.vo()` block waits for its line |
| **Voice-over** | ✅ built | anything: slides, screen recordings, a video editor, footage | `out/timeline.json` and `out/subtitles.srt` |
| Slides | 💡 planned | Marp, reveal.js, Keynote | advance on each timeline entry |
| Web animation | 💡 planned | Motion Canvas, Remotion, D3 | timeline JSON imported into the animation |
| Screen recordings | 💡 planned | OBS, QuickTime | record to the voice-over, or cut to it |
| AI visuals | 💡 planned | image and video generation models | one generated shot per narration line |

## Manim style

```bash
make new name=my_topic
make draft video=my_topic
make narrate video=my_topic
make render video=my_topic
```

- `make new` scaffolds `videos/my_topic/my_topic.py`, a `NarratedScene` subclass.
- `make draft` renders a silent 480p preview using estimated line lengths.
- `make narrate` generates, trims, and verifies your voice for every `self.vo()` line.
- `make render` produces the final 1080p video with the narration.

`with self.vo("…"):` plays the line while the animations inside the block run, then waits until the line ends. See `videos/attention/attention.py` for a complete example.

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
| `timeline.json` | `[{index, start, end, text, file}]`, start and end in seconds |
| `subtitles.srt` | standard subtitles, ready for YouTube or any editor |

Use `make voiceover video=my_topic publish=1` to narrate with `EXPLAINER_PUBLISH_VOICE` (Chatterbox) for published work. See `videos/hello_voiceover/` for a working example.

## Adding a new style

A style needs only two things from the voice core, `explainer.voice`:

```python
from explainer.voice import VOICE_MINE, tts

path, seconds = tts("A line of narration.", VOICE_MINE, voice_dir)
```

- `path` is `None` (and the line is queued in `voice_dir/pending.json`) until `scripts/narrate.sh` has generated it.
- Either drive your visuals from per-line durations (like the Manim style), or generate the track first and read `timeline.json` (like the voice-over style).
- Put a template under `templates/<style>/`, add a case to `scripts/new_video.sh`, and document it here.
