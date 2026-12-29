### The publish voice works in every style and is remembered
- `make narrate video=<name> publish=1` narrates a Manim video with your publish voice, like `make voiceover` with `publish=1` (#164). A scene that sets `VOICE` itself keeps that voice, so there it stops before making any audio and says what to change.
- The publish voice is saved with the video, so `publish=1` is needed only once. Later runs of `make narrate`, `make voiceover`, `make redo`, `make draft` and `make finish` keep it, even if you change `EXPLAINER_PUBLISH_VOICE` afterwards. Before, a later run without `publish=1` narrated everything again with the default voice. To go back to the default voice, take `voice` out of `.work/<name>/video.json`.

### Clearer narration
- A line that fails the check is listed at the end with its number and the words that differ, and so is a line that may not sound right. Names without a pronunciation are listed with their line, and names in lines you removed no longer count.
- `fresh=1` keeps the old audio until the new audio has passed the check, and `make redo` changes nothing when the GPU machine is off.
- Retries of a Manim video no longer run the scene again.
- Narration of a vertical Manim video no longer warns about the layout of a landscape one.
- **After updating:** a video in `.work/` that you narrated with `publish=1` before needs it once more. `scripts/narrate.sh` is gone; use `make narrate` or `make voiceover`.
