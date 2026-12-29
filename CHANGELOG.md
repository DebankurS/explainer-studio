# Changelog

## 0.30.0 (2026-12-30)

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

## 0.29.0 (2026-12-29)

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

## 0.28.0 (2026-12-29)

### The publish voice works in every style and is remembered
- `make narrate video=<name> publish=1` narrates a Manim video with your publish voice, like `make voiceover` with `publish=1` (#164). A scene that sets `VOICE` itself keeps that voice, so there it stops before making any audio and says what to change.
- The publish voice is saved with the video, so `publish=1` is needed only once. Later runs of `make narrate`, `make voiceover`, `make redo`, `make draft` and `make finish` keep it, even if you change `EXPLAINER_PUBLISH_VOICE` afterwards. Before, a later run without `publish=1` narrated everything again with the default voice. To go back to the default voice, take `voice` out of `.work/<name>/video.json`.

### Clearer narration
- A line that fails the check is listed at the end with its number and the words that differ, and so is a line that may not sound right. Names without a pronunciation are listed with their line, and names in lines you removed no longer count.
- `fresh=1` keeps the old audio until the new audio has passed the check, and `make redo` changes nothing when the GPU machine is off.
- Retries of a Manim video no longer run the scene again.
- Narration of a vertical Manim video no longer warns about the layout of a landscape one.
- **After updating:** a video in `.work/` that you narrated with `publish=1` before needs it once more. `scripts/narrate.sh` is gone; use `make narrate` or `make voiceover`.

## 0.27.0 (2026-12-29)

### Narration is checked for pauses, pace and endings
- A line could have the right words and still sound wrong. `make narrate` and `make voiceover` now also look for a long pause inside a sentence, speech that is far too fast or slow, a last word that is cut off, and sound after the last word (#64).
- With an F5 or Chatterbox voice, such a line gets a new take by itself, within the same number of tries as a line with wrong words. If it still may not sound right, its latest take with the right words is kept.
- With Kokoro, you only see a warning, because Kokoro says the same text the same way every time.
- The lines to listen to are listed at the end, with what was measured and how to fix them. They never stop the narration. `make voiceover` and `make finish` then keep the working files, so you can still fix them. Once you're happy, run `make voiceover` again, or `make render`, to delete them.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine. Only new audio gets this check: it never makes a finished line again.

## 0.26.0 (2026-12-29)

### Narration notices when the voice changed
- `make narrate` and `make voiceover` kept old audio after the voice itself changed: a model retrained under the same version, a rebuilt reference clip, or an updated engine or Kokoro model (#129). Those lines are now generated again, and the run says how many and why, for example "12 lines again: the reference clip s02 changed". Takes you chose with `make redo` keep their number.
- If the GPU machine is off, finished lines are still used, with a note that the trained voice couldn't be checked. The run stops only when a line needs new audio.
- If a reference clip or voice engine changed on this computer but not yet on the GPU machine, the run stops and asks for `make deploy-gpu`.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine; until then, narration there stops. Lines narrated before this update don't say what made them, so videos still in `.work/` are generated again once, the next time you narrate them. Nothing is deleted beforehand: the old audio stays until a new take has passed the check.

## 0.25.0 (2026-12-29)

### Compare voices on one scale
- `uv run explainer voice eval --voices <voice> <voice>...` compares any voices, such as an F5 checkpoint, Chatterbox and Kokoro, on the same sentences and prints one table (#114). Similarity and the new mel match run from 0 (other speakers) to 100 (your own recordings), next to pitch, tone, word check, speed and GPU memory.
- F5 and Chatterbox read every sentence three times. Voices that differ by no more than their takes do are reported as ties. The scores only make a shortlist, and you choose by ear.
- It needs a GPU worker over SSH or on this computer. Run `make deploy-gpu` once first, because it now also installs Kokoro there (about 350 MB).
- `explainer voice eval <version>` and `make train-eval` work as before.

### Short units in the narration check
- A line that says "kilometres per hour" or "megabytes per second" passes the check when Whisper writes "km/h" or "MB/s". It was rejected before, so a correct line had to be reworded. A different unit, such as "Mb/s" for "megabytes per second", still fails.
- The next `make voice-process` rebuilds every session, because the check is part of it.

## 0.24.0 (2026-12-29)

### Making a voice needs less setup and explains itself
- The denoiser is downloaded when a recording first needs it, so `make models training=1` is no longer a step before `make voice-process` or the cleaned preview in `make record`.
- `make deploy-gpu` and `make train` say which voice clips they replace before they start. Over SSH, the clips on the GPU host are replaced by the ones on your computer. On Kaggle, they become a new version of your private dataset.
- `make train-status` shows the epoch, the update, how busy the GPU is and the saved checkpoints in plain words, instead of the raw training log.
- `make session`, `make record`, `make voice-process`, `make train` and `make train-eval` end with the command to run next, and a failure says what went wrong.
- Versions, session names and clip names with spaces or symbols are refused, because they can't be used on the GPU host.

### Narration is checked word by word
- `make narrate` and `make voiceover` could accept a line with a wrong word, such as a missing "not" or a different number, because the check compared letters (#127). It now compares every word. Words that sound the same but are written differently still pass, and so does a missing "the", "a", "an", "of" or "and".
- With Kokoro, a line that fails is tried twice more at slightly different speeds before the run stops. GPU voices still get two new takes.
- A line that still fails is shown with the words that differ and what to do.
- `make voice-process` uses the same check. It no longer rejects "reranker" for "re-ranker", and no longer accepts a missing "not" or an opposite word.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine; until then, narration there stops without saving anything. Videos still in `.work/` are narrated again once. Takes you chose with `make redo` keep their number.
- The next `make voice-process` rebuilds every session, without denoising unchanged recordings again. Some clips that were `OK` may become `CHECK`, and some that were `CHECK` may become `OK`.

## 0.23.0 (2026-12-29)

### Draft a Remotion video before narrating it
- `make draft` and `make studio` no longer need `make voiceover` first (#163). Lines without audio get silence and an estimated length, as in Manim drafts. `make render` still refuses them.
- A Remotion draft always follows the current `script.md`. After you edit a line, the draft shows the new text, and `make render` asks you to narrate it first.
- `make draft` says which lines have an estimated length and which names have no pronunciation entry yet, for both styles.

### Clearer `make models`
- If one download fails, `make models` still gets the others, then lists every problem with its fix. It also says so when `curl` is missing.
- `make check` only checks the code now. It no longer prints the compute backend and the WSL2 graphics card; `scripts/compute.sh info` shows the backend.

### Dia and Orpheus use fixed model versions
- The models of the experimental Dia and Orpheus engines, and the audio codecs they need, now come from fixed versions with checksums (#130). A file that doesn't match stops the run. Every model the project downloads is now pinned.
- Orpheus training leaves out the held-out sentences in `voice_kit/heldout.txt`, like F5 training. It also no longer trains on clips marked `CHECK`, whose audio doesn't match their text.

### `make new` can be repeated after a failure
- If `make new` fails or is stopped partway, for example while installing the Remotion packages, it leaves nothing behind, and you can run the same command again. Before, it said that the video already existed.
- When npm can't install the packages, `make new` shows what npm reported and what to run next.
- It now ends with the one command to run next, instead of a list.

## 0.22.0 (2026-12-29)

### Training runs you can trace, scored on sentences the model never saw
- Eight sentences from the `core` and `numbers` packs, listed in `voice_kit/heldout.txt`, are no longer trained on and no longer part of the similarity reference (#130). `make train-eval` now scores every checkpoint and the original F5 model (zero-shot) on your recordings' held-out sentences, with three seeds each, and prints how much the fine-tune gains and how much that varies. It takes longer than before, and its similarity scores can't be compared with older ones.
- `make train-eval` now stops if none of the held-out sentences has a verified (`OK`) recording. If that happens, record a session with the `core` or `numbers` pack, run `make voice-process`, then train a new version, which syncs the clips and leaves those sentences out.
- Each training run writes `ckpts/mine_<version>/run-<time>.json` with the dataset's hash and clips, the settings, the code commit, the hash of `uv.lock` and the seed. Training now uses a fixed seed. `make train-eval` warns when a checkpoint has no record or was trained on the test sentences.
- whisper.cpp, F5-TTS and the downloaded models (Whisper, F5 with its vocabulary and vocoder, Chatterbox, Kokoro, DeepFilterNet) come from fixed versions with checksums, on the GPU host, in Docker and on Kaggle. A file that doesn't match stops the run and is never overwritten. The models of the Dia and Orpheus experiments are not pinned.
- With a GPU host, run `make deploy-gpu` before the next `make train-eval`; without it the host still scores the old way. That deploy builds whisper.cpp once more on the GPU host, about 10 minutes with CUDA, even if a `whisper-cli` is already installed there. F5's base model (1.3 GB) may be downloaded once more.

## 0.21.6 (2026-12-29)

### Clearer `make sheet`, and one way to read `config.env`
- `make sheet` words its output differently, and says what to do next when it can't make the sheets. `every=` also takes decimals.
- If a setting appears twice in `config.env`, the last line always wins, and an empty environment variable no longer hides the value in the file. Before, both depended on the command.

## 0.21.5 (2026-12-29)

### Only checked narration is used
- A narration run that stopped before the check could leave unchecked or failed lines in `.work/<n>/voice/`, and the next run used them as if they had passed (#128). New audio now stays in a separate folder until its line passes. Each line in `voice/` has a small `<key>.check.json` beside it, and a line without one is generated again.
- The final `make render`, here or with `where=remote`, and `explainer assemble` now stop and name the lines that have no checked audio. Before, a Manim video was finished with silence in their place. Drafts still work without audio.
- **After updating:** run `make deploy-gpu` once if you narrate on a GPU machine; until then, narration there stops without saving anything. Videos still in `.work/` are narrated again once, because their lines have no record. Takes you chose with `make redo` keep their number.
- Quotes and trailing comments in `config.env` are now read the same way everywhere. Before, `EXPLAINER_VOICE=kokoro:af_heart # my voice` gave some steps a different voice name, so they didn't find the narration.
- The README now says how retries work: up to two new takes with a GPU voice, none with Kokoro, which always makes the same audio.

## 0.21.4 (2026-12-29)

### `make voice-process` runs that stop partway
- A run that stopped partway could leave sessions it had already finished out of `manifest.csv`, so training skipped their clips without a warning (#112). The manifest now has the rows of every finished session, and sessions the run didn't reach keep theirs. If the manifest is missing or unreadable, those rows come from each session's `rows.json`, unless one of its clips has changed since.
- If `ffmpeg` or DeepFilterNet fails while a recording is still being copied, the recording is denoised again, up to three attempts in all (#113). Before, the run stopped at the first failure. If the recording didn't change, it still does.
- When DeepFilterNet fails, the message always includes its exit code, so a killed tool is no longer mistaken for its last warning (#113).
- If DeepFilterNet isn't installed, the run stops and says to run `make models training=1` instead of ending in a traceback (#113).
- The first run after this update rebuilds every session, because `process.py` changed, but doesn't denoise unchanged recordings again if you're coming from 0.21.2 or later.

## 0.21.3 (2026-12-27)

### Clearer `make voice-process` errors and counts
- When DeepFilterNet can't denoise a recording, the run now stops with the session, the recording and what the tool printed, or its exit code if it printed nothing (#108). Before, it ended in a traceback that named only a temporary file.
- A recording replaced while it was being denoised could have the new take's audio cleaned but recorded as the old take's, so putting the old take back cut its clips from the wrong audio (#109). The recording is now denoised again straight away if it changed; if it changes during three attempts in a row, the run stops, names it and leaves the old cleaned file as it was. A cleaned file already mixed up this way isn't detected: if you put a take back after replacing it during a run, delete its file from `voice_kit/cleaned/<session>/` once.
- The last line, "N of M clips verified for training", counts only sentences that have a clip in its total; before, it also counted `MISSING` ones (#110). Clips marked `CHECK` or `TONE` still count.
- The first run after this update rebuilds every session, because `process.py` changed, but doesn't denoise unchanged recordings again if you're coming from 0.21.2.

## 0.21.2 (2026-12-27)

### Replaced recordings are always denoised again
- `make voice-process` could cut clips from the cleaned audio of a recording you had since replaced, mark them `OK` and keep them on later runs; `fresh=1` cut them from the same old audio (#102). It happened when the new file had an older date and `rows.json` was missing or unreadable, or when a take was put back after a run that stopped partway or during which it had been replaced. Each cleaned file now has a `<recording>.source.json` beside it that records which recording it came from, and is reused only while both files still match it.
- The first run after this update denoises every recording once more, which also repairs wrong clips from earlier runs. After that, unchanged recordings are not denoised again, including with `fresh=1`.
- The "unchanged, N clips reused" message counts only sentences that have a clip; before, it also counted `MISSING` ones.

## 0.21.1 (2026-12-24)

### Skills ask first
- `make-explainer-video`, used outside a checkout, now asks only whether it may clone and set up the project. Who the video is for, its style and its outline are agreed afterwards, in the conversation from `docs/agents/baseline.md`; before, it proposed them all up front.
- `privacy-check` (maintainers): when the owner asks for details from their private notes to be shared, it shows the exact text and waits for a yes before sending it.
- `sync-agent-docs` (maintainers) no longer quotes numbers that can go stale.

## 0.21.0 (2026-12-19)

### The agent asks before it writes
- Making a video now starts with a conversation, one question per message (#92, #97): how the topic should be explained, described as what you'd see and hear, with a recommendation and no tool names; then 4 to 6 multiple-choice questions on what you already know, which you can skip. The agent describes the whole video back until you say yes, then picks Manim, Remotion or voice-over itself. For someone else or a general audience it states an assumed level instead. The result is saved in `.work/<n>/baseline.md`. The steps are in `docs/agents/baseline.md`.
- The script is planned from that baseline (#93) and always written by a subagent, following `docs/agents/script.md`: one video built up from first principles, a one-line recap for what you know, most of the time on what you don't. You review the outline next to the baseline before any visuals are built.
- False beliefs are stated and broken where they come up in the build-up, just before the right idea (#94).
- `make new` accepts a `.work/<n>/` that holds only `baseline.md` and `narration.md`; for Remotion and voice-over, `narration.md` becomes `script.md`. An unknown `style=` is now refused before any folder is created.

### Questions on screen
- A video can put a question to the viewer, with lettered options and a few seconds of silence, before the part that answers it (#96): `self.ask(question, options)` in Manim, and `asks(options)` from `src/Question.tsx` in Remotion. Agents use it only where the topic benefits. **Remotion projects made before this version** need `src/Question.tsx` from `templates/remotion/`.

## 0.20.0 (2026-12-16)

### Faster `make voice-process`
- Unchanged sessions are skipped (#62): each session's manifest rows are cached in `voice_kit/cleaned/<session>/rows.json` and reused until its script, recordings, cleaned audio or clips change, or the source of `process.py`, `take_check.py` or `explainer/words.py` does. `make voice-process fresh=1` rebuilds every session. The first run after this update rebuilds them all.
- Within a session, all recordings are transcribed in one `whisper-cli` call, and clips are verified in one call per round of takes, instead of one call (and one ffmpeg resample) per clip. The same takes are chosen; `heard` can differ in punctuation, capitals or an occasional word, because clips are now decoded with timestamps, as narration is.
- An interrupted run no longer leaves half-written cleaned audio or a partly replaced set of clips that counts as finished: a session's rows leave `manifest.csv` before its clips are replaced, so an old sentence is never paired with new audio. A recording replaced by an older file is denoised again.
- Clips a session no longer produces move to `voice_kit/cleaned/<session>/retired/` instead of staying in `clips/`, and sessions that share a number, and so overwrite each other's clips, get a warning.
- Removed `explainer.words.transcribe`, which only `process.py` used.

## 0.19.0 (2026-12-16)

### Draft only the lines you changed
- `make draft video=<n> from=12 to=15` drafts only those narration lines, in Manim and Remotion (#54). Lines count from 1 and `to=` defaults to `from=`. For `examples/attention`, lines 30–34 take about 10 s instead of 26 s for the whole video. A range past the end is an error that names the number of lines.
- Manim counts `self.vo()` calls, so repeated and looped lines each have their own number. A partial Manim draft is silent; a partial Remotion draft keeps its narration in sync.

## 0.18.0 (2026-12-16)

### Chapters, transcripts and subtitles with every video
- Every finished video now comes with a YouTube-ready chapter list, a transcript and subtitles made from its script (#66). `make render` writes `output/<n>.chapters.txt`, `output/<n>.transcript.txt` and `output/<n>.srt` next to the mp4 (Manim and Remotion); `make voiceover` adds `chapters.txt` and `transcript.txt` to `output/<n>/`.
- Chapters come from `##` headings in `script.md`, or from the new `self.chapter("Title")` in a Manim scene. A single warning says which of YouTube's rules they break (at least 3 chapters, each at least 10 s); it never fails the render. A script without chapters gets no chapter file and no warning.
- Manim runs write `timeline.json` (the voice-over format) and `chapters.json` to `.work/<n>/`.
- New command `explainer finalize <video> <mp4>`, the last step of `make render` before the cleanup. If it fails, the render fails and `.work/<n>/` is kept.
- `explainer.voice.parse_script` now also returns `{"heading": title}` entries for `##` headings; code that reads its entries should skip those without `text` or `pause`.

### Vertical and 4K output
- `make draft`, `make render` and `make finish` take `format=landscape|vertical`, and `make render` and `make finish` take `quality=1080|4k`, for Manim and Remotion, locally and with `where=remote` (#67; the remote path is untested). Vertical is 1080×1920, 4K is 3840×2160 or 2160×3840, always at 30 fps. Outputs sit side by side: `<n>.mp4`, `<n>.vertical.mp4`, `<n>.4k.mp4`, `<n>.vertical.4k.mp4`. Other values stop the run before anything renders.
- Manim's frame follows the format (8×14.22 units in vertical), so nothing is stretched. The layout check has a vertical safe area with room for the buttons and captions phone apps draw, and its warnings name the area.
- The Remotion template sizes itself from `format` and gets its margins from `useSafeArea()`; its titles now use 100 px side margins instead of 160. **Remotion projects made before this version** need `src/Root.tsx`, `src/Video.tsx` and `src/timeline.ts` from `templates/remotion/` to render vertically.
- Each render's size and frame rate are checked. A mismatch fails the render, keeps `.work/<n>/` and moves the mp4 there as `wrong-size.mp4`, so a Remotion project with its own size or frame rate in `src/Root.tsx` no longer renders through `make render`.
- `make sheet` without `file=` picks the newest of all a video's outputs and drafts.

## 0.17.4 (2026-12-16)

### Chatterbox reference prepared once per batch
- `voice_kit/engines/chatterbox_gen.py` loads, resamples and embeds the reference once for a batch instead of once per line (#86), and again only when an item uses a different reference. Audio is byte-identical for the same seed, reference and settings, so cached lines stay valid. It saves up to about 0.1 s per line on a desktop GPU, where the reference was already quick to prepare; the rest of a batch's time is loading the model and generating speech. Run `make deploy-gpu` to update the GPU host.

## 0.17.3 (2026-12-12)

### Chatterbox narration with untagged reference clips
- Chatterbox narration no longer stops with `AttributeError: module 'numpy' has no attribute 'trapezoid'` when a reference clip in `voice_kit/clips/manifest.csv` has no `tone` value (#77). The tone check in `voice_kit/take_check.py` integrates with `scipy.integrate.trapezoid`, which works on the NumPy 1.26 that the Chatterbox environment resolves, instead of `np.trapezoid`, which needs NumPy 2. The measured values are identical.

## 0.17.2 (2026-12-11)

### Pronunciations
- 5 new entries in `explainer/pronunciations.json` for drift-monitoring terms: KS, KL and PSI, read as written, and respellings for Wasserstein ("vasser stine") and chi ("kai").

### Docs
- `docs/TECH_NOTES.md` gives the measured Manim draft time for `examples/attention` (about 25 s, not 2 min) and the reason drafts use `--disable_caching`: a warm partial-movie cache made the draft slower (31 s), not faster.

## 0.17.1 (2026-12-11)

### Building whisper-cli on Linux and WSL2
- `README.md` now lists `cmake` and `build-essential` for Linux and WSL2, gives the commands to build `whisper-cli` from whisper.cpp, and says how to build it with CUDA (`-DGGML_CUDA=ON`) for faster transcription.

## 0.17.0 (2026-12-11)

### Faster narration checks
- Each line is transcribed once (#48): a new `transcribe` stage (`voice_kit/transcribe.py` locally, the first step of `check_pending.sh` on a GPU worker) caches Whisper's output as `<key>.whisper.json` next to the wav in `voice/`, and the leak trim, verification and word timings read it instead of running Whisper again. A trimmed line is transcribed again, and retranscribing a line removes its stale `<key>.words.json`. `trim_leak.py` now takes `<pending> <voice_dir>` and works in place.
- A batch is transcribed in one `whisper-cli` call (#49), so the model loads once (twice when lines were trimmed). Wavs go in as they are, with no 16 kHz resample, and verification uses the same no-fallback (`-nf`) transcript as word timing. Whisper no longer needs ffmpeg.
- Kokoro generates lines in a pool of worker processes (#53), each onnxruntime session fixed at 2 threads, with a progress bar. `KOKORO_JOBS` (environment or `config.env`) overrides the worker count. Newly generated Kokoro lines may differ in the last bits from those made by older versions; cached lines keep their keys and aren't regenerated.
- `explainer level` levels loudness with a gain and a true-peak limiter instead of ffmpeg `loudnorm` (#56), stops once a line is within 0.1 LU of -16 LUFS, and levels lines in a thread pool: about 2.7 times faster on 43 test files, with no loss in quality.

## 0.16.0 (2026-12-11)

### Per-stage timings
- `make narrate`, `make voiceover` and `make render` end with a per-stage timing line (for example `narrate timings: collect 0.8s · generate 2.5s (2 lines) · trim 6.1s (2 lines) · verify 4.8s (2 lines) · level 1.0s · words 5.4s · assemble 0.9s · total 22.3s`), so `make finish` logs the split for each video too. On the GPU host, `transfer` (rsync and ssh) is timed apart from the work there (`generate`, `check`, and `upload`, `render` and `download` for remote renders).
- Each run appends one JSON record (stages, seconds, line counts, engine, compute backend, retry attempt, exit status) to `.work/<n>/timings.jsonl`, for comparing runs; `CONTRIBUTING.md` describes how to benchmark a change with it.
- Added `explainer timings`, `scripts/timings.sh` and `scripts/timed.sh`.

## 0.15.1 (2026-12-11)

### Failed narration lines are really regenerated
- Each narration batch now generates into an empty raw folder (`voice_kit/generated/<name>_raw/` locally, `$GPU_DIR/generated/<name>_raw/` on the GPU host), so a line whose audio was removed after failing verification gets a new generation on the next run instead of re-checking the same cached audio. The raw folder only holds the current batch, so only that batch is copied back from the host.
- The GPU host's raw folder, checked folder and pending file are removed once checked lines are copied back, and the local raw folder when narration ends; `scripts/cleanup.sh` also removes any left over from older runs. An interrupted narration no longer resumes from lines generated but not yet verified.
- A narration engine that exits with an error now stops `make narrate` with the engine's last 20 lines of output, instead of being hidden and showing up only as `MISSING` lines.
- `COMPUTE=local` with `GPU_RUNTIME=docker` no longer copies the generated folder onto itself.

### Voice core tests
- Added unit tests for the voice core (`tests/test_voice.py`, `tests/test_words.py`, `tests/test_loudness.py`): script parsing, pinned `line_key` hashes (so an accidental cache-key change fails CI), pronunciation swaps per engine, pending items, takes and cached lines in `tts`/`collect`, `assemble` timing, subtitles and captions, word alignment, and loudness correction and limiting on synthetic audio. They need no models, ffmpeg or Whisper, and run in about two seconds.
- CI's inline script-parsing step moved into the test suite.

## 0.15.0 (2026-12-08)

### Voice tone validation
- Added spectral tone validation (`take_check.py` / `make record`): measures 200–500 Hz low-mid energy against 2–8 kHz presence energy on active speech frames using pitch-adjusted thresholds derived from the 28 bundled English Kokoro voices, adding `tone` (`ok`, `warn`, `block`), `tone_db`, and `pitch_hz` to `.qc.json` reports and suggesting mic placement fixes (hand-span or more distance, off-axis angle, away from walls/corners, mic low-cut) when a take is boomy.
- `make voice-process` (`voice_kit/process.py`) runs the tone check on each denoised clip, records `tone` and `tone_db` in `manifest.csv`, and reports how many clips sound boomy; `make train` lists them by session.
- The check only reports for now: a boomy take or clip is a warning, isn't excluded from training, and doesn't stop `make train`. Its limits come from synthetic voices; once they're calibrated on real close-mic recordings, `TONE_ENFORCED` in `take_check.py` turns on blocking takes, a `TONE` status that excludes clips, and refusing to train when half or more fail.
- The pitch adjustment raises the limit for higher voices (+3.5 dB per octave above 150 Hz), since their fundamental falls inside the 200–500 Hz band.
- `refs.build_ref` and `eval_ckpts.py` warn when a reference clip fails the tone check. `eval_ckpts.py` and `score_dir.py` report tone scores and verdicts per checkpoint and per sample, and `score_dir.py` now builds its real-clip centroid from `manifest.csv` instead of `s*.wav`.
- `eval_ckpts.py` now builds its reference with `refs.build_ref`, which ends it with 1.0 s of silence instead of 0.35 s, so its similarity and pitch scores aren't comparable with scores from earlier runs; re-score older checkpoints to compare them.
- `refs.build_ref` explains which reference id has no recorded file, instead of raising a bare `KeyError`.
- The pitch estimate behind the tone check uses an FFT autocorrelation, so it stays fast on long takes. `scipy`, which the tone check imports, is now declared in the GPU environment (`gpu/pyproject.toml`).
- Added tests for `measure_tone`, the pitch estimate and `validate_training_manifest` on synthetic tones (`tests/`, `uv run pytest`); `make check` and CI run them.
- Added `-D` (`--compensate-delay`) to `deep-filter` in `voice_kit/process.py` and `voice_kit/record.py`, and updated recording tips in `voice_kit/README.md`, `voice_kit/new_session.py`, `voice_kit/sessions/02_general/script.md`, `docs/TECH_NOTES.md`, and `docs/agents/voice-model.md`.

## 0.14.0 (2026-12-07)

### Kaggle training backend
- Added `COMPUTE=kaggle` (`voice_kit/kaggle_job.py`, `scripts/compute.sh`) for training-only runs on Kaggle's free GPUs. `make train` uploads the verified clips in `voice_kit/clips/` as a private dataset, waits until Kaggle has processed it, and pushes a private kernel on a T4. The kaggle CLI is pinned (2.2.5, through `uvx`).
- The kernel fetches the F5 vocabulary, trains, and exports each checkpoint to `trained_<update>.pt` as soon as it's saved, deleting the 5.4 GB `model_<update>.pt`, so a run stays under Kaggle's 20 GB output limit. It stops itself after 10 hours, right after a `model_last.pt` save; `make train` then pushes a follow-up kernel (`-r2`, `-r3`, ...) that attaches the previous run's output and resumes. The resume path is untested against a real session cap.
- `make train-status` shows each run's status. `make train-eval` downloads only the exported checkpoints and vocabulary, once, and scores them locally in the `gpu/` environment.
- Documented Kaggle's non-commercial personal-use terms, the private dataset upload, the API token location (`~/.kaggle/kaggle.json`, or `KAGGLE_USER` in `config.env`), and the phone verification that kernels with internet access need, in `voice_kit/README.md`, `docs/TECH_NOTES.md`, and `docs/agents/voice-model.md`.

## 0.13.0 (2026-12-07)

### Optional Docker GPU worker
- Added `gpu/Dockerfile`, `gpu/.dockerignore`, and `GPU_RUNTIME=docker` in `scripts/compute.sh` / `scripts/config.sh` so `COMPUTE=local` and `COMPUTE=ssh` can run narration engines, F5 training, and evaluation inside `docker run --gpus all` containers with isolated per-engine environments (`/opt/vk/venv` and `/opt/vk/engines/<engine>/venv`).
- Documented Linux NVIDIA Container Toolkit, Windows Docker Desktop WSL2 backend (including Docker Desktop licensing), and macOS native Metal behaviour in `README.md`, `voice_kit/README.md`, `docs/TECH_NOTES.md`, and `docs/agents/voice-model.md`.
- Containers run as your user (`--user $(id -u):$(id -g)`), so files they write to `generated/`, `ckpts/`, `train_data/` and the logs aren't root-owned; the Hugging Face cache volume moved to `/cache/huggingface`.
- The image builds from `gpu/` only, so deploys no longer send checkpoints, clips and models to the Docker daemon. uv and whisper.cpp are pinned, and `whisper-cli` is built with CUDA, so verification runs on the GPU as it does natively.
- Chatterbox works under `GPU_RUNTIME=docker`, `make train-eval refs=...` is honoured in local Docker mode, and setup says so when `docker` is missing. Training runs in a container named `explainer_train_mine_<version>`.

## 0.12.0 (2026-12-07)

### Local CUDA backend
- Added `COMPUTE=local` in `scripts/compute.sh` so Linux machines with an NVIDIA GPU can run narration, training (`make train`, `make train-status`), and evaluation (`make train-eval`) directly in `voice_kit/` without `GPU_HOST` or SSH.
- `make deploy-gpu` (`COMPUTE=local`) sets up the local worker and engine environments in `voice_kit/`, fetches the F5 vocabulary, builds `whisper.cpp` unless a CUDA-enabled `whisper-cli` is already installed (on a CUDA machine, a CPU-only `whisper-cli` on `PATH` no longer skips the build, for SSH hosts too), links each engine's script into its environment (so Chatterbox runs locally), and verifies the detected CUDA device. It stops with a clear message when no NVIDIA GPU is found, and every `COMPUTE=local` verb except `info` refuses to run on anything but Linux.
- `make narrate` with Kokoro now runs its trim and verification steps in the main project's environment explicitly, so the GPU worker project that `COMPUTE=local` places in `voice_kit/` isn't picked up.
- A failed generator run under `COMPUTE=local` no longer aborts `make narrate`; the lines it didn't produce fail verification and are retried, as with SSH.
- Removed hard-coded `python3.12` paths in `scripts/compute.sh` and `voice_kit/train.sh` in favour of dynamic `sysconfig` / `importlib.resources` lookups.

## 0.11.0 (2026-12-07)

### Windows support via WSL2
- `make check` now detects WSL2, reports the exposed Windows NVIDIA GPU via `nvidia-smi`, and reminds you if the repo is under `/mnt/` instead of the WSL filesystem.
- Added `.gitattributes` enforcing LF line endings on `*.sh` and `Makefile`.
- Documented WSL2 setup in `README.md`, `voice_kit/README.md`, and `docs/TECH_NOTES.md`: Windows-only NVIDIA driver, cloning under `~/...`, TeX Live and Node inside WSL, Windows/WSLg recording paths, and RTX 50-series (Blackwell) PyTorch/CUDA notes.

## 0.10.1 (2026-12-07)

### Pronunciations
- 46 new entries in `explainer/pronunciations.json` for inference and ML terms: number formats (FP4, FP8, FP16, BF16, E4M3, INT8, MXFP4, MXFP8, NVFP4, GGUF), GPUs and interconnects (H100, B200, HBM, SRAM, NVLink, NVSwitch, InfiniBand, NVIDIA), parallelism labels (TP8, PP2, EP16), tools and methods (FlashAttention, TensorRT, Dynamo, Mamba, EAGLE, Medusa, n-gram, MoE), model and architecture names (Qwen, RoPE, ALiBi, BERT, BLOOM, T5, MLP, ReLU), and common acronyms (API, SQL, RAM, SSD, AI, ID, LM, FLOP, FLOPs). The inference terms were checked with Kokoro and Whisper; Kokoro reads most as written, so among them only MoE, NVSwitch, GGUF, FLOPs and TensorRT have respellings.

## 0.10.0 (2026-12-06)

### Pronunciations
- A pronunciation entry can now give a different spoken form per voice engine: `"vLLM": {"*": "vLLM", "chatterbox": "vee el el em"}`. Kokoro reads vLLM, KV and SGLang correctly as written, and the respellings a Chatterbox clone needs made Kokoro sound choppy. Plain entries (`"GPU": "GPU"`) still apply to every voice. The table now has per-voice entries for vLLM, SGLang, KV, PagedAttention and RadixAttention, and new entries for JSON and KB. Lines whose spoken text changes for a voice are regenerated on the next narration.

## 0.9.0 (2026-12-06)

### Pronunciations
- The agent writing a video now fills in pronunciations; you don't edit `explainer/pronunciations.json` yourself. `make names video=<n>` lists the script's acronyms and mixed-case names that have no entry, without narrating anything, so the agent can add them before handing the script over and you can run narration and rendering on your own. If a name is still missing, `make narrate` and `make voiceover` stop before generating anything, instead of warning after narrating.

## 0.8.3 (2026-12-06)

### Remote rendering
- Remote Remotion renders from a Mac work again. The render copied the Mac's `package-lock.json` to the Linux host, and a lockfile written on macOS records only the macOS build of platform-specific packages (npm/cli#4828), so the render stopped with "Cannot find native binding" for `@rspack/binding`. The lockfile is no longer copied; `package.json` pins exact versions, and the host installs its own platform's builds.

## 0.8.2 (2026-12-06)

### Remote rendering
- Remote Remotion renders no longer fail silently when the lockfile pins a package version newer than the GPU host's npm cache knows. The host ran `npm install --silent --prefer-offline`, which trusted its stale version list, stopped with `ETARGET`, and printed nothing. It now retries online when the offline-first install fails, and shows npm's errors.

## 0.8.1 (2026-12-06)

### Pronunciations
- Word timings for lines generated on the GPU host now use the script's spelling. They were built from the respelled text, so a line saying "vLLM" had word timings and captions reading "vee el el em", and a Manim cue on "vLLM" fell back to an estimate. Run `make deploy-gpu` once to update the host. To fix narration made with 0.6.0 to 0.8.0, delete the `.words.json` files of lines that contain a respelled name and run `make narrate` again; the audio is reused.

## 0.8.0 (2026-12-06)

### Working folder
- Everything for a video you're making now lives in one hidden, git-ignored folder, `.work/<name>/`: the script, scene code, Remotion's `src/` and config, narration (`voice/`), Manim's `media/`, drafts, contact sheets, `finish.log` and Remotion's public folder. It replaces both `videos/<name>/` and `build/<name>/`, so the repo root shows only `output/` besides the repo's own files. Every command still takes `video=<name>`; `make new` scaffolds into `.work/<name>/`.
- Working files are temporary. When a final render succeeds (`make render`, locally or with `where=remote`; `make voiceover` for a voice-over video; `make finish`), `.work/<name>/` is deleted and only `output/<name>.mp4` (or `output/<name>/`) remains. It checks that the result exists and isn't empty first, and prints what it removed. Add `keep=1` to keep the working files while you're still changing a video; a failed render deletes nothing. Drafts, `make narrate`, `make studio`, `make redo` and a Remotion video's `make voiceover` never delete anything. Changing a finished video means making it again.
- `make finish` takes `keep=1` too. A video's `finish.log` is in `.work/<name>/`, so it stays when that video fails and goes with the folder when it succeeds.
- `make sheet` also works on a finished video: with no `.work/<name>/`, it sheets `output/<name>.mp4` into a temporary folder.
- The npm workspace for Remotion videos is now `.work/*`, and Remotion runs with `.work/<name>/` as its entry, config and public folder. Remote renders copy `.work/<name>/` to the job folder (without drafts, sheets, logs and Manim's `media/`) and delete the local folder only after the mp4 has been copied back.
- `make migrate` moves videos from `videos/<name>/` and `build/<name>/` into `.work/<name>/`, without regenerating narration: it prints each move, skips (never overwrites) anything that already exists in `.work/`, then removes the emptied `videos/<name>/`, `build/<name>/`, `videos/` and `build/`. Videos from before 0.7.0 still migrate, straight to `.work/` and `output/`. It then replaces a root `package-lock.json` that still lists `videos/` paths and reinstalls the shared `node_modules/`. Run it once after updating; commands on a video still in `videos/` tell you to.
- `explainer.voice.build_dir()` is now `work_dir()`, returning `.work/<name>/`.

## 0.7.1 (2026-12-06)

### Repository layout
- `make migrate` now sets up the shared Remotion `node_modules/`. It used to install while each video still had its own packages, so npm kept them in each video, and the migration ended with "the shared node_modules/ has no Remotion". It now moves the per-video copies (and a root `package-lock.json` that points at them) to the Trash first, then installs once at the root, and stops with an error if Remotion is still missing.

## 0.7.0 (2026-12-06)

### Output and file layout
- Finished videos go to `output/<name>.mp4`, and `make render` prints the path, locally and with `where=remote`. A voice-over's `voiceover.wav`, `timeline.json`, `subtitles.srt` and `captions.json` go to `output/<name>/`. Before, the final file was in `out/<name>.mp4` for Remotion and deep inside `media/videos/<name>/1080p30/` for Manim.
- `videos/<name>/` now holds only what you write: the script, the scene `.py`, Remotion's `src/`, `package.json` and config. Everything generated moves to `build/<name>/`: narration (`voice/`), word timings, Manim's `media/`, drafts, contact sheets (`sheets/`), `finish.log`, and Remotion's public folder (`build/<name>/public/`, passed with `--public-dir`). `build/` and `output/` are git-ignored.
- Python no longer writes `__pycache__/` into `videos/` (`PYTHONDONTWRITEBYTECODE=1`).
- Remotion videos share one `node_modules/` at the repo root through an npm workspace over `videos/*`, and Remotion now runs from the repo root, so its headless browser and bundler cache are shared too. Each Remotion video used to carry about 850 MB of its own. Keep your own images in `src/` and import them; the public folder holds only generated files now. The template's `npm run studio` and `npm run render` scripts are gone; use `make studio` and `make render`.
- `make migrate` (or `make migrate video=<name>`) moves videos made before this release into the new layout, without regenerating narration: it only moves files, skips anything whose destination already exists, prints each move, and moves each Remotion video's own `node_modules/` to the Trash once the shared one is installed. Run it once after updating, then `make narrate` or `make voiceover` should report all narration as cached.
- Remote rendering (`scripts/compute.sh render`) copies the narration from `build/<name>/` (Manim) or the public folder and root workspace files (Remotion) to the GPU host, and copies the result back to `output/<name>.mp4`.

## 0.6.0 (2026-12-06)

### Pronunciations
- `explainer/pronunciations.json` fixes how the voice says names, for every video. Write "vLLM" in the script and the voice says "vee el el em", while subtitles and captions still show "vLLM". Before, scripts spelled names letter by letter ("V L L M"), which the voice read as choppy separate letters, and every script had to repeat the respelling. It starts with entries for vLLM, SGLang and KV, plus CPU, GPT, GPU, LLM and LRU, which sound right as written.
- `make narrate` and `make voiceover` list acronyms and mixed-case names in the script that have no entry yet, so you can check them before publishing.
- Verification accepts what Whisper hears against either the spoken form or the script text, so respelled lines no longer fail. Run `make deploy-gpu` once to update the checks on the GPU host.
- Changing an entry regenerates only the lines that contain the name.

### Narration loudness
- Short narration lines are now levelled to -16 LUFS like the rest. `loudnorm` measures loudness over 3 seconds, so short lines such as "Queries ask." (and some peak-heavy longer ones) could land up to 3.5 LU off target and stand out from their neighbours. Each line is now measured again after `loudnorm` and corrected to within 1 LU, with true peaks held at or below -1.5 dBFS and line lengths unchanged. Lines that are still off target are re-levelled on the next `make narrate`, without regenerating anything; then render again.

## 0.5.0 (2026-12-06)

### Narration loudness
- Narration is levelled to -16 LUFS, the usual web loudness, with ffmpeg's `loudnorm` (`explainer level`, run by `make narrate` and `make voiceover`). It used to be left at whatever level each voice produced, often far quieter than other videos. Lines already levelled are skipped and line lengths don't change, so rerunning `make narrate` levels an existing video without regenerating its audio; then render again.

## 0.4.1 (2026-12-06)

### Repository layout
- `videos/` is git-ignored as a whole, so the videos you make stay local and `git status` stays clean. The per-file rules for Remotion's generated `public/` files are gone, including the bundled fonts that `make new` and `make voiceover` copy into `public/fonts/`, which were showing up as untracked.
- The two examples moved to `examples/attention/` and `examples/hello_voiceover/`; copy one into `videos/` to build it (the README shows the commands). The CI parsing test, playbooks, `docs/STYLES.md` and `README.md` point to the new paths.

## 0.4.0 (2026-12-06)

### Releases
- `make bump part=patch|minor|major` (or `version=X.Y.Z`) raises the version in all four manifests and turns the changelog's `Unreleased` entries into a dated section; merging the PR releases it. It refuses an empty `Unreleased` section or a version that isn't newer. `AGENTS.md` and `CONTRIBUTING.md` make the bump part of every PR with user-facing changes.
- The changelog now dates 0.3.0, whose entries had stayed under `Unreleased`.

### Batch runs
- `make finish video="<n> <n>" [where=remote] [fresh=1]` narrates, verifies and renders each video in turn (voice-over videos stop after narration). It prints a progress header and elapsed time per video, writes `videos/<n>/finish.log`, and ends with the list of failures.
- `AGENTS.md`: for long, decision-free jobs (`make deploy-gpu`, `make finish`, training), agents hand the user one command to run in their own terminal and wait to hear it finished, then read the log once, instead of polling. Polling a long job costs tokens on every check.

### Remote rendering
- Python is pinned (3.13 for the main project, 3.12 for the GPU engines) with `requires-python` in each `pyproject.toml`. Without the pin, uv picked whichever Python was newest on the machine, so environments differed between hosts.
- Scripts run Python only through `uv run`; the Makefile and scripts stop with an install link when `uv` is missing, locally or on the GPU host.
- Narration retries failed lines with new takes, up to `NARRATE_RETRIES` times (default 2), before reporting them. Kokoro failures still stop at once, since rerunning gives the same audio.
- Narration and checking show progress bars (generate, trim, timings, verify) instead of one line per sentence.
- `make render video=<n> where=remote` renders on the GPU host (any SSH host, including Linux in WSL2) and copies the mp4 back, so the local machine stays free. Without `where=`, rendering stays local. Each render runs in a fresh folder on the host, deleted afterwards (stateless); only uv's and npm's download caches persist. `RENDER_DIR` in `config.env` sets the parent folder.
- Narration made on the GPU host is also trimmed, timed and verified there (`compute.sh check`), instead of running Whisper on the local machine. `make deploy-gpu` builds whisper.cpp on the host (with CUDA when `nvcc` is found) and downloads its model. Kokoro narration is still checked locally.
- The Manim and Remotion playbooks ask where to render when `GPU_HOST` is set, unless the user already said.
- **Bundled fonts:** `explainer/fonts/` holds TeX Gyre Heros and Pagella (with Pagella Math), Inter and JetBrains Mono NL, all free to redistribute (licences alongside). Manim registers them on import and uses Heros for `Text` by default; `SERIF` and `MONO` name the others. Remotion projects load them from `public/fonts/` through `src/fonts.ts` before rendering, with Inter as the sans. Every machine now renders the same fonts with nothing to install: Palatino, Helvetica Neue and Menlo exist only on macOS, so Linux hosts silently swapped them out. Manim's fonts have no contextual substitutions, because Manim can't switch them off and its glyph check rejects text such as `->` that Inter and JetBrains Mono draw as one arrow.
- Remote Manim renders hide `SyntaxWarning`s, which `pydub` raises for its regex strings under Python 3.13 (a bug in that library; Python raises them while compiling, before a module filter can match), which the fresh environment printed on every render.
- Remote Manim renders check for the Pango and Cairo headers before installing, and name the packages when they're missing: `manimpango` publishes no Linux wheels and compiles on install.
- The README lists what the host needs for each style, including the headless-browser libraries a minimal WSL2 Ubuntu lacks.
- The agent-docs review on PRs runs on every push, not only when the PR is opened; a newer push cancels a review still running. The `recheck-docs` label runs it again without pushing.

### Evaluation references
- `make train-eval … refs=<id>+<id>` chooses the reference clips; they were hard-coded to session 01's `s02+s05`. Scoring compares against the verified scripted clips in the manifest instead of files named `s*.wav`, so sessions after 01 work.

### Deterministic clip checks
- Machine-specific notes live in `AGENTS.local.md` (git-ignored), which `AGENTS.md` tells every agent to read first; Claude Code users symlink `CLAUDE.local.md` to it.
- `CLAUDE.md` is now a symlink to `AGENTS.md`, so every agent reads the same file. Its two Claude-specific lines (the skills and `CLAUDE.local.md`) moved into `AGENTS.md`'s "Where things are" table.
- `make voice-process` verifies every clip: it transcribes the cut clip again and requires it to match its sentence (numbers exactly, first and last words equal). Mismatches, misreads and clips that caught part of the next sentence become `CHECK`, with what the clip says in `heard`.
- Clips are cut in the longest silence near each sentence boundary, using Whisper's DTW word times, instead of fixed padding around rough timestamps. Free talk is cut by sentence the same way.
- Text normalisation spells out `$` amounts, `%`, ordinals, decimals, negative numbers, ratios, times, `km`/`m`, `Dr`/`Prof` and years, so `CHECK` means a real mismatch rather than Whisper writing digits. Narration verification uses the same rules.
- Whisper runs without temperature fallback (`-nf`), so reruns give identical results.
- Training uses only verified clips (`OK`, `FREE`); `CHECK` clips were trained on before.
- Fixed: `EXPLAINER_VOICE=… make narrate` was ignored because the Makefile loaded `config.env`, which overrode the environment. The Makefile no longer loads it; the scripts and Python already read `config.env` with the environment taking precedence.

### Style choice and platform docs
- **Choosing a style:** agents use the style the user names, and otherwise ask them to choose between Manim, Remotion and voice-over (with a recommendation) instead of picking one. `make new` without `style=` shows a menu in a terminal and fails with the list of styles when run non-interactively; it no longer defaults to Manim.
- **Diagrams:** the README's "How it works" shows all three styles and the local Kokoro voice. The architecture diagram in `docs/TECH_NOTES.md` covers the Kokoro path and script-based styles, and the voice lifecycle diagrams include `make record` and its quality check.
- **Platforms:** the README lists macOS and Linux as supported local machines, with install commands for each, and Windows (through WSL2) as planned in #8. A Windows PC running Linux in WSL2 works as the GPU host (tested in #13), and `make train-status` now finds `nvidia-smi` there (WSL keeps it in `/usr/lib/wsl/lib`, off the SSH `PATH`). It no longer claims one machine can be both the local machine and the GPU host (`COMPUTE=local` is planned). Badges list the three styles and the three voices.

## 0.3.0 (2026-12-06)

### Skills
- The plugin is version 0.3.0.
- Releases are automatic: merging a version bump to `main` makes CI tag `vX.Y.Z` and create a GitHub release.
- `record-voice-session`, a second installable skill: it guides an agent through recording a voice session with the user (handing over the recorder, reviewing each take's `.qc.json`, checking drift between takes, processing, and checking reference clips before a sync). The steps live in `docs/agents/voice-model.md`.
- Published skills (`skills/`) and maintainer skills (`.claude/skills/`) are kept apart: maintainer skills carry `metadata: internal: true`, so `npx skills` no longer offers `sync-agent-docs` and `privacy-check` to users. `make check` enforces it.
- `privacy-check` (`.claude/skills/`): before any commit, push, PR, issue or comment, search the outgoing text for details from the private notes and recordings. `AGENTS.md` points to it.

### Cross-platform recorder
- `make record` is now a Python recorder (`voice_kit/record.py`, using `sounddevice`) that runs on macOS, Linux and Windows. It replaces the ffmpeg-based `scripts/record.sh`. The command and `mic=change` are unchanged.
- It shows the take's sentences or prompt, a live meter with the -12 dB peak target, and offers playback, a cleaned preview (`c`) and retakes.
- Each take gets a quality verdict (`voice_kit/take_check.py`): OK, OK and will be cleaned, or blocked (clipping, dropouts, mic sending silence, unsteady background, or voice less than 15 dB above the background). Blocked takes aren't used. Reports are saved as `<take>.qc.json`.
- `make record ... check=1` checks an existing take, including its format, for recordings made in another app.
- Earlier and blocked takes move to `sessions/<session>/prev/` instead of `<take>.prev.wav`. `process.py` no longer turns old `freetalk_*.prev.wav` takes into clips.

### Install from any agent
- The `make-explainer-video` skill installs as a plugin in Claude Code, GitHub Copilot CLI, Codex, Antigravity CLI and Gemini CLI, and through `npx skills add` everywhere else. The README has a command for each.
- A root `plugin.json` in the Agent Plugins format (Codex, Copilot, Antigravity), `.agents/plugins/marketplace.json` (Codex) and `gemini-extension.json` (Gemini CLI) join the Claude Code manifests. The plugin is version 0.2.0 and has an icon, `assets/icon.png`.
- `make check` and CI run `scripts/check_manifests.py`, which fails when the manifests' versions or names differ.

### Compute backends
- `COMPUTE` in `config.env` chooses where GPU jobs run. It defaults to `ssh` when `GPU_HOST` is set, so existing setups keep working.
- `scripts/compute.sh` is one dispatcher with the same verbs for every backend (`setup`, `run-pending`, `train`, `status`, `eval`, `fetch`). `narrate.sh`, `make deploy-gpu` and the `train*` targets call it; it replaces `scripts/deploy_gpu.sh`.
- `voice_kit/device.py` picks CUDA, then MPS, then CPU; every engine uses it instead of hard-coded `"cuda"`. `VK_DEVICE` overrides it. A CPU fallback prints a warning, and training refuses to run on the CPU unless `VK_DEVICE=cpu`. The MPS paths (Apple Silicon) are untested.
- `make check` reports the compute backend in use; `make deploy-gpu` reports the device on the GPU host.
- `config.env` values in quotes (`GPU_HOST="myhost"`) and with a trailing comment (`GPU_HOST=myhost  # box`) work again.
- The README lists the GPU host's system packages (`rsync`, `ffmpeg`, a C compiler); a fresh host failed `make deploy-gpu` and narration without them.

### Remotion style, word timing, layout checks
- **Remotion style:** `make new name=<n> style=remotion` scaffolds a Remotion project that plays the voice-over. Each narration line becomes a `<Sequence>`, scenes are matched to lines by phrase in `src/scenes.tsx`, and the video re-times itself when the narration changes. `make studio`, `make draft` and `make render` work for it.
- **Word timing:** narration now gets per-word times from Whisper (DTW token timestamps, `explainer words`). `timeline.json` gains a `words` list, and `captions.json` holds word-level captions in Remotion's `Caption` format.
- **Word cues in Manim:** `with self.vo(...) as line:` and `line.cue("word")` start an animation exactly when a word is spoken.
- **Layout checks in Manim:** every `vo()` block warns about text outside a 0.5-unit safe margin or below `font_size` 24.
- **`make sheet video=<n>`** makes contact sheets of the newest render and prints its duration and audio track, replacing the hand-typed ffmpeg command.
- The voice-over template's "Explain the next idea." line failed Kokoro verification; it's reworded.

### Getting started without a GPU
- **Kokoro starter voice** (`kokoro:af_heart`, Apache-2.0) runs locally on the CPU and is the default for new setups, so a narrated video works on day one, with no GPU and no training.
- `make models` downloads Whisper and Kokoro (`training=1` adds the DeepFilterNet denoiser).
- `scripts/narrate.sh` generates Kokoro lines locally and only uses the GPU host for GPU engines. Voice settings passed on the command line now override `config.env`.

### AI agents
- `AGENTS.md`: a step-by-step playbook with quality gates for any coding agent. `CLAUDE.md` imports it.
- `AGENTS.md` is now a short router: the shared workflow and rules stay in it, and the Manim, Remotion, voice-over and voice-model steps moved to `docs/agents/`, loaded only when an agent takes that path. The skill points to `AGENTS.md` instead of restating it.
- `make check` runs `scripts/check_agent_docs.py`, which fails when an agent doc names a make target, argument, path or scene method that doesn't exist. The `sync-agent-docs` skill (`.claude/skills/`) re-syncs the docs; CI runs the check on every PR, and the `Agent docs` workflow has Claude run the skill in review mode when a PR opens.
- An installable skill, `skills/make-explainer-video` (`npx skills add DebankurS/explainer-studio --skill make-explainer-video`).
- A Claude Code plugin and marketplace (`.claude-plugin/`) that carries the same skill (`/plugin install explainer-studio --marketplace DebankurS/explainer-studio`).
- Example prompts in the README.

### Generic, free-talk-first voice sessions
- Reusable script packs in `voice_kit/scripts/` (core, conversational, emphasis, numbers) and 15 open free-talk prompts, all originally written and topic-neutral.
- `make session name=<n>` assembles a session that's mostly free talk (about 8 minutes) plus short packs (about 3 minutes). `02_general` replaces the unrecorded, ML-specific `02_expand`.
- `make record session=<n> take=<id>`: a built-in ffmpeg recorder with an instant level check. It confirms your system's default mic (or lets you pick another), remembers the choice, and switches with `mic=change`. Audacity is now optional.

### Retakes
- `make redo video=<n> match="<phrase>"` gives the matching lines a new take: a new seed and a new cache key, stored in `voice/retakes.json`. Only those lines are regenerated and verified. It works for both styles.
- `make narrate|voiceover video=<n> fresh=1` regenerates every line.
- Every line a video uses is recorded in `voice/lines.json`, so retakes can find it. Chatterbox now honours per-line seeds.

### CI
- Updated to Node 24 action versions (`actions/checkout@v7`, `astral-sh/setup-uv@v10.4.0`), which clears GitHub's Node.js 20 deprecation warning.

### Remote fine-tuning
- `make train`, `make train-status`, and `make train-eval` drive fine-tuning on any SSH-reachable GPU host, including rented cloud GPUs.
- GPU-host scripts no longer assume `~/voice_kit`.

## 0.1.0 (2026-11-29)

First release.

### Videos
- **Attention: queries, keys, values**: a 6½-minute Manim explainer of transformer attention, narrated by a fine-tuned voice (`videos/attention`).
- **Hello, voice-over**: a minimal example of the voice-over style (`videos/hello_voiceover`).

### Platform
- `explainer` package with a style-independent voice core (`explainer.voice`) and a Manim adapter (`NarratedScene`).
- **Voice-over style:** Markdown script → `voiceover.wav` + `timeline.json` + `subtitles.srt`.
- `scripts/narrate.sh`: one-command narration with reference-leak trimming and Whisper verification.
- `scripts/new_video.sh` and templates for both styles; `scripts/deploy_gpu.sh` for GPU-host setup.
- A `Makefile` with commands for the whole workflow.

### Voice
- Recording sessions with automatic denoising, transcription, take selection, and clip cutting (`voice_kit/process.py`).
- Versioned F5-TTS fine-tuning (`train.sh`), checkpoint export (fixing the EMA-weights issue), and scoring (similarity and pitch spread).
- Engines: F5-TTS (fine-tuned, default), Chatterbox (publishing voice), and Orpheus 3B and Dia 1.6B (experimental).
