### One command for everything: `explainer`
- Making videos, making your own voice and setting up your computer now all go through one command, `explainer`. It works the same for people and coding agents, and in every style (#168). To start:

  ```bash
  uv run explainer setup
  explainer new my_topic
  explainer draft my_topic
  explainer finish my_topic
  ```

- `explainer setup` downloads the models, creates `config.env`, lists missing tools with the command that installs each, and adds a shortcut, so that `explainer` works in any folder. `explainer --help` lists every command.
- The README, the guides, the instructions for coding agents and every next step that a command prints now use `explainer`.

### `make` is going away at the end of February 2027
- Every `make` target still works, with the same options, and first prints the command to use instead, on standard error. **Run `uv run explainer setup` once,** so that you can type the new commands as they are shown.

| Before | Now |
|---|---|
| `make help` | `explainer --help` |
| `make setup`, `make models` | `uv run explainer setup` |
| `make deploy-gpu` | `explainer setup --gpu` |
| `make new name=x style=manim` | `explainer new x --style manim` |
| `make draft video=x from=12 to=15` | `explainer draft x --lines 12-15` |
| `make studio video=x` | `explainer draft x --live` |
| `make sheet video=x` | `explainer sheet x` |
| `make names video=x` | `explainer narrate x --names-only` |
| `make narrate video=x` | `explainer narrate x` |
| `make redo video=x match="some words"` | `explainer redo x "some words"`; for a voice-over, then `explainer render x --keep` to update the result |
| `make voiceover video=x`, for a Remotion video | `explainer narrate x`; it only narrates, as before |
| `make voiceover video=x`, for a voice-over | `explainer finish x` |
| `make render video=x` | `explainer render x`; it still deletes the working files, unless you add `--keep` |
| `make finish video="x y"` | `explainer finish x y`; the same goes for its working files |
| `make session name=02_general` | `explainer voice new 02_general` |
| `make record session=02_general take=part1` | `explainer voice record 02_general part1` |
| `make voice-process` | `explainer voice process` |
| `make train version=v2` | `explainer voice train v2` |
| `make train-status version=v2` | `explainer voice status v2` |
| `make train-eval version=v2 ckpts="1800 2400"` | `explainer voice eval v2 --checkpoints 1800 2400` |
| `make migrate` | no new command: it is only for videos made with version 0.7 or older, so move those before then |
| `make check`, `make lint` | `uv run python scripts/dev.py check`; for this computer, `explainer setup --check` |
| `make format` | `uv run python scripts/dev.py format` |
| `make review-evals` | `uv run python scripts/dev.py review-evals` |

- **Options:** `format=vertical` is now `--vertical`, `quality=4k` is `--4k`, `where=remote` is `--remote`, and `keep=1`, `publish=1` and `fresh=1` are `--keep`, `--publish` and `--fresh`. `mic=change` is `--choose-mic`, and `check=1` is `--check`.
- **Options without a new one:** `explainer sheet` chooses the time between pictures by itself and always shows the newest video, so `every=` and `file=` go away. For `make finish fresh=1`, run `explainer narrate x --fresh` first.
- **Different on purpose:** `explainer finish` refuses `--vertical`, `--landscape`, `--4k` and `--remote` when one of its videos is a voice-over, which has no pictures. Finish voice-overs in a command of their own.
- The installed skills for coding agents use the new commands after you update them. Older ones keep working until `make` is removed.
