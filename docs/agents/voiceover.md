# Voice-over playbook

Follow this after the outline is approved (`AGENTS.md` → "Make a video"). Remotion videos use the same `script.md` format.

1. `make new name=<topic> style=voiceover`, then write `.work/<topic>/script.md`: one paragraph per line; `# headings` and `<!-- comments -->` aren't spoken; `[pause 1.5]` adds silence. `examples/hello_voiceover/script.md` is a worked example.
2. `make voiceover video=<topic>` (add `publish=1` for published or monetised work). 🔍 It must verify cleanly.

It writes `output/<topic>/`, then deletes `.work/<topic>/` (add `keep=1` if the user may still want changes): `voiceover.wav`, `timeline.json` (each line's and word's start and end), `subtitles.srt`, and `captions.json` (Remotion's `Caption` format). Use the timeline to time visuals made elsewhere; `docs/STYLES.md` → "Voice-over style" documents each file's fields.
