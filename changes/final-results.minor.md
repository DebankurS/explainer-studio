### Finished videos are safer
- A final render is made in a new folder, checked, and only then moved to `output/` (#165). If it fails, stops or has the wrong size, the video you rendered earlier stays as it was.
- `make finish` with several videos ends with one list of what failed, why, and what to do about it. The command it suggests keeps your options, such as `keep=1`.
- `make finish` takes `publish=1`, like `make narrate`.
- `make finish` lists the lines that may not sound right each time, and keeps the working files until you run `make render`. Before, running it again on a voice-over deleted them.
- When a line has no checked audio, the render lists every such line in the same way in every style.

### The same steps in every style
- `make render` also finishes a voice-over, and `make narrate` works in every style. `make voiceover` works as before.
- A Remotion render always uses `script.md` as it is now. If you changed a line and didn't narrate it, the render stops and names it. Before, it used the old line.
- Without `format=`, `make render` and `make finish` use the shape saved with the video (`format` in `.work/<name>/video.json`), and landscape when none is saved. `format=landscape` or `format=vertical` makes the other one.
- `format=`, `quality=4k` and `where=remote` on `make render` with a voice-over stop with an explanation, because it has no pictures.
- **After updating:** a Remotion video that you narrated and then changed `EXPLAINER_VOICE` for has to be narrated again, like a Manim video. `scripts/cleanup.sh`, `scripts/finish.sh` and `scripts/timed.sh` are gone; use `make render` and `make finish`.
