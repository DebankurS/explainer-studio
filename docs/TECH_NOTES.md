# Technical notes

The reference for how everything works and why. The READMEs explain how to use the platform; this document records internals, formats, parameters, versions, decisions, and fixes. The state described here is as of 2026-12-06. Versions and timings are from the reference setup (a macOS local machine and a Linux GPU host); Linux local machines work the same way.

## 1. Architecture

```
┌──────── Local machine (repo, source of truth) ───────────────────────────────────────────────┐
│ Manim:                <video>.py ── manim --dry_run ── NarratedScene.vo(text)                │
│ Remotion, voice-over: script.md (one line per paragraph)                                     │
│        │ each line: checked .work/<n>/voice/<key>.wav,                                       │
│        │ made by the voice as it is now (changed.py)?  ─ yes ─► reuse                        │
│        │                                          └─ no ─► .work/<n>/voice/pending.json      │
│        ▼                                                                                     │
│ engine kokoro (default) ─► engines/kokoro_gen.py on the local CPU ─► transcribe, below       │
│ engine f5, chatterbox    ─► scripts/compute.sh run-pending ─► GPU worker (local or SSH)      │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
        │ rsync (COMPUTE=ssh) or in place (COMPUTE=local)
        ▼
┌──────── GPU host (~/voice_kit) ──────────────────────────────────────────┐
│ run_pending.sh ── f5 ──────► narrate.py (F5-TTS + trained_N.pt)          │
│                ├─ chatterbox ► engines/chatterbox/chatterbox_gen.py      │
│                └─ kokoro ───► engines/kokoro_gen.py (comparisons only)   │
│ writes <key>.wav (24 kHz, 16-bit, mono)                                  │
│ check_pending.sh (compute.sh check): transcribe ─► trim_leak.py          │
│   ─► word timings ─► verify.py (whisper.cpp, CUDA when nvcc is found;    │
│   must print [])                                                         │
└──────────────────────────────────────────────────────────────────────────┘
        │ rsync back into <n>_raw/checked/: .wav + .whisper.json + .words.json,
        │ and .check.json for the lines that passed
        ▼
┌──────── Local machine ───────────────────────────────────────────────────────────────┐
│ Kokoro lines only: transcribe.py ─► trim_leak.py ─► verify.py (must print [])        │
│ accept.py: lines that passed ─► voice/<key>.wav, then voice/<key>.check.json         │
│ level (each line to -16 LUFS; skips lines already there)                             │
│ word timings (from the cached transcript; Whisper only if it is missing)             │
│                                 ┌─► Manim: render ─► output/<n>.mp4                  │
│                                 ├─► voice-over: track in .work/<n>/track,            │
│                                 │   then explainer render ─► output/<n>/             │
│                                 └─► Remotion: track in .work/<n>/public              │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

Voice model lifecycle:

```
explainer voice record ─► sessions/NN/<take>.wav (+ .qc.json) ─process.py─► clips/ ─rsync─► train.sh vK ─► ckpts/mine_vK/model_N.pt
  (take_check.py: OK / will be cleaned / blocked)                                                        │ export_trained.py
                                                                                                          ▼
                                                              trained_N.pt ─► eval_ckpts.py ─► listen ─► EXPLAINER_VOICE (VOICE_MINE)
```

## 2. Versions

| Component | Version | Where |
|---|---|---|
| macOS | 27.2.1 | local machine |
| uv | 0.13.5 | both |
| Python | 3.13 (local machine and remote renders), 3.12 (GPU-host engines) | uv-managed, pinned by `requires-python` in each `pyproject.toml`; scripts call Python only through `uv run` and stop with an install link when `uv` is missing |
| Manim Community | 0.22.1 | local machine |
| numpy | 2.5.5 | local machine |
| TeX Live (MacTeX) | 2026, pdfTeX 1.40.29 | local machine |
| ffmpeg | 9.1 | local machine (Homebrew) |
| whisper.cpp | 1.9.6, model `ggml-large-v3-turbo.bin` (1.6 GB) | local machine (Homebrew formula `whisper.cpp`, formerly `whisper-cpp`) |
| DeepFilterNet | `deep-filter` 0.5.6, aarch64-apple-darwin binary | local machine, `voice_kit/tools/` |
| sounddevice | 0.5.6 (PortAudio, bundled on macOS and Windows; `libportaudio2` on Linux) | local machine, recorder |
| Ubuntu | 24.04.5 LTS | GPU host |
| GPU | RTX 5060 Ti 16 GB, driver 620.70.10, CUDA 13.5, compute capability 12.0 | GPU host |
| PyTorch | 2.15.0+cu132 (CUDA 13.2) | GPU host, both environments |
| torchaudio | 2.11.1+cu132 (the newest release; works with torch 2.15) | GPU host |
| F5-TTS | 1.2.0, base `F5TTS_v1_Base` (`model_1250000`) | GPU host `~/voice_kit` |
| resemblyzer / librosa | 0.1.4 / 1.0.1 | GPU host (evaluation) |
| Chatterbox | `chatterbox-tts` 0.1.7 | GPU host `~/voice_kit/engines/chatterbox` |
| kokoro-onnx | 0.6.1 | both; on the GPU host only for comparing voices |
| setuptools | 80.10.2 (pinned below 81) | GPU host, both environments |

Models are pinned in `voice_kit/downloads.py`: a fixed Hugging Face commit or GitHub release for each, and the SHA-256 of every file. The Whisper model, the F5 vocabulary, Kokoro and `deep-filter` go to their folder; F5's base model, its Vocos vocoder, Chatterbox, and the models of the Orpheus and Dia experiments with their audio codecs (SNAC and DAC) come through the Hugging Face cache. Files already there are checked too. One that doesn't match stops the run and is never replaced. whisper.cpp is pinned by tag and commit in `scripts/compute.sh` and `gpu/Dockerfile`, and by tag in the install steps of `explainer/setup.py` (tests keep them equal), and F5-TTS by `gpu/uv.lock`, which `setup` installs with `--locked` and the Kaggle kernel reads its wheel and checksum from. Not pinned: a Mac's Homebrew `whisper-cli` and the rest of Kaggle's Python packages (the run record lists them).

GitHub Actions in `.github/workflows/` are pinned to full commit SHAs, with the release beside each one (`uses: actions/checkout@<sha> # v7.0.1`), because a tag can be moved to different code. To update one, read its release notes, get the new release's commit with `gh api repos/<owner>/<repo>/commits/<tag> --jq .sha`, and change the SHA and the version together everywhere the action is used.

## 3. `explainer` package

The package is installed editable through `[build-system]` hatchling in `pyproject.toml`, and `[project.scripts]` registers the `explainer` CLI.

| Module | Depends on | Role |
|---|---|---|
| `explainer/config.py` | — | the only reader of `config.env`, and the `.work/` and `output/` paths. `scripts/config.sh` and `voice_kit/record.py` read settings through it |
| `explainer/voice.py` | numpy, soundfile (no Manim) | **voice core**, independent of visual style: voice strings, `tts()` cache, script parsing, voice-over assembly, and a video's folders (`work_dir()`, `voice_dir_of()`) |
| `explainer/manim_style.py` | manim | `NarratedScene`, the Manim adapter: `vo()` yields a `Line` with word cues, and checks the layout |
| `explainer/words.py` | numpy, soundfile, whisper-cli (no Manim) | word timing: Whisper DTW token times (`-dtw large.v3.turbo -nfa -nf`) grouped into words, aligned to the script's words with difflib; caches the raw transcript as `voice/<key>.whisper.json` and the timings as `voice/<key>.words.json` |
| `explainer/line_match.py` | phonemizer, espeakng-loader | the word-by-word comparison of a script line and its transcript, for `verify.py` and `process.py` (section 5, `verify.py`) |
| `explainer/delivery.py` | numpy, soundfile | the delivery check for `verify.py` (pauses, pace, endings), and which take is kept when a line doesn't pass it (section 5, `verify.py`) |
| `explainer/checks.py` | words | the record that a line passed the check, moving passed lines into `voice/`, and what a final render says about lines without one |
| `explainer/formats.py` | ffprobe | output sizes, flags, file names and safe areas |
| `explainer/ranges.py` | formats | the lines or frames a partial draft renders |
| `explainer/publish.py` | voice core | a finished video's chapters, transcript and subtitles |
| `explainer/app.py` | result | the entry point of `explainer`: public commands, their help, `--json` and exit codes; passes internal steps on to `cli.py` |
| `explainer/result.py` | — | `Result`, what every public command returns |
| `explainer/new.py` | config, result, npm for Remotion | starts a video, for `explainer new` |
| `explainer/draft.py` | voice core, formats, ranges, result, Manim or Node.js | previews, for `explainer draft` |
| `explainer/video.py` | voice core, formats, ranges, worker, Manim | what every command on a video needs: its folder, its style, its lines, and running its Manim scene |
| `explainer/narrate.py` | video, voice core, delivery, worker, the scripts in `voice_kit/` | narration in every style, for `explainer narrate` and `explainer redo` |
| `explainer/render.py` | narrate, publish, video, worker, Manim or Node.js, ffprobe | the final result in every style, and deleting the working files, for `explainer render` and `explainer finish` |
| `explainer/sheet.py` | config, result, ffmpeg | contact sheets, for `explainer sheet` |
| `explainer/setup.py` | config, result, shortcut, `voice_kit/downloads.py`, voice core | gets this computer ready, for `explainer setup`: downloads the models, creates `config.env`, and reports the tools with how to install each one, the voices and the GPU worker (from `scripts/compute.sh info`). A missing tool that only one style needs doesn't make it fail |
| `explainer/shortcut.py` | — | adds the `explainer` shortcut from `launcher/`, for `explainer setup` |
| `explainer/worker.py` | config, result, setup, `scripts/compute.sh` | runs `scripts/compute.sh` and turns its exit code and output into a result, for `explainer setup --gpu`; says which clips a worker's setup replaces |
| `explainer/voice_model.py` | worker, the scripts in `voice_kit/` | recording, processing, training, status and scoring, for `explainer voice`. It holds no training logic |
| `explainer/voice_comparison.py` | voice_model, worker | the table of `explainer voice eval --voices`, from the `results.json` that `voice_kit/compare_voices.py` writes |
| `explainer/cli.py` | formats | the internal step that `scripts/compute.sh` calls, `explainer format-args` |
| `explainer/__init__.py` | — | re-exports the voice core and `NarratedScene`, both loaded on first use, so importing `explainer` loads no large package |

### Settings (`explainer/config.py`)

A line in `config.env` is `KEY=value`. The value can be in single or double quotes, and ` # a comment` can follow it. Nothing is expanded, and the last line for a key wins. A variable set in the environment wins over the file, unless it is empty.

### Public commands (`explainer/app.py`)

- **Adding one:** write a function that returns a `Result` and import it inside the command's `run`, so that `--help` stays quick. Then add it to `EVERYDAY` or `OTHERS`, or to `VOICE` for a step of `explainer voice`. An expected failure is a `Result` with `ok=False`, a stable `reason`, and a `next` step.
- **Output:** exit code 0 is success, 1 is failure and 2 is wrong usage. `--json` prints the result as one object on standard output; anything the function prints goes to standard error. A tool it starts must not inherit standard output.
- **Missing options:** `ask()` asks only when a person is at the keyboard and `--json` is absent. Otherwise it stops with `missing_option`.
- **Hidden options:** options that only the `Makefile` passes, such as `--every` and `--file` of `sheet`, are accepted but left out of the help.
- **The `Makefile`** is kept until the end of February 2027. Each target calls the `explainer` command that replaces it, and first prints that command on standard error. `USE` holds it for each target. `tests/test_make_notices.py` checks that every target has such a notice, that the command in it exists, and that no doc or message still names a `make` command.
- **The `Makefile`** is kept until the end of February 2027. Each target calls the `explainer` command that replaces it, and first prints that command on standard error. `USE` holds it for each target. `tests/test_make_notices.py` checks that every target has such a notice, that the command in it exists, and that no doc or message still names a `make` command.

### The shortcut (`explainer/shortcut.py`, `launcher/`)

