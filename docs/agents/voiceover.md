# Voice-over playbook

A voice-over is made with the steps in [`AGENTS.md`](../../AGENTS.md) → "Make a video about X", without the draft and the sheet, because it has no pictures.

- **What you write** is `.work/<topic>/script.md`, and `explainer new` makes it from the narration. The format is in [`script.md`](script.md) → "Format"; `examples/hello_voiceover/script.md` is a worked example.
- **To listen before the render,** play `.work/<topic>/track/voiceover.wav`, which `explainer narrate` writes.
- **The result** is a folder, `output/<topic>/`: `voiceover.wav`, `timeline.json` (each line's and word's start and end), `subtitles.srt`, `captions.json` (Remotion's `Caption` format), `transcript.txt`, and `chapters.txt` when the script has `##` headings. Use the timeline to time visuals made elsewhere; `docs/STYLES.md` → "Voice-over style" documents each file's fields.
