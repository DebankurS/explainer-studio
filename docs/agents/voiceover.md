# Voice-over playbook

Follow this after the outline is approved (`AGENTS.md` → "Make a video"). Remotion videos use the same `script.md` format.

1. `make new name=<topic> style=voiceover`, which makes `.work/<topic>/script.md` from the narration. The format is in [`script.md`](script.md) → "Format"; `examples/hello_voiceover/script.md` is a worked example.
2. `make voiceover video=<topic>` (add `publish=1` once for published or monetised work; the video remembers it). 🔍 It must verify cleanly.

It writes `output/<topic>/`, then deletes `.work/<topic>/` (add `keep=1` if the user may still want changes; it stays anyway while lines may not sound right): `voiceover.wav`, `timeline.json` (each line's and word's start and end), `subtitles.srt`, `captions.json` (Remotion's `Caption` format), `transcript.txt`, and `chapters.txt` when the script has `##` headings. Use the timeline to time visuals made elsewhere; `docs/STYLES.md` → "Voice-over style" documents each file's fields.