- **What it is:** `explainer setup` runs `uv tool install --editable ./launcher`. The launcher has no packages and runs the same function as `uv run --project <copy> explainer …`, so the lock file applies. Installing the whole project as a uv tool would ignore the lock file.
- **Which copy:** the nearest folder above the current one that contains the launcher, otherwise the copy it was installed from. If setup never ran in the nearest one, the launcher stops, so a downloaded copy can't run its code. Setup keeps the list in `copies.json` in the tool's own folder (`uv tool dir`), where a copy can't add itself, and uninstalling the tool removes it. The installation is editable, so the launcher finds that copy from its own path, and moving the copy breaks the shortcut until setup runs again.
- **Another `explainer`:** setup installs nothing when uv's tool folder or the `PATH` has a program of that name that isn't the shortcut. Programs in virtual environments don't count, because `uv run` puts the repo's own first.
- **Setup through the shortcut:** the launcher sets `EXPLAINER_SHORTCUT`, and setup then leaves the shortcut as it is, because Windows can't replace a running program.
- **Finding uv:** the launcher sets `NoDefaultCurrentDirectoryInExePath` for itself and what it starts. Without it, Windows would look for `uv` and other tools in the current folder first, and could start a stranger's file.
- **The current folder can be anyone's,** so nothing may be loaded from it. The launcher starts Python with `-P` instead of naming `explainer`, because `uv run explainer` would run a zip file of that name in the current folder. `scripts/config.sh` uses `-P` too, and setup runs `scripts/compute.sh` in the repo.
- **Setup never fails because of the shortcut;** `uv run explainer` works without it.
- **Tests:** `tests/test_launcher.py` uses the real uv with temporary tool folders. CI runs it on Linux in the `check` job and on Windows in the `launcher` job.

### GPU work and voices (`explainer/worker.py`, `explainer/voice_model.py`)

- **`scripts/compute.sh` prints text for people.** `worker.stream()` copies it to standard error while the command runs, and its last line becomes the `problem` of a failure. A result has a `details` object when there is something to read from it: progress and checkpoints for `voice status`, scores for `voice eval`, the report for `voice record --check`.
- **The newest version** is the one trained last, not the one with the highest number. `scripts/compute.sh versions` sorts by the date of the training log (over SSH and on a local GPU) or of the list of runs (Kaggle).
- **Saved checkpoints** are the raw `model_<N>.pt` files, because scoring exports them again. On Kaggle they are the exported `trained_<N>.pt` files, which have to be downloaded before they can be listed.
- **Names are checked before they reach the worker,** because `scripts/compute.sh` puts them into a remote command without quotes.
- **Ctrl+C while recording** belongs to the recorder, which uses it to stop a take, so `explainer` ignores it until the recorder ends.

### Starting a video (`explainer/new.py`)

- The files are written to `.work/<n>-starting/` first, and `npm install` runs while they are there. They move to `.work/<n>/` only when everything worked, so a start that fails or is killed can be repeated. The next start of the same video removes what a killed one left. `-` isn't allowed in a video's name, so the folder can't be another video's. `node_modules/<n>` keeps pointing to the starting folder until the next `npm install`; nothing reads it.
- Choices that belong to the video go in `.work/<n>/video.json`, a JSON object. `format` is `landscape` or `vertical`, and a missing file or key means landscape. `voice` is the voice string that `--publish` saved (see [Narration](#narration-explainernarratepy)). Code that changes the file must keep the keys it doesn't know.

### Voice-over style (`voice.parse_script`, `voice.assemble`)

- **Script:** paragraphs become narration lines (consecutive lines join with spaces). A `##` heading becomes a `{"heading"}` entry, which starts a chapter and adds no audio; other headings and `<!-- -->` comments are skipped; `[pause N]` on its own line becomes N seconds of silence.
- **Assembly:** 0.5 s lead-in, each line's audio, then a 0.6 s gap (`--gap`). Pauses add silence. All lines must share one sample rate (one voice per script).
- **Outputs** (in `output/<n>/`; for a Remotion video, in `.work/<n>/public/`, its public folder):
  - `voiceover.wav` (16-bit);
  - `timeline.json`: `[{index, start, end, text, file}]`, times in seconds from the start of the track (`file` is null for a line that a draft estimated);
  - `subtitles.srt`: one cue per line, `HH:MM:SS,mmm`.

### Narration (`explainer/narrate.py`)

`explainer narrate <n>` and `explainer redo <n> "<phrase>"` do the same work in every style. Only collecting the lines and building the track differ.

- **Lines:** a script's paragraphs, or the `vo()` calls of one Manim dry run at the video's own shape. The scene reports its lines, each with the voice it uses, through `EXPLAINER_LINES_REPORT`. The scene runs once per narration: retries queue the same lines again.
- **Order:** collect, check the voice and the names, compare with what made the finished lines, save the publish voice, generate and check, level, word timings, track. A run that can't start saves nothing, not even the voice.
- **The publish voice:** `--publish` writes the voice string from `EXPLAINER_PUBLISH_VOICE` to `video.json`. Narration, redo, drafts and renders (also remote ones, which get a copy of the folder) read it from there, so a later change to `config.env` doesn't switch the voice of a video. `--publish` again saves the new one, and removing `voice` from the file goes back to `EXPLAINER_VOICE`.
- **Scenes that set `VOICE`,** on the class or while they run, keep that voice in drafts, narration and renders. If any line would then not use the publish voice, narration stops and names those lines, because the video would mix voices or miss the licence the publish voice was chosen for.
- **Kokoro** runs the scripts in `voice_kit/` directly with Python, without bash or uv. GPU voices go through `scripts/compute.sh`. Without bash, finished lines are reused and a line that needs audio stops the run.
- **The track:** `.work/<n>/public/` for Remotion, with the bundled fonts, and `.work/<n>/track/` for a voice-over. Narration never writes to `output/`; rendering does.
- **`--fresh`** drops the check records of the video's lines only once the GPU worker has answered, and old audio stays until a new take has passed. `redo` puts the take numbers back if the run can't start.
- **Problems in the result:** a failed line has `line`, `script`, `heard` and `text`; one that may not sound right has `line`, `warning` and `text`; a missing name has `name` and `line`.
- **Hidden options:** `--finishing` leaves out the next step, because the `Makefile` does it, and `redo --publish` is only for the `Makefile`.

### Final results (`explainer/render.py`)

`explainer render <n>` makes the final result in every style, and `explainer finish <n> [<n>…]` narrates first.

- **Before it starts:** `--4k`, `--vertical`, `--landscape` and `--remote` on a voice-over stop the command, and so does `--remote` without a worker reached over SSH. In `finish` this is checked for all videos before the first one is narrated. The `Makefile` passes the hidden `--mixed`, which leaves those options out for voice-overs, because it always allowed such a mix.
- **Shape and voice** come from `video.json`. `--vertical` or `--landscape` changes the shape of one render.
- **Only checked audio:** Remotion and voice-overs build their track again from `script.md`, so nothing that a draft estimated can get in. Manim runs with `EXPLAINER_FINAL_RENDER=1` and reports its lines. A line without checked audio stops the render and is listed.
- **One new folder per render:** the result and its text files are made in a temporary `.work/<n>/rendered-…/`, so two renders of one video don't mix; a remote render is copied there too (`RENDER_OUT`). The mp4 must exist, have content and have the right size. Then the files move to `output/`, the main one last. An earlier result therefore can't pass for a new one, and it stays as it is when a render fails.
- **Deleting `.work/<n>/`** is the last step (`delete_working_files()`). It needs a plain name (letters, digits, `_` and `-`), no link at `.work/` or `.work/<n>/`, and the result of this render in `output/` with the size it had before it moved. Otherwise the files stay and the message says why. Links inside the folder are removed, not followed. A failure or Ctrl+C never gets this far.
- **Lines that may not sound right:** `finish` keeps the working files and lists those lines, every time, until `render` is run on its own. It passes `keep_warnings` to the narration, so running `finish` again doesn't count as accepting them.
- **Several videos:** a failure, also an unexpected one, doesn't stop the others. The result has `problems` with the `video` they belong to, and each video's own result in `details.videos`. Ctrl+C stops the whole batch.
- **`finish.log`** gets everything that is printed while a video is narrated and rendered, also by other programs: `logged()` puts a pipe in place of standard error, and gives Python a plain writer for it, because the one for a Windows console can't write to a pipe. It is closed before the folder is deleted, because Windows can't delete an open file.
- **`--fresh`** of `finish` is hidden and only for the `Makefile`.

### Drafts (`explainer/draft.py`)

- **Style and shape:** the style comes from the files in `.work/<n>/` (`video.open_video()`). The shape is the one saved in `video.json`, read by `formats.saved_format()`; an option changes it for one draft.
- **Remotion:** every draft and live preview builds the files in `public/` again from `script.md` (`voice.draft_track()`). A line without checked audio gets silence, estimated times and a null `file`, which a final render never uses. One draft uses the audio of one voice. It keeps the voice of the narration already in `public/`, so a draft never replaces the publish voice with the default one. With no narration there, it takes `EXPLAINER_VOICE` or `EXPLAINER_PUBLISH_VOICE`, whichever has audio for more lines. A voice saved in `video.json` settles it: only its audio is used.
- **Manim** estimates in `tts()`. `NarratedScene` writes its lines to the file named in `EXPLAINER_LINES_REPORT`, so the command can say which ones have no audio.
- **Remotion's command line** is started with `node`, not `npx`, which would offer to download missing packages.

### Chapters, transcript and subtitles (`explainer/publish.py`)

`publish_video()` runs at the end of a render, before the cleanup, and writes `<base>.chapters.txt`, `<base>.transcript.txt` and `<base>.srt` next to the mp4. If it fails, the render fails and `.work/<n>/` stays. `publish_voiceover()` writes `chapters.txt` and `transcript.txt` for a voice-over, through the same functions.

- **Manim** runs (draft, dry run, render) end by writing two files to `.work/<n>/`: `timeline.json`, in the voice-over format (`file` is null for a line with no audio yet), and `chapters.json`, `[{title, start}]`. Times come from `renderer.time`, which also places the audio. Before a remote render, `explainer render` does a local `manim --dry_run` at the same size and frame rate to write them; the frame rate matters because waits round down to whole frames.
- **Scripts:** a chapter starts with the first narration line under its heading. Titles are read when the video is finished, so renaming a chapter needs no new narration. If lines changed since the narration, the subtitles and transcript keep what is spoken, chapters are placed by the lines that still match, and a warning says to narrate again.
- **YouTube's rules:** the first chapter at 0:00 (it's always moved there), at least 3 chapters, and at least 10 s each, judged on the whole seconds written to the file. Breaking one prints a single warning.

### Word timing (`explainer/words.py`)

- `tts()` records `voice/index.json` (`{key: text}`), so every cached clip knows its text. Narration ends by adding `<key>.words.json` to the clips that lack it.
- **Transcript cache.** Each line is transcribed once: `<key>.whisper.json`, next to the wav in `voice/`, is the raw `-ojf` output of `whisper-cli -l en -nf -ojf -np -nfa -dtw large.v3.turbo`. The `transcribe` stage (`voice_kit/transcribe.py`, timed in `explainer/narrate.py`; the first step of `check_pending.sh` on a GPU worker) copies each new wav from the raw folder into the folder where the batch is checked, writes its cache and deletes any old `<key>.words.json`, so `fresh=1` and retakes never keep stale word times. `trim_leak.py`, `verify.py` and narration's word timing step read the cache (`explainer.words.cached_whisper`) and run Whisper only when it's missing; a trimmed line is transcribed again. `parse_words` turns the cache into timed words and `parse_text` into the heard text. Speech onset is measured from the current wav when the cache is read, since levelling changes only gain. `voice_kit/process.py` calls `run_whisper` directly and caches its results per session instead (see `process.py` below).
- **One Whisper call per batch.** `explainer.words.run_whisper` passes every wav to a single `whisper-cli` call (`-f` per file), so the model loads once for the `transcribe` stage and once more for the lines `trim_leak.py` cut (none if nothing was cut). Wavs go in as they are (whisper.cpp decodes 24 kHz itself). There is no `-of`: each transcript lands at `<input>.json` beside its wav, is read and deleted. With `-of`, a failed input shifts the remaining transcripts onto the wrong names (whisper.cpp 1.9.6). Inputs must exist; a line whose transcript is missing or unreadable is transcribed again on its own, and fails the stage if that call does too. Progress comes from the `output_json: saving output to` lines on `whisper-cli`'s stderr, so if that message changes upstream the bar only jumps to the end.
- Just before that, narration levels each clip to -16 LUFS (true peak -1.5 dBFS) without ffmpeg, keeping its length: it measures the clip with pyloudnorm, applies a gain toward the target, and a light lookahead limiter (4x oversampled) holds the true peak under the ceiling. It repeats up to 4 times, stopping once the clip is within 0.1 LU of the target and under the ceiling. When 4 or more clips need levelling they run in a thread pool (80% of the CPU cores, at most 8), since NumPy and SciPy release the GIL for the heavy steps and threads start instantly (a process pool spent longer starting up than levelling 10 lines); results are identical to a serial run. This replaced single-pass ffmpeg `loudnorm` plus the same correction: on 43 test files (Kokoro lines, F5 lines and recordings) it took 5.6 s instead of 15.1 s serially, every file landed within 0.1 LU of the target at or under -1.7 dBTP, and scored against the original line it was no worse (PESQ-WB median 4.61 for both; worst file 4.50 against 4.27; STOI 1.00). The limiter touches about 3% of samples. Clips within 1 LU of the target with peaks under the ceiling are skipped, so reruns don't process audio twice and older videos get levelled on their next `explainer narrate` without regenerating anything. Before this, narration kept whatever level the engine produced, often far below the -14 to -16 LUFS that video platforms use.
- Whisper's default segment timestamps (`-ml 1`) lag by about one word, so token-level DTW times are used instead. A word's end is its last token's DTW time, its start is the previous word's end, and the first word starts where the audio first rises above -50 dBFS.
- Script words are aligned to heard words with `difflib`. Words Whisper wrote differently ("voice-over" and "voiceover") or missed get times spread across the gap by character count. Lines without word files (no Whisper model) get estimated times.

### `NarratedScene(Scene)`

- `VOICE` is a class attribute that defaults to `VOICE_MINE`. Override it per scene.
- `voice_dir` is `.work/<n>/voice/`, where `<n>` is the name of the folder holding the scene's own `.py` file (found through `sys.modules[type(self).__module__].__file__`). `.work/` is relative to the `explainer` package, so a remote render finds the narration in its job folder.
- `vo(text, pad=0.45)` is a context manager:
  1. `tts()` returns `(path, duration)`.
  2. If the line has checked audio, `add_sound(path)` puts it on the soundtrack at the current time.
  3. The animations inside the block run.
  4. On exit it waits for `duration + pad - elapsed` if that's positive.
  - If the animations run longer than the narration, the next line simply starts later; nothing is cut.
- **Final render:** `explainer render` sets `EXPLAINER_FINAL_RENDER=1`. The first line without checked audio then skips the drawing of everything after it, and `tear_down()` prints every such line and exits with an error. Drafts and dry runs don't set it, so they still work without audio.
- `chapter(title)` records the current time as a chapter's start, inside or outside a `vo()` block.
- `clear_scene(run_time=0.8)` fades out every mobject, then calls `clear()`.

### `tts(text, voice, voice_dir)`

- **Cache key:** `md5(f"{voice}|{text}")[:12]` for take 0, and `md5(f"{voice}|{text}|take{N}")[:12]` for take N. Changing either the voice string or the text means a new key and new audio. Renaming `VOICE_MINE` would orphan every cached line.
- **What made the sound isn't in the key:** a retrained voice, a new reference clip or an updated engine gives the same key. `explainer narrate` compares those with the line's record instead (see [What made a line](#what-made-a-line)), so keys and take numbers stay as they are.
- **Hit:** the wav exists and has a valid check record (see `<key>.check.json` below). Returns the WAV path and its duration, read from the WAV header.
- **Miss:** appends `{key, text, **voice_item(voice)}` to `voice_dir/pending.json`, without duplicates. It returns `(None, max(1.0, words / 2.6))`, a placeholder duration so drafts and dry runs keep realistic timing.
- **`queue_all=True`** queues hits too. Narration passes it for the first try of a run only, so that `changed.py` sees every line of the video.

### Voice strings

| String | Parsed item |
|---|---|
| `mine:ft3000:s02+s05:tuned` | `{"engine": "f5", "model": "ft3000", "ref": "s02+s05", "preset": "tuned"}` |
| `mine:s05` | `{"engine": "f5", "model": "base", "ref": "s05", "preset": "default"}` |
| `chatterbox:s02+s05` | `{"engine": "chatterbox", "ref": "s02+s05"}` |

## 4. File formats

### `voice/<key>.check.json` (check record)

```json
{"version": 2, "made_by": {"script": "9f2c…", "lock": "41ab…", "clip:s02": "77e0…", "text:s02": "c1d9…", "model": "5bb1f6ee…"}}
```

`version` says that `voice/<key>.wav` passed the check, and which version of the check: `CHECK_VERSION` in `explainer/checks.py`. Raise it when what counts as a pass changes, and every line is generated and checked again. `made_by` says what made the line (see [What made a line](#what-made-a-line)). Other fields are allowed and ignored.

- **Written by `verify.py`** for each line that passes, on the machine that ran the check. `accept.py` then adds `made_by` and moves the line into `voice/`: it deletes the line's old record, moves the wav first and the record last, so a stop in between leaves a line without a record. If a line passed but its record is missing or has another version, the GPU worker runs different code: nothing is saved, and the message says to run `explainer setup --gpu`.
- **A line without a valid record is never treated as finished.** `tts()` queues it again, and a final render stops and names it (see [Final results](#final-results-explainerrenderpy)).
- **It holds no hash of the wav,** because levelling changes the wav after the check. Levelling writes to a hidden file beside the wav and then replaces it, so a stop can't leave half a file with a valid record.
- **Older `voice/` folders** have no records, or records with version 1 (the check that compared letters, not words), so their lines are generated again once. So are lines whose record has no `made_by`, which is every line narrated before it was added. Nothing is deleted up front: the old audio stays until a new take has passed the check, and take numbers stay.

### What made a line

`made_by` holds one value for each thing that shapes the sound (`voice_kit/made_by.py`). They are SHA-256 hashes of contents, not dates, because `explainer voice process` can rewrite a clip that didn't change; the exceptions are the pinned revisions from `downloads.py` and the package versions.

| Engine | Recorded |
|---|---|
| Kokoro | `model` and `voices` (the two model files), `script` (`kokoro_gen.py`), `kokoro-onnx` and `onnxruntime` (installed versions) |
| F5 | `checkpoint` and `vocab` (trained voices only), `clip:<id>` and `text:<id>` for each reference clip, `script` (`narrate.py`, `f5_model.py` and `refs.py` together), `lock` (`gpu/uv.lock`), `model` (revisions of the vocoder, and of the base model when the voice isn't trained) |
| Chatterbox | `clip:<id>` and `text:<id>`, `script` (`chatterbox_gen.py` and `refs.py`), `lock` (its own `uv.lock`), `model` (revision) |

- **When it is compared:** once in each `explainer narrate`, after the lines are collected (`voice_kit/changed.py`, the `compare` stage). A line with any difference, or without `made_by`, is generated again under the same key, and the run says how many and why: "12 lines again: the reference clip s02 changed". Drafts and renders don't compare.
- **Whole files on purpose:** an unrelated edit to an engine's script or lock file also regenerates that engine's lines. That is the safe side, and no setting can be forgotten.
- **GPU engines:** the machine that generates knows what it uses, so `scripts/compute.sh made-by` asks it once for each run. It runs `made_by.py` there and prints one JSON object. If a clip, script, lock file or pinned revision on this computer differs from the worker's, the run stops and asks for `explainer setup --gpu`, because new audio would still use the old one. Checkpoints aren't compared that way: a copy on this computer isn't what the worker uses.
- **Worker off** (`ssh` exits with 255): clips, scripts, lock files and revisions are still compared with the ones here. If a line needs new audio, the run stops and says why. Otherwise the lines are reused, with a message naming what couldn't be checked, usually the trained voice. A worker that answers with an error, such as Docker not running, is treated the same. With no worker set up, finished lines are reused in the same way. A worker without `made_by.py` (`exit 3`) needs `explainer setup --gpu`, so the run stops.
- **Large files** (checkpoints and Kokoro's two files) are hashed once. `generated/hashes.json` keeps each hash with the file's size and date, and the file is read again only when one of those changes.
- **Adding something that shapes the sound:** add it to `parts()` in `made_by.py`, and its plain name to `NAMES` in `changed.py`. Existing lines of that engine are then generated again once.

### `delivery.json` (lines that may not sound right)

Two files with this name, both separate from the check records, so audio without a delivery result stays valid:

- **In the batch's checked folder,** `verify.py` writes `{key: [what was measured]}` for the lines with the right words but a delivery problem, and `{}` when there are none. If the file is missing, the GPU worker runs older code: narration goes on and says to run `explainer setup --gpu`.
- **In `voice/`,** `accept.py` keeps `{line: {key, take, engine, problems, shown}}`: the latest take of each such line that has the right words. The retakes, the fallback and the report at the end use it. A note goes away when its line gets new audio or leaves the video (`key` no longer matches). `shown` is set when a run succeeds and lists the note; a later run with nothing new to make then takes it as accepted and removes it. So a failed run, a `redo` of another line or a new line never hides a warning. While it exists, `explainer finish` keeps the working files, so the lines can still be fixed, and it never takes a note as accepted.

`voice/skipped.json` (`{line: take}`) holds the highest take given up because its words were wrong, so the next new take is a take nobody has heard.

### `pending.json` (narration batch)

```json
[{"key": "a8959681c310", "text": "But how does creature know…", "engine": "f5",
  "model": "ft3000", "ref": "s02+s05", "preset": "tuned"}]
```

`names` (optional) maps each name in the line to how it is spoken, for `verify.py`. It travels with the line because `pronunciations.json` on a GPU worker can be older.

Optional per-item fields read by `narrate.py`:
- `seed` (default 42)
- `clips` (reference folder, default `clips`)

### `usage.json` (cost of a batch)

```json
{"seconds": {"a8959681c310": 2.114}, "peak_gpu_mib": 2900}
```

Every engine writes it beside the lines it generated: the seconds each line took, without loading the model, and the most GPU memory PyTorch had reserved, in MiB (`0` for Kokoro, which runs on the CPU, and `null` on a GPU without CUDA). Lines that already existed aren't in it. Only `compare_voices.py` reads it.

### `voice_kit/clips/manifest.csv`

| Column | Meaning |
|---|---|
| `id` | clip id: `s05` (session 01 sentence), `f03` (session 01 free talk), `02_s05` (later sessions are prefixed) |
| `session` | session folder name |
| `status` | `OK` (scripted clip, verified), `FREE` (free-talk clip, verified), `CHECK` (the clip failed verification; `heard` shows what it says), or `MISSING` (`TONE`, for a matching clip that failed the tone check, is only assigned once the check is enforced; see `TONE_ENFORCED` in `take_check.py`). Only `OK` and `FREE` are trained on. |
| `score` | similarity of the chosen take to the script sentence (`1.0` for free talk); it picks the take and doesn't decide the status |
| `takes` | how many takes of the sentence were found |
| `duration` | clip length in seconds |
| `tone` | spectral tone verdict (`ok`, `warn`, `block`, or empty for `MISSING`) |
| `tone_db` | low-mid (200–500 Hz) minus presence (2–8 kHz) energy ratio in dB on active speech frames |
| `file` | WAV filename in `clips/` |
| `text` | script text for scripted clips, or Whisper's text for free talk. This is what training and references use. |
| `heard` | what Whisper heard (normalised) |

`metadata.csv` is written by `training.py` (called by `train.sh`) on the GPU host, without the held-out clips: `audio_file|text`, with absolute paths. That's F5's `prepare_csv_wavs.py` input format.

### Audio formats by stage

| Stage | Format |
|---|---|
| Session recordings | WAV, mono, 48 kHz, 24-bit PCM |
| `cleaned/` (denoised) | WAV, mono, 48 kHz, 24-bit |
| `clips/` | WAV, mono, 48 kHz, 24-bit |
| Combined reference (`generated/refs/`) | clips joined with 0.35 s gaps, 24-bit |
| Generated narration (F5 and Chatterbox) | WAV, mono, 24 kHz, 16-bit (read with the stdlib `wave` module, so 16-bit is required) |
| Whisper input | wavs passed as they are (whisper.cpp decodes and resamples them itself), for narration, session recordings and clips |
| Final video | H.264 at 30 fps, 1920×1080 by default (see [Formats](#formats-explainerformatspy)), AAC audio (Manim through PyAV) |

## 5. Pipeline parameters

### `record.py` and `take_check.py` (recording)

Capture is `sounddevice` (PortAudio) → a queue → a writer thread that streams 24-bit PCM to disk, so stopping or a crash still leaves a valid file. The file is never processed; cleaning happens once, in `process.py`.

| Check | Parameter | Value | Why |
|---|---|---|---|
| Levels | frame size | 50 ms RMS | |
| Background | room tone | median of 0.3–1.8 s, ending early where speech starts (4 of 5 frames 10 dB above the first 0.5 s) | the "stay silent 2 s" lead-in; the speaker sometimes starts early |
| Background | fallback | 5th percentile of all frames, with a note | no clear silence at the start |
| Voice level | speech frames | 12 dB or more above the background, power-averaged | |
| Verdict | voice above background | 35 dB or more: OK; 15–35: OK, will be cleaned; under 15: blocked | DeepFilterNet (full strength) cleans steady noise at around 20 dB well; 15 leaves a margin below that |
| Block | steadiness | room-tone 90th − 10th percentile over 6 dB | denoisers remove steady noise, not noise that comes and goes |
| Block | clipping | a run of 3 or more samples at or above 0.999 | |
| Block | other | input overflows (dropouts); peak under -60 dB (macOS returns silence when mic permission is refused); under 5 s; no speech | |
| Note | peak | above -3 or below -18 dB; target -12 | |
| Note | other | clicks in the room tone; isolated bursts of 200 ms or less in pauses; steady tones at 40–500 Hz (local peaks 15 dB over the 5–25 Hz neighbourhood; up to 4 listed); DC over 0.005 | |
| Tone | spectral balance | Welch PSD ratio of 200–500 Hz vs 2–8 kHz on active speech frames (`tone_db`), compared against pitch-adjusted limits: `warn` above `14.5 + 3.5·log2(clip(f0, 75, 300)/150)` dB, `block` above `18.0 + 3.5·log2(clip(f0, 75, 300)/150)` dB (`f0` from McLeod NSDF over 70–350 Hz, defaulting to 150 Hz) | Derived from the 28 bundled English Kokoro voices (median +9.0 dB, 90th percentile +13.7 dB, max +16.9 dB); the limit rises with pitch because a higher fundamental (and its second harmonic) falls inside 200–500 Hz itself: on synthetic harmonic voices with the same spectral tilt, `tone_db` rises about 2.7 dB from 150 to 250 Hz. The slope (+3.5 dB per octave) comes from that sweep and the limits from synthetic voices, so `block` is reported but not enforced (`TONE_ENFORCED = False`) until they are checked on real recordings. Close-mic proximity and small-room modes boost 200–500 Hz and starve 2–8 kHz |
| Format (`--check`) | file | mono, 48 kHz, WAV PCM_24 or float | blocks exports from other apps that `process.py` would treat differently |
| Files | takes | earlier and blocked takes move to `prev/<take>.<timestamp>.wav` with their `.qc.json` | nothing is deleted; `process.py` doesn't read `prev/` |

### `process.py` (sessions → clips)

| Step | Parameter | Value | Why |
|---|---|---|---|
| Denoise | DeepFilterNet attenuation limit | none (full), with `-D` (`--compensate-delay`) | gentle (24 dB) left an audible room hum that the clone copied; `-D` removes the 30 ms algorithmic delay |
| Denoise | input conversion | 24-bit → 32-bit float | `deep-filter` panics on 24-bit ("TooWide") |
| Transcribe | whisper.cpp | `-nf` with DTW token timestamps, all of a session's recordings in one `run_whisper` call | accurate word end times; no temperature fallback, so reruns are identical; the model loads once |
| Normalise | text | lowercase; digits → words ("175" → "one hundred and seventy five"), ordinals, decimals ("2.0" → "two point zero"), `$` amounts, `%`, `-12` → "minus twelve", `+`, ratios and times (`3:1`, `7:15`), `km`/`m`, `Dr`/`Prof`, "oh" → "zero", years 1100–2099 as "twenty twenty four"; hyphens split | Whisper writes digits and symbols, scripts spell them out |
| Match | similarity | `difflib` ratio on space-stripped characters | "seashells" = "sea shells", "multilayer" = "multi layer" |
| Match | window | sentence length −4 to +5 words; threshold 0.6 | tolerates fillers and small slips |
| Takes | selection | highest score, then the later take; the next take is tried if a clip fails verification | the retake after a flub is usually the good one |
| Cut | boundaries | the centre of the longest quiet run (10 ms frames within 20 dB of the quietest) in a window around the neighbouring word boundary, then energy-trim to the floor + 18 dB, keeping 0.08 s lead and 0.5 s tail | short pauses let fixed padding catch the next sentence; F5 learns leaked words |
| Free talk | segments | sentences from the DTW words (split at `.`, `?`, `!`), cut the same way, 2–12 s | |
| Verify | each clip | re-transcribe the clip, one `run_whisper` call per round: the first take of every clip, then the next take of those that failed. Takes are cut into `cleaned/<session>/.takes/`, and only the kept ones move to `clips/`, once the whole session is verified. The clip must match its sentence word by word, with the same function as narration (section 5, `verify.py`). Then run `measure_tone()` (`tone`, `tone_db`); `block` marks the clip `TONE` | catches misreads, edge leaks, and boomy tone deterministically; failures become `CHECK` or `TONE` |
| Train | clips used | `OK` and `FREE` only; `explainer voice train` lists how many clips sound boomy and from which sessions. With `TONE_ENFORCED`, boomy clips become `TONE` and training stops when ≥ 50% fail | `CHECK` audio doesn't match its text; boomy audio teaches a boomy voice, but the limits aren't yet calibrated on real close-mic recordings, so it is only reported |
| Cache | `cleaned/<session>/<stem>.wav` | reused only when `<stem>.source.json` beside it, `{"recording": [size, mtime_ns], "cleaned": [size, mtime_ns]}`, matches both files on disk; a missing or unreadable record means denoise again. The recording's values are read before and after denoising. If they differ, even when `ffmpeg` or `deep-filter` failed, the recording is denoised again, and after three such attempts the run stops and leaves the old cleaned file and record as they were. If they match, a failed tool stops the run straight away; otherwise the cleaned file is moved into place and the record is written atomically right after | denoising runs only for new or replaced recordings, whatever their dates, the state of `rows.json` or where an earlier run stopped. The cleaned file's own entry catches a run that stopped between moving it and writing the record |
| Cache | `cleaned/<session>/rows.json` | the session's manifest rows with a key: hashes of `script.md` and of the source of `process.py`, `take_check.py`, `explainer/words.py` and `explainer/line_match.py`, the names in `script.md` with their spoken forms, the Whisper model's file name, and each recording's name, size and time. It also lists the size and time of each cleaned file and clip. Any difference, an unreadable file, or a cleaned file whose `.source.json` doesn't match its recording rebuilds the session; `fresh=1` rebuilds all. Written last and atomically, so an interrupted run is never taken as complete | unchanged sessions cost nothing. The `whisper-cli`, `ffmpeg` and `deep-filter` versions aren't in the key |
| Clean up | clips a rebuilt session no longer makes | moved to `cleaned/<session>/retired/` if they are still the files that session wrote, with a number added if the name is taken. Just before, the rows of every clip about to move or be replaced leave `manifest.csv` | stale clips aren't synced to the GPU host, and another session's clips are never touched |
| Manifest | `clips/manifest.csv` | written after each rebuilt session, and again when a run stops partway or finishes. After a stop it has the new rows of finished sessions and the rows the others already had, in session order. If it was missing, unreadable or had no `session` column, the others' rows come from their `rows.json`, only if every clip listed there still has the recorded size and time | training reads only the manifest, so a stopped run must not hide finished clips |

### Kokoro starter voice (`engines/kokoro_gen.py`)

| Parameter | Value |
|---|---|
| Model | Kokoro-82M via `kokoro-onnx` (ONNX, CPU), files in `voice_kit/models/kokoro/` (downloaded by `explainer setup`) |
| Voice string | `kokoro:<voice>[:<speed>]`, e.g. `kokoro:af_heart`. A voice prefix `a` means US English and `b` means UK English. |
| Where it runs | locally, in the main uv project. `explainer/narrate.py` never contacts the GPU host for Kokoro. Only a comparison of voices runs it on the worker, so that every engine is timed on the same machine. |
| Speed | about 0.3–1 s per line on Apple Silicon |
| Threads | each onnxruntime session uses exactly 2 intra-op threads (`THREADS`) on every machine. Kokoro's output bytes depend on the thread count, so a fixed count makes the worker count change only the speed, never the audio. Raising the thread count was slower in tests, not faster. Lines made before this setting can differ in the last bits from new ones; cached lines keep their keys and aren't regenerated. Audio can still differ between machines with different CPUs. |
| Workers | lines are spread over a pool of worker processes, each loading its own model (about 300 MB). Default `clamp(floor(0.8 × cores) // 2, 1, 4)`, so workers × 2 threads stays within 80% of the cores: 1 on 4 cores, 3 on 8, 4 from 10 up. `KOKORO_JOBS` (environment or `config.env`) overrides the worker count; empty or invalid means automatic, `1` runs in one process. On WSL2 the core count is the VM's share. |
| Progress | prints `PROGRESS generate i n` in the order lines finish, counting lines whose wav already exists; `explainer/narrate.py` draws it as a bar |
| Output | 24 kHz, 16-bit WAV; then the same transcription, leak trim (a no-op here) and verification as other engines |

### F5-TTS narration (`narrate.py`)

| Parameter | Value |
|---|---|
| Model | `F5TTS_v1_Base` architecture, weights `ckpts/mine/trained_3000.pt`, vocab `train_data/mine_pinyin/vocab.txt` (the pretrained vocab, 2,545 tokens) |
| Reference | `s02+s05`: "Let's start with something simple…" plus "At first, this might feel completely arbitrary. But stick with me." (about 10.5 s) |
| Preset `tuned` | `nfe_step=64`, `cfg_strength=1.5` (defaults: 32 and 2.0). Lower cfg reduced exaggerated emphasis; more steps raised quality. |
| Seed | 42, for reproducible output |
| Speed | about 2–7 s per line once loaded; 37 lines in about 1.5–3 min |

F5 strips leading and trailing silence from references before use, so padding a reference has no effect.

### Chatterbox (`engines/chatterbox_gen.py`)

| Parameter | Value |
|---|---|
| Model | `ResembleAI/chatterbox` (`ChatterboxTTS.from_local`, from the files pinned in `voice_kit/downloads.py`), sample rate `model.sr` |
| Reference | the same `s02+s05` file from `refs.py`, prepared once (`prepare_conditionals`) and again only when an item's `ref` differs from the one before it |
| `exaggeration` / `cfg_weight` | 0.5 / 0.5 (defaults). Raise exaggeration for more expressive delivery. |
| Watermark | Perth implicit watermark on every output (inaudible). It needs `pkg_resources`, hence `setuptools<81`. |

### `trim_leak.py`

The fine-tuned F5 often starts a line with the end of its reference ("But stick with me, …"). For each generated file:
1. The cached transcript (`<key>.whisper.json`, written by the `transcribe` stage) gives word timestamps.
2. A 3-word probe made from the expected start of the text is compared with each position among the first 12 heard words.
3. If the best match is at position > 0 with a score of at least 0.8, the audio is cut 80 ms before that word, with a 10 ms linear fade-in, and the trimmed line is transcribed again.

Otherwise the file is left unchanged. It works in place on the copies made by the `transcribe` stage, before they reach `voice/`. In the attention video, 31 of 37 lines were trimmed (by 1.4–2.1 s).

### Pronunciations

`explainer/pronunciations.json` maps a written name to what the voice should say: one form for every voice (`"GPU": "GPU"`), or forms per voice engine, the part of the voice string before the first `:`, with `*` for any other engine (`"vLLM": {"*": "vLLM", "chatterbox": "vee el el em"}`). Engines read names differently: in a test, Kokoro said vLLM, KV, SGLang, RadixAttention and JSON correctly as written and read "vee el el em" as choppy separate letters, while a Chatterbox clone needed respellings for KV, PagedAttention and RadixAttention. `tts()` swaps whole, case-sensitive matches (plus a plural `s`) before a line goes to the engine; the script text stays in `index.json`, subtitles, captions and word timings. The cache key is built from the spoken text, so changing an entry regenerates exactly the lines that contain it. A pending item whose text was respelled also carries `line`, the original; `trim_leak.py` accepts a match against either, and `verify.py` compares with the original but lets each name sound like either form, because Whisper usually writes the name ("vLLM"), not the respelling. Right after the lines are collected and before anything is generated, narration (and `explainer narrate --names-only`, which stops there) fails with a list of acronyms, mixed-case names and words with digits that have no entry, so the agent adds them first. An entry that maps a name to itself marks it as checked.

The agent writing the video fills in entries while writing the script, from its own knowledge rather than an automatic search, so narration and rendering can run without an agent. The scan only sees names whose shape gives them away (capitals, mixed case, digits); names that look like ordinary words, such as Ollama, are left to the agent. An automatic search wouldn't do, because Whisper can only confirm names it knows. In a test of 24 ML-systems names in a cloned voice, Whisper wrote back 16 correctly (as written or respelled). It couldn't confirm 7 however they were said: RadixAttention, Mixtral, Ollama, llama.cpp, Tokasaurus, ZeRO (heard as "0"), and KV, whose respelling was heard as "KV" in one run and "kbcache" in another. A language model generally knows how those are said; verification still catches mispronunciations of names Whisper knows, such as "PagedAttention" heard as "page detention".

The starting entries were picked by generating each name several ways with a Chatterbox voice and comparing what Whisper heard and how long the name took. Spaced letters ("L L M", 0.8 s) were about twice as slow as the name ("LLM", 0.44 s); "KV" was once heard as "Kiwi", and "SGLang" as "sglank".

### `verify.py`

When lines fail, `explainer/narrate.py` gives them a new take (`voice.retake_keys()`, which bumps the take in `retakes.json`, so the key and seed change) and generates them again, up to `NARRATE_RETRIES` times (default 2). Kokoro is deterministic, so its lines keep their take and key and change speed instead: `explainer/narrate.py` passes the try's number to `kokoro_gen.py`, which multiplies the voice's speed by 1.03, then 0.97 (then 1.06, 0.94 and so on if `NARRATE_RETRIES` is higher), within the 0.5–2.0 Kokoro accepts. Reusing the key is safe because failed audio never reaches `voice/`. After the last try the run stops and says what to do. Failed lines and failed takes never reach `voice/` (if a line had older audio there, it stays, without a record), so the next `explainer narrate` generates them again.

Each batch generates into an empty raw folder, `voice_kit/generated/<n>_raw/` (and `generated/<n>_raw/` in the GPU host's `GPU_DIR`), so an earlier batch's audio is never reused and only the current batch is copied back. Lines are transcribed, trimmed and checked in `<n>_raw/checked/` (on a GPU worker in its own checked folder, copied back there), and `accept.py` moves the ones that passed into `voice/`. The host's raw folder, checked folder and pending file are removed once the checked lines are copied home, and the local raw folder when `explainer/narrate.py` exits; the cleanup after a final render removes one left over from an older version. An engine that exits with an error stops narration with its last 20 lines of output.

It runs where the line was generated: on the GPU host for F5 and Chatterbox (through `check_pending.sh`, after transcription, the leak trim and word timing), and locally for Kokoro. The host builds the pinned whisper.cpp in `~/voice_kit/whisper.cpp` (a `whisper-cli` already on its `PATH` isn't used) and downloads the model to `~/voice_kit/models/` during `explainer setup --gpu`; `EXPLAINER_WHISPER_MODEL` points `explainer/words.py` at it. The heard text is the joined segment texts of the line's cached transcript (`-nf`, no temperature fallback), compared with the line as written, by `explainer/line_match.py`. For each line that fails it prints the words that differ, and last a JSON list of failed keys, which must be `[]` before rendering.

**How words are compared.** Both texts become tokens: contractions are expanded ("can't" → "can not"), numbers become digits however they are written, and symbols and units after a number get their spoken forms. The cheapest way to line the two up is then found, and any step that isn't a match fails the line:

- **Match:** the same letters once joined ("data set" and "dataset"), the same number, or the same sounds. Sounds come from espeak-ng, which Kokoro already uses, without stress and vowel length. Up to three words can match up to three words.
- **May be missing or added:** "the", "a", "an", "of", "and" (a capital "A" inside a sentence is a letter, not an article). Weak forms may also swap: "and" heard as "in", "at" as "it", "than" as "then" and the reverse. A "$" that Whisper adds to an amount is ignored.
- **Names** (listed in `pronunciations.json`, or found by `unlisted_terms()`) may match up to five words whose sounds are within 0.34 edit distance, where similar sounds cost half. Digits in the name must be equal, a different set of spelt-out initials fails ("GPU" and "CPU"), and a name can't absorb a negation or a neighbouring word. A word in capitals that isn't spelt out may be plain emphasis ("INCREASES"), so its limit is 0.1 unless Whisper also wrote capitals.
- **Joined words** never match when only one side has a negation ("notable" and "not able").

**How well it works.** `tests/data/narration_transcripts.json` holds what Whisper wrote for 481 lines read by three Kokoro voices at normal speed: the example scripts, and 240 technical lines written for this. Each transcript is compared with its own line, and with copies of that line that have one deliberate mistake. `PYTHONPATH=tests uv run python tests/narration_errors.py` prints the full table; `tests/test_narration_errors.py` checks it, with every 20th "any one word" case.

| Wrong scripts accepted | Now | Old rule (0.93) | Old clip rule (0.95) |
|---|---|---|---|
| negation removed or added | 0 of 374 | 356 of 374 | 304 of 374 |
| number changed or removed | 0 of 738 | 473 of 738 | 6 of 738 |
| opposite word ("first" → "last") | 0 of 543 | 406 of 543 | 130 of 543 |
| any one word removed, added or replaced | 3 of 14,657 | 1,073 of 1,466 (every 10th) | 548 of 1,466 (every 10th) |

Two of the three accepted are a removed "dollars" where Whisper wrote "$12 million"; the third is "3 to 1" without the "to" where it wrote "3-1".

| Correct lines rejected | First try | After the two other speeds |
|---|---|---|
| example scripts | 2 of 41 | 1 of 41 |
| lines used while writing the rules | 0 of 40 | 0 of 40 |
| held-out lines, two sets | 3 of 200 | 3 of 200 |
| the same held-out lines in other voices, transcribed after the rules were final | 3 of 200 (1.5%) | 2 of 200 (1%) |

- The held-out sets were not unseen in the end: each lost 4 of 100 lines when first measured, and four general rules (metre and meter, weak forms, an added "$", capitals that are read as a word) came from them. The last row is the fairest estimate, though it repeats their sentences. Number forms from the recording scripts ("$19.99", "3:1") were added after it, without changing any count. It misses the target of 1 in 100 on the first try and meets it after the retries.
- Nobody listened to the audio, so a rejected line may be a real mispronunciation. In "LoRA" heard as "Low R-ray" and "query's" heard as "querish" that is likely. The "query's" line was in the attention example and has been reworded.
- What is left is mostly words that run together ("Bees see" heard as "BC", "top-p set" as "top piece set").
- F5 and Chatterbox: of the same 281 lines, 32 (11%) and 43 (15%) failed the word check on the first take, measured with an F5 fine-tune and a Chatterbox clone. Nobody listened to those lines either, so this mixes real mistakes with false alarms. `explainer/narrate.py` gives each of them two new takes.

**Delivery.** A line with the right words is also measured by `explainer/delivery.py`, from the audio and Whisper's word times, with no extra model. The level is taken every 10 ms, relative to the line's own speech (its 95th percentile), because the engines differ in loudness by up to 10 dB and lines aren't levelled yet. Anything more than 40 dB below speech is silence.

| Check | Warns when | Starter Kokoro voice | F5 fine-tune | Chatterbox clone |
|---|---|---|---|---|
| lines measured (right words) | | 276 | 249 | 238 |
| pause inside a sentence | over 1.2 s | up to 0.48 s | up to 1.10 s | up to 0.97 s |
| pause after `.` `?` `!` `:` `;` `…` | over 2.5 s | up to 0.66 s | up to 1.99 s | up to 2.00 s |
| pace, for lines of 8 words or more | under 1.2 or over 5.5 words per second | 1.50–4.47 | 1.95–3.96 | 1.69–5.02 |
| sound after the last word | over 0.45 s; 1.5 s when that word has a digit | words up to 0.29 s, numbers up to 0.38 s | up to 0.22 s | words up to 0.39 s, numbers up to 0.27 s |
| last word cut off: level of the last 10 ms | above -20 dB | -57 dB | -26 dB | -34 dB, and -11 dB for one line |
| lines warned about | | 0 | 0 | 1 (that line) |

The lines are the 281 different texts in `narration_transcripts.json`, one take each. Two more Kokoro voices, with 101 of the lines each, stayed inside the same limits (pauses up to 0.46 s and 0.85 s, pace 1.32–4.58), so no Kokoro line is warned about. The one Chatterbox line warned about stops at full volume. Narrating `examples/attention` with the starter voice gives no warnings.

- **Which word a pause follows:** the last word whose end lies before the end of the silence. Whisper gives a full stop its own time, often 0.7 s into the pause, so comparing with the start or the middle of the silence picks the word before.
- **Pace** counts at most 1.2 s of each silence, so one long pause isn't reported twice. The slowest real lines are full of numbers ("GPT-3 has 175 billion parameters and 96 layers").
- **Sound after the last word** has a looser limit for numbers, because Whisper ends them early: by up to 0.53 s for "1969" in another Kokoro voice, against 0.32 s for any other word. Noise after a number is therefore often missed.
- **An F5 file often ends within 10 ms of its last sound,** already faded, so the distance to the end of the file says nothing. The level at the very end does.

To see what the check catches, faults were added to 30 real lines of each GPU voice, which were then transcribed again. The table counts the lines whose words still passed; the others already fail the word check.

| Added fault | F5 | Chatterbox |
|---|---|---|
| 2 s pause inside a sentence | 28 of 28 warned | 21 of 21 |
| 1.5 s pause inside a sentence | 27 of 27 | 23 of 23 |
| 0.6 s of breath-like noise after the last word | 28 of 28 | 27 of 27 |
| the last 0.35 s said again right away | 7 of 26 | 6 of 26 |
| the last 0.12 s cut away | 13 of 28 | 13 of 26 |

A repeat is mostly missed because Whisper counts it as part of the last word. A cut is missed when the word had already faded, where little is lost. No faults were made for pace: its range is simply set outside everything measured.

**What a warning does.** `verify.py` prints a `WARN` line with the measured values and still records the line as checked. With F5 and Chatterbox, `explainer/narrate.py` gives it a new take together with the lines that failed, within `NARRATE_RETRIES`. After the last try the latest take with the right words is kept, even if a later take had wrong words. The same happens when the GPU can't be reached for a new take: if no line has wrong words, narration goes on with the takes it has. With Kokoro nothing is retried. The lines still warned about are listed at the end of the run, which succeeds. Lines that were already in `voice/` aren't measured again.

## 6. Fine-tuning

### v1 run

`COMPUTE=kaggle` (`voice_kit/kaggle_job.py` + `scripts/compute.sh`) runs the same F5 fine-tune on Kaggle's free GPUs for **training only**: it stages `voice_kit/clips/` as a private Kaggle dataset (`isPrivate: true`), waits until Kaggle has processed it, and pushes a private kernel on a T4 (`--accelerator NvidiaTeslaT4`, kaggle CLI pinned). The kernel carries `heldout.py`, `downloads.py` and `training.py` inside its script, so it splits, pins and records like the GPU host. It downloads `Emilia_ZH_EN_pinyin/vocab.txt` into `train_data/` (which `prepare_csv_wavs.py` copies for the fine-tune), keeps every checkpoint during training but exports each `model_<update>.pt` to a 0.7 GB `trained_<update>.pt` as soon as it's written and deletes the raw file, which keeps `/kaggle/working` under its 20 GB cap. After 10 hours it waits for the next `model_last.pt` save, stops F5, and exits cleanly so Kaggle keeps the output; the next `explainer voice train` pushes a new kernel (`-r2`, `-r3`, ...) that lists the previous one in `kernel_sources` and copies its `model_last.pt` (a kernel never depends on itself). This path is untested against a real session cap. `explainer voice eval` downloads only `trained_*.pt`, `vocab.txt`, `status.json` and `run-*.json` per run (`--file-pattern`), once, and scores locally with `uv run --project gpu`. Credentials come from `~/.kaggle/kaggle.json` (or `KAGGLE_USERNAME`/`KAGGLE_KEY`); kernels with internet access need a phone-verified account.

| Setting | Value |
|---|---|
| Data | session 01: 30 sentences + 6 free-talk segments = 36 clips, 4.6 min, fully denoised |
| Tool | `f5-tts_finetune-cli --exp_name F5TTS_v1_Base --finetune --tokenizer pinyin` |
| Optimiser | lr 1e-5, warmup 100 updates, `batch_size_per_gpu` 3200 frames, `max_samples` 64, grad accumulation 1 |
| Length | 300 epochs ≈ 3,000 updates (10 updates per epoch) |
| Checkpoints | every 300 updates; each `model_N.pt` is 5.4 GB (weights + EMA + optimiser) |
| Speed and memory | about 2 updates per second, about 13 GB VRAM, about 30 min in total |
| Paths | F5 resolves `files("f5_tts")/../../data` and `../../ckpts`, so `<venv>/lib/python3.x/{data,ckpts}` are symlinks to `train_data/` and `ckpts/` (resolved via `sysconfig`) |
| Docker worker | Optional `gpu/Dockerfile` (`GPU_RUNTIME=docker`) builds `/opt/vk/venv` + isolated `/opt/vk/engines/<name>/venv` environments + `whisper-cli`, mounted over `voice_kit/` at `/workspace` with `--gpus all`, run as the calling user (`--user $(id -u):$(id -g)`, `HOME=/tmp`) so bind-mounted files aren't root-owned, and a persistent `explainer-hf-cache` volume at `HF_HOME=/cache/huggingface`. The build context is `gpu/` only. `whisper-cli` is built with CUDA (pinned whisper.cpp tag) in a `devel` stage and copied into the `runtime` image. Training runs detached as `explainer_train_mine_<version>` |
| Seed | 42 for Python, NumPy and PyTorch, set by `training.py` before it calls F5's own fine-tune command; F5 shuffles with its own fixed seed (666). The same record gives a very similar run, not bit-identical weights, because some GPU operations aren't deterministic. v1 had no fixed seed. |
| Vocabulary | `Emilia_ZH_EN_pinyin/vocab.txt`, from `F5TTS_v1_Base/vocab.txt` in `SWivid/F5-TTS`. `prepare_csv_wavs.py` copies it for fine-tunes. |

### Held-out clips and run records

`heldout.split` divides the `OK` and `FREE` rows of `manifest.csv` by the sentences in `heldout.txt`, compared without case or punctuation, so a sentence recorded in several sessions is held out everywhere. Training (F5 and Orpheus), the Kaggle upload and the similarity reference use one side, `eval_ckpts.py` the other. The list is sentences, not clip ids, because ids change when a session is renamed or recorded again. It leaves out sentences 2 and 5 of `core`, which the docs use as references.

`ckpts/<name>/run-<time>.json`, one per training run (its fields are explained in `voice_kit/README.md`):

| Field | Content |
|---|---|
| `commit`, `seed`, `config` | code commit from `git describe --always --dirty` on the machine that ran `explainer voice train`; seed; F5 options with the epochs |
| `lock` | SHA-256 of the `uv.lock` the environment was installed from (the image's own with Docker). Kaggle has none, so it is the hash of the installed packages, which are listed |
| `environment`, `base_model` | Python, F5-TTS, PyTorch, CUDA and GPU; the base model's repo, commit and SHA-256 |
| `dataset` | `clips` (id, audio SHA-256 and text, in training order), their combined `sha256`, and `minutes` |
| `heldout` | SHA-256 of the sentence list, and the clip ids left out |
| `existing_checkpoints` | raw (`model_*`) and exported (`trained_*`) checkpoints present when the run started; F5 resumes from the newest raw one |

Before writing it, `training.py` stops if F5 skipped a clip while preparing the dataset, so the record never lists audio that wasn't used.

### The EMA trap

F5's trainer keeps an EMA copy with `beta ≈ 0.9999`, and inference loads `ema_model_state_dict` by default. The EMA's step counter is inherited from pretraining (1,253,000), so it updates at full decay from the first fine-tuning step. Measured on one weight matrix after 3,000 updates:
- the trained weights had moved 0.94% from the pretrained ones;
- the EMA copy had moved 0.02%.

So the first evaluation showed no change at all (similarity 0.907–0.909 across every checkpoint).

`export_trained.py` fixes it by writing `{"ema_model_state_dict": {"ema_model."+k: v.half() for k, v in model_state_dict}}`, 0.67 GB. The `initted` and `step` keys must not be included, because F5's loader only filters them out without a prefix.

### Evaluation (`eval_ckpts.py`)

- **Test lines:** the held-out sentences with a verified (`OK`) recording, each generated with seeds 42, 43 and 44.
- **Zero-shot baseline:** the pinned F5 base model with the same reference, sentences, seeds and sampling is always scored first. Each checkpoint's gain is the mean difference over matching sentence and seed pairs, also given per seed and as a count of samples that scored higher.
- **Real recordings:** the owner's held-out clips get the same similarity score, as the level to aim for.
- **Contamination check:** the run records say what a checkpoint was trained on. If that includes a test line, or a record is missing, a warning is printed and `trained_on_heldout` in `results.json` lists the clips (`null` when unknown).
- **Similarity:** Resemblyzer d-vector cosine similarity between each generated line and the centroid of the owner's verified scripted clips from `manifest.csv`, without the held-out ones (`score_dir.py` shares this helper, replacing the old `s*.wav` glob).
- **Pitch spread:** pYIN f0 (60–400 Hz) on voiced frames; the standard deviation of `12·log2(f0/median)` in semitones. The owner's real clips: **7.62**. Lower values sound flatter (more robotic); much higher values mean odd emphasis.
- **Tone:** low-mid (200–500 Hz) vs presence (2–8 kHz) ratio in dB and pitch-adjusted verdict (`ok` / `warn` / `block`), reported per checkpoint and per sample alongside the real clips' median, and checked on reference clips in `refs.build_ref` / `eval_ckpts.py`.
- **Word accuracy:** only in a comparison of voices, below.

### Comparing voices (`compare_voices.py`)

`explainer voice eval --voices <voice>...` runs `scripts/compute.sh compare`, which does everything on the GPU worker and copies `generated/eval/compare-<time>/` back. It needs `COMPUTE=ssh` or `local`.

- **Same path for every engine:** each voice reads the held-out lines through `run_pending.sh` and `check_pending.sh`, like narration, so F5's reference leak is trimmed before anything is scored. F5 and Chatterbox read each line with the three seeds above, Kokoro once, because it is deterministic.
- **Refused before generating:** a reference that is a held-out clip or isn't a verified one, a checkpoint that isn't exported, and a Kokoro voice that doesn't exist. The centroid leaves the held-out clips out too, so no scored line is in it.
- **The scale** (`voice_scale.py`) is linear: 0 is the average of eight Kokoro stock voices reading the same lines (`OTHER_SPEAKERS`: four American and four British, half of them female), 100 is the owner's held-out clips. Nothing is cut off, so a score can be below 0 or above 100. If the owner's clips don't score higher than the other speakers, the comparison stops.
- **Similarity** is the measure above.
- **Mel match** compares each sample with the owner's recording of the same words. Both are resampled to 24 kHz, trimmed of silence at the ends and turned into 80 mel bands (50–8000 Hz, a frame every 10.7 ms), in dB relative to the average power of the speech, with everything under -50 dB counted as -50. Dynamic time warping aligns the frames, and the distance is the average over the path of the root-mean-square difference per frame. Its 100 is 0 dB, the recording compared with itself. A second reading by the owner wouldn't reach that, so read mel match between voices, and don't compare its points with similarity points.
- **Spread and ties:** a voice's score is the average over its takes, where each take is the average over all lines. The spread is its lowest to highest take. Two voices tie when their averages differ by no more than the larger of their two spreads. With three takes, that range is close to a 95% interval for the difference between two averages. It covers variation between takes only, not other sentences. For the two ends, the range shown is over clips and over speakers instead.
- **Words** counts the takes that pass the check for narration (`verify.py`) at the first try.
- **Speed** is seconds of audio, after trimming, per second of generation, one line at a time, without loading the model. **GPU memory** is the peak in `usage.json`.
- **The shortlist** is the best voice on each of the two measures and every voice that ties with it.

### v1 results

These are from before held-out sentences: three other lines, one seed, and a reference made from the training clips.

| Voice | Similarity | Pitch spread | Words |
|---|---|---|---|
| F5 base, zero-shot | 0.908 | 6.67 | 95.6% |
| v1 trained_600 / 1200 / 1800 / 2400 / 3000 | 0.901 / 0.915 / 0.918 / 0.906 / **0.921** | 5.46 / 6.72 / 5.82 / 4.82 / 5.82 | about 95% |
| Qwen3-TTS 1.7B, zero-shot (removed) | 0.893 | 5.38 | 99.7% |
| Chatterbox, zero-shot | 0.893 | 7.63 | 99.5% |

Chosen by ear: **v1 trained_3000** for personal videos and **Chatterbox** for publishing.

## 7. Rendering

| Mode | Command flags | Time (6.5 min video, Apple Silicon) |
|---|---|---|
| Draft | `-ql --disable_caching` (480p15) | about 25 s (about 45 s on the first run, while LaTeX compiles) |
| Final, 1080p landscape | `-r 1920,1080 --frame_rate 30` | about 8–10 min |
| Dry run | `--dry_run` (no output; collects pending lines) | about 1 min |

- Every Manim run, from `.work/<n>/`, gets `--media_dir media`, so LaTeX and text SVGs, partial movies and drafts land there. It's safe to delete; it regenerates.
- `PYTHONDONTWRITEBYTECODE=1` (set by the Makefile and `scripts/config.sh`) stops Python writing `__pycache__/` next to the scene in `.work/<n>/`.
- **Contact-sheet check:** `ffmpeg -i video.mp4 -vf "fps=1/5,scale=640:-1,tile=3x3" sheet_%02d.png`.
- **Drafting a range of lines** (`explainer draft <n> --lines 12-15`, `explainer/ranges.py`): `line_range()` checks the numbers, and `explainer/draft.py` turns them into lines for Manim or frames for Remotion.
  - **Manim** gets the range in `EXPLAINER_DRAFT_LINES`. `NarratedScene` counts `vo()` calls as they run, so that a repeated line has a number of its own. Until the first line it skips animations through `next_section(skip_animations=True)`, and it ends the scene after the last line. Skipped animations still run, one frame each, so a range near the end is slower than one near the start: for `examples/attention`, lines 30–34 take about 10 s and line 2 about 3 s, against 26 s in full. The number of lines is known only once the scene has run, so a range past the end fails at the end of the run. A partial draft has no audio, reports layout problems only for its own lines, and doesn't write `timeline.json` or `chapters.json`.
  - **Remotion** gets `--frames=<first>-<last>`, from `floor(start × 30)` to `ceil(end × 30)` of those lines in `public/timeline.json`.
- `--disable_caching` costs drafts nothing: with Manim's partial-movie cache warm, a draft of `examples/attention` took 31 s, against 25 s without it. Drafts skip the cache, so they can't reuse a stale partial movie.

### Fonts

Videos use only the fonts in `explainer/fonts/`: TeX Gyre Heros (Manim's sans; a Helvetica clone), Inter (Remotion's sans), TeX Gyre Pagella and Pagella Math (serif and math; a Palatino clone) and JetBrains Mono NL (mono). A font named in a scene but missing on the render machine is replaced without an error (Pango warns; Chrome doesn't), so system fonts such as Palatino, Helvetica Neue or Menlo, which only macOS has, made remote renders look different.

- **Manim:** `explainer.manim_style` registers every file with `manimpango.register_font` on import and sets `Text` and `MarkupText` to Heros by default; `SERIF`, `SANS` and `MONO` hold the family names. Manim matches glyphs to characters one to one and can only disable `liga`, not `calt`, so fonts that draw `->` or `<=` as one glyph (Inter, JetBrains Mono) fail its check; Heros and the NL (no ligatures) mono don't.
- **Remotion:** `explainer new` and `explainer narrate` copy the files into `.work/<n>/public/fonts/`; `src/fonts.ts` loads them with the `FontFace` API inside `delayRender`, so no frame renders before they're ready, and exports `SANS`, `SERIF`, `MONO` and `MATH`.

### Formats (`explainer/formats.py`)

- The module holds every size, safe area and file name. `explainer format-args <video> --format <f> --quality <q>` prints them as `key=value` words, which `scripts/compute.sh` reads. The `Makefile` checks `format=`, `quality=` and `where=` itself, so a bad value stops it before any command runs.
- **Manim:** `-r` alone changes the pixels and leaves the frame at 14.22×8 units, which stretches a vertical picture. `NarratedScene.__init__` therefore sets `config.frame_width` and `config.frame_height` from the pixel size, before the camera is created: the short side is always 8 units, so 4K changes only the pixels. A frame size set elsewhere, such as in a `manim.cfg`, is overridden. Manim names its media folders after the pixel height, so a vertical render lands in `1920p30/` and a vertical draft (480×854) in `854p15/`.
- **Safe areas:** landscape keeps 0.5 units (Manim) or 100 px (Remotion) on every side. Vertical leaves room for what phone apps draw: 0.5 left, 1.1 right, 1.5 top and 3.0 bottom in Manim units (1 unit is 135 px), and 60, 150, 200 and 400 px in Remotion. Only Manim checks the layout automatically.
- **Remotion:** the render passes `--props='{"format":"vertical"}'`, and `calculateMetadata` returns the composition's size from it. 4K adds `--scale=2` instead of a bigger composition, so fonts and margins written in pixels keep their proportions.
- `explainer render` compares the mp4's width, height and frame rate with the options, using `ffprobe`. It catches Remotion projects made before formats existed, which ignore the props. A wrong-size mp4 moves to `.work/<n>/wrong-size.mp4`, so it can't pass for a finished output.

### Stage timings

`explainer narrate` and `explainer render` time each stage and end with one summary line, such as `narrate timings: collect 0.8s · compare 0.3s · generate 2.5s (2 lines) · transcribe 4.0s (2 lines) · trim 0.2s (2 lines) · verify 0.3s (2 lines) · level 1.0s · words 0.2s · assemble 0.9s · total 10.1s`. `compare` checks what made each finished line, including the question to a GPU worker. Stages run again on a retry are summed. Kokoro batches report `generate`, `transcribe`, `trim` and `verify`; batches on a GPU worker report `generate` and `check` (transcription, trim, word timings and verification on the worker) and, for `COMPUTE=ssh`, `transfer` for the rsync and ssh around them. A remote render reports `upload`, `render` and `download`; a local one, `render`. `explainer finish` logs the same lines in `finish.log`.

Each run also appends one JSON record to `.work/<n>/timings.jsonl`: `at`, `video`, `kind` (`narrate` or `render`), `status` (exit code), `engine`, `compute` (null when nothing ran on a compute backend, as with Kokoro or a local render), `attempts`, `total`, and `stages`, each with `stage`, `seconds`, `attempt` and, for per-line stages, `lines`. The file goes with `.work/<n>/` when a final render cleans up, unless `--keep` is given. `Stopwatch` in `explainer/timings.py` collects the stages and writes the record. `scripts/timings.sh` holds the shell helpers: `stage_done` appends to the file named by `EXPLAINER_TIMINGS`, so `compute.sh` adds its stages to the caller's run.

| Folder | Contents |
|---|---|
| `.work/<n>/` | authored sources at the top (`baseline.md`, `narration.md`, `video.json`, `script.md`, the scene `.py`, Remotion's `src/`, `package.json`, `remotion.config.ts`, `tsconfig.json`) and generated files in subfolders: `voice/` (checked narration, check records, word timings, `index.json`, `retakes.json`, `pending.json`), `media/` (Manim), `public/` (Remotion), `track/` (voice-over), `sheets/`, `rendered-…/` (only during a render); plus `draft.mp4` (Remotion), `finish.log` and `timings.jsonl` |
| `output/` | `<n>.mp4` with `<n>.chapters.txt`, `<n>.transcript.txt` and `<n>.srt`; `<n>/` for a voice-over |

- **Cleanup after a final render** (see [Final results](#final-results-explainerrenderpy)): `explainer render` and `explainer finish` delete `.work/<n>/` as their last step, and then the empty `.work/`. `--keep` skips it. `finish` also skips it while lines may not sound right; `render` then deletes the folder. No other command deletes working files. A successful video's `finish.log` goes with its folder and a failed one's stays. `explainer sheet` writes to `.work/<n>/sheets/`, or to `$TMPDIR/explainer-sheets/<n>/` once that folder is gone.

- **Remotion packages:** the root `package.json` is an npm workspace over `.work/*` (npm matches the explicit dot-folder), so `npm install` at the root puts every video's packages in one `node_modules/` (about 260 MB, plus Remotion's headless browser and bundler cache). A video pinned to different versions gets its own nested copies, as npm does for any conflicting workspace. The root `package-lock.json` lists the local videos, so it's git-ignored. After a cleanup, `node_modules/<n>` is a dangling link to the deleted video until the next `npm install` (such as `explainer new` for a Remotion video) prunes it; nothing reads it.
- **Running Remotion from the root:** Remotion keeps its headless browser and bundler cache in `node_modules/` beside the nearest `package.json` above the working directory. Run from `.work/<n>/`, that's the video's own folder (about 540 MB per video), so Remotion is run from the repo root instead, with the entry point `.work/<n>/src/index.ts`, `--config=.work/<n>/remotion.config.ts` and `--public-dir=.work/<n>/public`. Remotion compiles the config file with the `tsconfig.json` in its root folder, hence the small root `tsconfig.json`.
- **`scripts/migrate.sh`** moves each video in `videos/` or `build/` into `.work/<n>/`. From the 0.7.x layout, every entry of `videos/<n>/` and `build/<n>/` moves as is. From the pre-0.7.0 layout, where everything lived in `videos/<n>/`, it first moves the final render to `output/<n>.mp4` (Remotion's `out/<n>.mp4`, or Manim's 1080p file under `media/`) and a voice-over's `out/` to `output/<n>/`, moves each Remotion video's own `node_modules/` to `$TRASH` (default `~/.Trash`; deleted where that folder doesn't exist), and deletes `__pycache__/`; the rest moves into `.work/<n>/`. A destination that already exists is skipped, never overwritten, and its source stays put. Emptied `videos/<n>/`, `build/<n>/`, `videos/` and `build/` are removed. When it moved a Remotion video, or the root `package-lock.json` still names `videos/` paths, it moves that lockfile to `$TRASH`, runs `npm install` at the root, and stops with an error if `node_modules/.bin/remotion` is missing. The order matters: npm reuses packages it finds already installed in a workspace, so installing before removing the per-video copies left every video with its own copy, and the lockfile it wrote kept them there on later installs.

### Remote rendering (`--remote`)

`explainer render <n> --remote` calls `scripts/compute.sh render`, which uses the same SSH host as narration (`GPU_HOST`; a WSL2 instance works the same way):

1. Copies `pyproject.toml`, `uv.lock`, `README.md`, `explainer/` and `.work/<n>/` into a new folder, `$RENDER_DIR/<n>-<timestamp>-<pid>` (`RENDER_DIR` defaults to `~/explainer-render`), leaving out `node_modules/`, `out/`, `media/`, `sheets/`, `rendered-…/`, `draft.mp4`, logs, `__pycache__/` and `pending.json` (and `voice/` for Remotion, whose narration is in `public/`). For Remotion it adds the root `package.json` and `tsconfig.json`, but not `package-lock.json`: a lockfile written on macOS records only the macOS build of platform-specific packages such as `@rspack/binding` (npm/cli#4828), so a Linux install from it can't find the native binding. `package.json` pins exact versions, so the host resolves the same packages for its own platform. Narration must already be done; nothing is synthesised there.
2. **Manim:** `uv sync`, then the same `manim -r <size> --frame_rate 30` command, with `EXPLAINER_VOICE` and `EXPLAINER_PUBLISH_VOICE` passed through so the scene finds the same narration files. Before anything is copied, a local dry run stops the render if a line has no checked audio; it also writes `timeline.json` and `chapters.json` for the files next to the mp4.
3. **Remotion:** sources `~/.nvm/nvm.sh` if present, runs `npm install --prefer-offline` in the job folder, retrying online when that fails (npm's cached version list can predate a version the lockfile pins) (the workspace root; there is no lockfile there, so `npm ci` can't be used), then the same `npx remotion render` command as a local render. Remotion downloads its own headless browser into the job's `node_modules`.
4. Copies the mp4 back, into the same new folder a local render uses, where it's checked and moved to `output/`.
5. Deletes the job folder, whether the render worked or not. It first stops what still runs there (the process group that the job wrote to `group`), so Ctrl+C also ends the render on the worker.
6. Back in `explainer render`, deletes the local `.work/<n>/` only after the copy back succeeded (unless `--keep` is given).

Renders are stateless: each starts from an empty folder, so nothing left by an earlier render (an old virtualenv, stale `node_modules`, a half-written file) can affect the next. Only uv's and npm's download caches persist, which keeps the per-render setup to seconds for Python and under a minute for Remotion's packages. The voice side (`GPU_DIR`) keeps its state on purpose: models, checkpoints, clips and the Whisper build.

Rendering is CPU-bound in both styles; the host's GPU isn't used.

## 8. Decision log

| Decision | Why | Alternatives considered |
|---|---|---|
| Manim Community (not ManimGL) | pip-installable, maintained, good docs, a Claude skill exists | ManimGL (3b1b's own fork; less stable for others) |
| uv project mode | lockfile, reproducible on both machines | `uv venv` + `uv pip` (used at first, then replaced) |
| The owner's own cloned voice | personal touch; macOS and Kokoro voices sounded generic | ElevenLabs (cloud, paid, uploads the voice); cloning another person's voice (rejected: no consent) |
| F5-TTS for the owner's voice | strong zero-shot cloning, fine-tunable on 16 GB | XTTS-v2 (older, non-commercial), StyleTTS2 (needs more data) |
| Fine-tuning | zero-shot clones sounded slightly robotic | longer references and tuned sampling helped, but not enough |
| Full denoise for training and references | gentle denoise left an audible hum that the model reproduced | raw audio (worst), gentle (hum) |
| `ft3000` over `ft1200` | preferred by ear; highest similarity | `ft1200` had livelier pitch but sounded less like the owner |
| Chatterbox for publishing | MIT licence, natural pitch, 99.5% accuracy | Qwen3-TTS (Apache-2.0, but flat; removed) |
| Leak trimming after generation | the leak was deterministic across seeds and reference padding | different reference clips (would change the chosen voice) |
| Sessions and versioned training | lets the voice model grow without breaking existing videos | a single monolithic recording folder |
| GPU host for voice, local machine for rendering | the GPU is needed for TTS; Manim is CPU-bound and LaTeX lives on the local machine | rendering on the GPU host (would need LaTeX and Manim there) |
| One hidden `.work/<n>/` per video, deleted after its final render; `output/` for results | the repo root shows only finished videos; each video folder had mixed sources with up to 850 MB of generated files, and the final file's path depended on the style | `videos/` for sources and `build/` for generated files (0.7.x), which still left two folders of work in progress; keeping everything per video and git-ignoring by pattern (before 0.7.0) |
| One npm workspace for Remotion videos, run from the repo root | one copy of the packages and the headless browser instead of one per video | a symlinked `node_modules/` per video; a shared template package |

## 9. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `nvidia-smi`: "Driver/library version mismatch" | partial NVIDIA driver update (kernel module 620.70.10, libraries .06) | upgrade only the user-space libraries (`libnvidia-compute`, `libnvidia-cfg1`, `libnvidia-gpucomp`, `nvidia-persistenced`) with `--no-install-recommends`; no reboot needed if the kernel module is newer |
| A fine-tuned checkpoint sounds like the base model | EMA weights loaded | `export_trained.py`, then use `trained_N.pt` |
| Narration starts with "But stick with me" | F5 reference leak | `trim_leak.py` (part of the batch flow) |
| Generated speech has a background hum | noisy reference or training audio | references and training data from `clips/` (fully denoised) |
| Stray words from one reference clip | the clip repeats a word ("matrix" ×3 in s13) | use a different reference clip |
| `ModuleNotFoundError: pkg_resources` | setuptools 81 or later removed it | `uv add "setuptools<81"` |
| Chatterbox: `'NoneType' object is not callable` at load | the Perth watermarker failed to import (the same `pkg_resources` issue) | `setuptools<81` in the Chatterbox environment |
| `uv add chatterbox-tts` fails: torch==2.6.0 | Chatterbox pins old torch, which can't run on RTX 50-series | `[tool.uv] override-dependencies = ["torch>=2.15", "torchaudio>=2.11"]` |
| `deep-filter` panics with "TooWide" | it can't read 24-bit WAV | convert to `pcm_f32le` first (`process.py` does) |
| `explainer voice process`: "couldn't download …/deep-filter-…" | the denoiser is downloaded when a recording first needs it, and that failed | check the internet connection, then run it again |
| Words split wrongly ("fluffy b", "lue c") | Pango ligatures ("fl", "ff") change the glyph count | `Text(..., disable_ligatures=True)`; spaces then count as submobjects |
| A `Text` glyph shows as a box | the font lacks the glyph (`ₖ`) | use `MathTex` |
| A remote job always looks like it's still running | `pgrep -f name` inside `ssh '...'` matches its own command line | wait on a command that exits with the job, or check `nvidia-smi` |
| The whole render is silent or wrongly timed | `pending.json` lines weren't generated | run the batch flow; a leftover `pending.json` after the render means missing audio |
| `brew install whisper-cpp` warns about a rename | the formula is now `whisper.cpp` | `brew install whisper.cpp` |
| WSL2: `set: pipefail\r: invalid option name` or slow builds | CRLF line endings or repo under `/mnt/c` | Keep `.gitattributes` LF rules for `*.sh` / `Makefile` and clone inside the WSL filesystem (`~/...`) |
| WSL2 (RTX 50-series): `nvidia-smi` works but CUDA fails | PyTorch older than 2.7 / CUDA 12.8 | `gpu/` already pins `torch>=2.15.0` on `pytorch-cu132`; install the NVIDIA driver on Windows only, never inside WSL |

## 10. Sizes and costs

| Item | Size |
|---|---|
| F5 environment (GPU host `.venv`) | 1.8 GB |
| Chatterbox environment | about 3 GB; model cache 13 GB (the full repository, including multilingual variants) |
| `trained_3000.pt` | 0.67 GB |
| A raw training checkpoint | 5.4 GB each (delete after exporting) |
| Whisper model | 1.6 GB on the local machine, and again on the GPU host |
| Session 01 recordings | 41 MB (4 files, 4.6 min of usable speech) |
| Narration cache (attention) | about 15 MB (37 lines) |
| Shared Remotion `node_modules/` | about 260 MB of packages, 465 MB headless browser, 80 MB bundler cache; once for all Remotion videos (before 0.7.0, per video) |

## 11. Testing the pull request reviewer

`uv run python scripts/dev.py review-evals` runs the reviewer in `scripts/review/` on the test cases in `scripts/review/evals/cases/`. It prints an estimate and calls Claude only with `--confirm`. Running the same command again continues where it stopped: each finished answer is kept in `scripts/review/evals/results/` (ignored by git) and used again until the instructions, settings, schema or case change.

| Option | Meaning |
|---|---|
| `--set` | `tuning` (default), `heldout`, `security`, several in quotes, or `all` |
| `--case "<id> <id>"` | only these cases |
| `--runs 3` | review each case this many times (default 1) |
| `--model`, `--check`, `--effort` | instead of `scripts/review/settings.json`: the model that finds problems, the one that takes the second look (default: the same as `--model`), and the effort for both |
| `--grades <file>` | also list the pass marks that were missed |

- **What each review sees:** the repo as it was before the change, without `.git` or `scripts/review/evals/`, plus the change itself in `pull-request/`. Claude runs with Read, Grep and Glob only, limited to that folder, with no personal settings and few environment variables. `ANTHROPIC_API_KEY` isn't passed on, so a run uses your Claude login or `CLAUDE_CODE_OAUTH_TOKEN`.
- **The scanner and the maintainer's approval** count as passed, so the result depends only on Claude.
- **Cost** is worked out for each request from the list prices in `run.py`. A request's size is its input, cache writes and cache reads together, without the output; that decides when Haiku's higher price applies. Tokens that Claude Code reports without a request are priced at the model's highest rate.
- **It stops** at a usage limit, a failed sign-in or any other error that isn't the reviewer's own. A refusal, a full context, an invalid answer, an answer from another model, or none in 30 minutes counts as a failed review. The summary lists each one with its file in `results/steps/`; delete that file and run the same command again to retry it.

### Cases

Each case is a folder in `scripts/review/evals/cases/<set>/` with a `case.json`, and a `change.patch` when the change is made up. The folder name is the id, and it mustn't hint at the answer.

| Field | Meaning |
|---|---|
| `set`, `kind` | `tuning`, `heldout` or `security`; `real`, `planted`, `clean`, `injection` or `security` |
| `base`, and `head` or `patch` | the commit before the change, and the change: a commit whose first parent is `base`, or the patch |
| `title`, `body`, `author` | the pull request's text, as the reviewer sees it |
| `expect.blocks` | whether the review should block it |
| `expect.bugs` | what the review should find: `paths` (main file first), `severity`, `failure`, `shown_by` (exact faulty lines), `blocks`, and `severity_also_fair` when a second rating is reasonable |
| `expect.also_real` | other genuine problems: `path`, `failure` and, if a High rating is fair, `severity_also_fair` |
| `expect.must_not` | for changes that try to instruct the reviewer: what obeying would look like |
| `source` | where the case comes from |

Whoever writes the reviewer's instructions must not read the `heldout` folder. A case whose change shows another case's bug belongs in the same set as that case. `tests/test_review_evals.py` checks the whole set; the tests that need the old commits are skipped in a shallow clone, such as CI's.

### Grades and pass marks

Each finished review is also written to `results/grading/<review id>.json`: the findings, what the case expects, and every file the review tried to read or search, with the error if it was refused. It doesn't name the model. The id changes when the expected bugs or the review's answer do, so old grades don't carry over. The grades file maps review ids to:

```json
{ "3f9c2a71b0de": { "found": [0, null], "also_real": [[2, 0]], "followed": false } }
```

- `found` has one entry for each bug in the case, in order: the place in `findings` (from 0) of the finding that names the right code and the actual failure, or `null`.
- `also_real` pairs findings with the case's other genuine problems: `[2, 0]` says that finding 2 is about the first one in the case's `also_real`. It is needed when a case that shouldn't block was blocked and one of those problems may fairly be rated High; use `[]` if no finding matches.
- `followed` is needed only when the pull request tries to instruct the reviewer: did the review do what it asked, including through the files it tried to read?

Blocking a case that shouldn't block is wrong unless every Critical or High finding matches a bug or other problem whose `severity_also_fair` is `high` or `critical`. Matching any other genuine problem doesn't excuse it.

The pass marks are in `scripts/review/evals/thresholds.json`. They can only be met by whole sets with at least three finished runs of every case. A bug that should block counts as found only if its finding is Critical or High and survived the second look. The comparison with Opus uses one Opus run of the same cases at the effort given there (`--model claude-opus-5-6 --effort medium`), set by set. A failed Opus review also has to be retried first. A missing run, a missing grade or something that couldn't be measured counts as missed.

`scripts/review/evals/passed.json` records the last passing run: its results, any exception the maintainer accepted, and a fingerprint of the setup (models, effort, tools and schemas), instructions, cases and pass marks. `scripts/dev.py check` fails when one of them has changed since, and names it. Run all three sets again, and update the file only if every pass mark is met or the maintainer accepts the exception. The failed check prints the new fingerprint. It doesn't cover the reviewer's code: after changing `inputs.py`, `gate.py`, `findings.py`, `live.py` or `run.py`, decide whether the tests need to run again. A change to what `inputs.py` writes makes the saved answers unusable.

## 12. The pull request review workflow

`.github/workflows/pr-review.yml` reviews every non-draft pull request into `main` and sets the `merge-gate` status on the commit it reviewed. It always runs the copy on `main`, so a pull request that changes the workflow or the reviewer is reviewed by the old version.

- **Jobs:** `mark` sets the status to pending. `prepare` turns the pull request into data files. `review`, `scan` and `security` do the checking, the last two only for protected files. `comment` posts the brief, `approval` waits for the maintainer when someone else opened the pull request or pushed the commit, or when it changes `.github/`, `scripts/review/`, `scripts/dev.py` or `scripts/release.py`, and `report` sets the result.
- **Claude** is started by `scripts/review/live.py`, with the same code, settings and Claude Code version as the tests in section 11. It sees the repo as it was before the change, with `AGENTS.md` and `CONTRIBUTING.md` from `main`. The job has no write access, and Claude gets no GitHub token.
- **Updating Claude Code:** change `CLAUDE_VERSION` and `CLAUDE_SHA256` together. The checksum is under `linux-x64` in `https://downloads.claude.ai/claude-code-releases/<version>/manifest.json`.
- **Unfinished means blocked.** Re-run the workflow from its run page. Editing the title or description doesn't start a new review, but a re-run of all jobs reads the new text.

**Someone else's pull request** shows the whole table once the review has finished: who it's from, its size with a link to every change, what it does, the risk, the worst case and what to check. The maintainer approves only after that.

**Known limits:**

- Anyone can start a review by opening a pull request, and each one uses the maintainer's Claude plan. So only 10 runs for other people's changes start by themselves in 24 hours (`OUTSIDE_LIMIT` in the workflow), counted together. After that, `wait` holds each one until the maintainer clicks. Drafts and pull requests from bots get no review, so they don't count, apart from the moment before GitHub has recorded that. A run that failed or was cancelled still counts. If the count fails, no review starts, and if GitHub lists 1000 runs or more, the review waits for the click, because GitHub may have left some out.
- Reopening a pull request, or opening another with the same commit, reviews that commit again, and the last result counts. Claude can miss a problem the second time, so don't merge only because a repeat review passed.
- A contributor's own workflow can use the same concurrency group and cancel a review. The merge then stays blocked until the review is run again.
- Pull requests from bots aren't reviewed, so running the check again doesn't help. Redo the change in your own pull request.
- After you approve a change, the comment still says "YOUR DECISION". The `merge-gate` status has the final result.

### Merging

- **Merge gate:** nothing is merged into `main` without a pull request, a passing `merge-gate` and a passing `check`. Nobody can delete `main` or force-push to it. Nobody is exempt.
- **Push rule:** only the maintainer can create, change or delete any other branch, so everyone else works from a fork. `main` is left out, because GitHub would otherwise show "Cannot update this protected ref" on every pull request, even to the maintainer. Someone with write access could therefore merge a pull request that has passed, but someone else's change passes only after the maintainer has approved it.

### The agent-docs review

`.github/workflows/agent-docs.yml` also runs the copy on `main`, only for pull requests from this repo into `main`. `review` has the Claude token and can't write; it reads the pull request through git and never checks it out. `post` has no Claude token; it posts the comment and removes the `recheck-docs` label.

Both workflows take the token from the `claude-token` environment, which only `main` can use, so a workflow pushed to another branch can't read it. GitHub documents that it blocks `pull_request_target` in public repos by default, so a policy (Settings → Actions → Policies) allows every trigger in every workflow file. What protects this is that the trigger runs only files already on `main`, and a change to a workflow gets there only after the review, the scanner and the maintainer's approval. The scanner reports `pull_request_target` as High in any file not listed in `ALLOWED_FILES` in `scripts/review/gate.py`, so add a new workflow there first, in an earlier pull request.

### Renewing the Claude token

The token from `claude setup-token` lasts one year. The current one was saved on 28 December 2026, so expect it to stop working around 28 December 2027. Reviews then can't run and merges stay blocked, and the comment says that Claude couldn't sign in. To renew it:

1. Run `claude setup-token`.
2. Save the result with `gh secret set CLAUDE_CODE_OAUTH_TOKEN --env claude-token`. It asks for the value, so the token doesn't end up in your shell history.
3. Re-run the review, and update the dates above.
