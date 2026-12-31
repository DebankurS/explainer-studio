# Technical notes

What someone changing the code needs and can't see in the code itself: file formats, limits with their reasons, and what makes audio again. Other subjects have their own page:

- making a video in each style: [`docs/STYLES.md`](STYLES.md)
- recording, training and choosing a voice: [`voice_kit/README.md`](../voice_kit/README.md)
- how pull requests are reviewed, and [how to renew the Claude token](PR_REVIEW.md#renewing-the-claude-token): [`docs/PR_REVIEW.md`](PR_REVIEW.md)
- how the upkeep bots choose a step and count their Claude runs: [`docs/UPKEEP.md`](UPKEEP.md)

`<n>` stands for a video's name, and `<key>` for the id of one narration line.

## From script to video

`explainer finish` does all of this in one go: steps 3 to 9 are `explainer narrate`, and 10 to 13 are `explainer render`. Files without a folder are in `explainer/`.

| | Step | File |
|---|---|---|
| 1 | Read the command line and run the command | `app.py`, `video_commands.py`; `finish.py` for `finish` |
| 2 | `explainer new`: make `.work/<n>/` from a template. Then you write the script or the scene | `new.py`, `templates/` |
| 3 | Collect the lines: from `script.md`, or from a dry run of the Manim scene | `narrate.py`, with `script.py`, or `video.py` and `manim_style.py` |
| 4 | Check the voice and the names, and turn names into their spoken form | `narrate.py`, `voice.py`, `pronunciations.json` |
| 5 | Find the lines that need audio: new ones, and those whose voice changed | `voice.py` (`tts()`), `voice_kit/changed.py`, `voice_kit/made_by.py` |
| 6 | Speak them, on this computer or on the GPU worker | `voice_kit/engines/kokoro_gen.py`; or `worker.py`, `scripts/compute.sh`, `voice_kit/run_pending.sh` and the engine it picks in `voice_kit/engines/`, or `voice_kit/narrate.py` for F5. Kokoro runs there only with `--remote` or `EXPLAINER_REMOTE=yes` |
| 7 | Transcribe, cut off a leaked reference, compare with the script, measure pauses and pace | `voice_kit/transcribe.py`, `voice_kit/trim_leak.py` and `voice_kit/verify.py` (on the worker through `voice_kit/check_pending.sh`), with `words.py`, `delivery.py`, and `line_match.py` (which uses `line_tokens.py`, `spoken_numbers.py` and `sounds.py`) |
| 8 | Keep the lines that passed, and try the others again | `voice_kit/accept.py`, `checks.py`, `narrate.py` |
| 9 | Level the sound, time the words, and build the track for Remotion or a voice-over | `loudness.py`, `words.py`, `script.py` |
| 10 | Stop if a line has no checked audio, and build the track again from the script | `render.py`, `checks.py`, `script.py`; `manim_style.py` for a scene |
| 11 | Render the pictures, here or on the worker. A voice-over has none | `render.py`, with Manim (`video.py`, `manim_style.py`), Remotion (the video's `src/`), or `scripts/compute.sh` |
| 12 | Check the mp4's size, and write chapters, transcript and subtitles | `formats.py`, `publish.py` |
| 13 | Move the result to `output/`, or to the folder in it that already has the video, then delete `.work/<n>/` | `render.py`, `results.py` |

- **Previews:** `draft.py` makes drafts, for Remotion with the track from `script.py`, and `sheet.py` makes the pictures of a draft or render.
- **Watching results:** `play.py` is the server behind `explainer play`, and `player.html` its page.
- **Finding and moving results:** `results.py`, also for `explainer move`.
- **Used by most steps:** `config.py` (settings and paths), `video.py` (a video's folder and style), `result.py` (what a command returns), `timings.py`.
- **Not part of this path:** `setup.py` and `shortcut.py` prepare the computer, and [your own voice](#your-own-voice) has its own files.

## Commands

- **To add a command,** add it to `EVERYDAY` or `OTHERS` in `explainer/video_commands.py`, or to `VOICE` in `explainer/voice_commands.py`. What both need, such as asking for a missing option, is in `explainer/command.py`. Then run `uv run python scripts/dev.py docs`, which writes the README's command tables from the parser. `scripts/dev.py check` fails while they differ.
- **Settings:** a line in `config.env` is `KEY=value`. The value can be in quotes, and ` # a comment` can follow it. Nothing is expanded, and the last line for a key wins. A variable in the environment wins over the file, unless it is empty. Python and the shell scripts read the file through the same code, `explainer/config.py`.
- **Results:** every public command returns a `Result`. An expected failure has `ok=False`, a stable `reason`, and a `next` step. The exit code is 0 for success, 1 for failure and 2 for wrong usage.
- **`--json`** prints the result as one object on standard output, and everything else goes to standard error. A tool that a command starts must therefore not inherit standard output.
- **`--help` stays quick** because each command imports its code only when it runs. Importing `explainer` loads no large package either.
- **Missing options** are asked for only when a person is at the keyboard and `--json` is absent. Otherwise the command stops with `missing_option`.
- **The `Makefile`** stays until the end of February 2027. Each target prints the `explainer` command that replaces it, then runs it. Options that only the `Makefile` passes are left out of the help. `tests/test_make_notices.py` checks the notices, and that no document or message still names a `make` command.

### The `explainer` shortcut

`explainer setup` installs `launcher/` as an editable uv tool. The launcher has no packages of its own. It starts the project through `uv run --project <copy>`, so the lock file applies; installing the whole project as a uv tool would ignore it.

- **Which copy runs:** the nearest folder above the current one that holds the launcher, otherwise the copy it was installed from. If setup never ran in the nearest one, the launcher stops, so a downloaded copy can't run its code. The list of trusted copies is `copies.json` in the tool's own folder, where a copy can't add itself.
- **Moving the copy it was installed from** breaks the shortcut until setup runs again.
- **The current folder can be anyone's,** so nothing may be loaded from it. That is why Python starts with `-P`, why the launcher doesn't use `uv run explainer` (it would run a zip file of that name in the current folder), and why it sets `NoDefaultCurrentDirectoryInExePath`, which stops Windows from looking for `uv` there first.
- **Setup never replaces another program called `explainer`,** and never fails because of the shortcut. Run through the shortcut, it leaves the shortcut alone, because Windows can't replace a running program.

## Working files

| File in `.work/<n>/` | Contents |
|---|---|
| `baseline.md`, `narration.md`, `script.md`, `<n>.py`, `src/` | what you or an agent wrote |
| `video.json` | choices that belong to the video: `format` (`landscape` or `vertical`; missing means landscape) and `voice` (the voice string that `--publish` saved). Code that changes it must keep the keys it doesn't know |
| `voice/` | narration: `<key>.wav` with the files below, `index.json`, `retakes.json`, `skipped.json`, `delivery.json`, and `pending.json` during a run |
| `lines.json` | the lines of a Manim video, each with `index`, `text` and `voice`, saved when it is narrated, and the voices chosen then for the video and in `config.env`. Its time is when the scene was read, so a scene changed since then is newer |
| `timeline.json`, `chapters.json` | written by every full Manim run. Chapters are `[{title, start}]`. The timeline has the [format of a voice-over's](STYLES.md#voice-over-style); `file` is null for a line without audio |
| `public/`, `track/` | the finished track of a Remotion video, or of a voice-over |
| `media/`, `sheets/`, `draft.mp4` | Manim's files, contact sheets, and a Remotion draft; all can be made again |
| `finish.log`, `timings.jsonl` | the log of `explainer finish`, and [stage timings](#stage-timings) |
| `rendered-…/` | exists only during a render |

`explainer new` prepares everything in `.work/<n>-starting/`, also `npm install`, and moves it to `.work/<n>/` only when all of it worked. A start that failed or was killed can therefore be repeated. A video's name can't contain `-`, so that folder can't be another video's.

## Narration

One run does these steps in order: collect the lines, check the voice and the names, compare with [what made the finished lines](#what-made-a-line), save the publish voice, generate, check, level, time the words, build the track. A run that can't start saves nothing.

- **Lines** are a script's paragraphs, or the `vo()` calls of one Manim dry run in the video's own shape. The scene writes its lines, each with its voice, to the file named in `EXPLAINER_LINES_REPORT`.
- **Each batch starts in an empty folder,** `voice_kit/generated/<n>_raw/`, so audio of an earlier batch is never used by accident. Only lines that pass the check move into `voice/`.
- **On a GPU worker, each try has a folder of its own,** `generated/<n>-<time>-<random>/`, because two computers can narrate videos with the same name at once. One call generates and checks it, and only checked audio is copied back. The folder is deleted afterwards, also after a failure or Ctrl+C, once what still runs in it has been stopped.
- **`run_pending.sh` and `check_pending.sh` are sent with each narration,** so a worker with older copies can't ignore what they are asked, such as the number of the try. They find the worker's `voice_kit/` through `VOICE_KIT`, and without it in their own folder.
- **With `--remote` or `EXPLAINER_REMOTE=yes`,** neither Kokoro nor Whisper starts on this computer, and Manim doesn't start to collect lines. The dry run is a job of its own in the `cpu` lane, and the narration queues after it with a new ticket. It gets the chosen voice in `EXPLAINER_VIDEO_VOICE`, because `video.json` has a new publish voice only once the run can start. A line without a transcript, from an earlier version, gets estimated word times.
- **The publish voice** is read from `video.json` in every later step, so a change to `config.env` doesn't switch the voice of a video. A scene that sets `VOICE` keeps that voice; if the video has a publish voice, narration then stops, because the video would mix voices or miss the licence that the publish voice was chosen for.
- **`--fresh`** drops the check records only once the GPU worker has answered, and old audio stays until a new take has passed. `redo` puts the take numbers back if the run can't start.
- **Narration never writes to `output/`.** Rendering does.

### Voice strings

| String | Meaning |
|---|---|
| `kokoro:af_heart`, `kokoro:af_heart:1.1` | Kokoro voice, and its speed. Names that start with `a` are US English, with `b` UK English |
| `mine:s05` | the original F5 model with a reference clip |
| `mine:ft3000:s02+s05:tuned` | F5 checkpoint 3000 of the first voice, two reference clips joined, and a sampling preset (`tuned` is 64 steps with a guidance of 1.5; `default` is F5's own) |
| `mine:ftv2-2400:s02+s05:tuned` | the same for checkpoint 2400 of version `v2` |
| `chatterbox:s02+s05` | Chatterbox with a reference |

### Keys and takes

- **The key** is the first 12 characters of `md5("<voice>|<spoken text>")`, with `|take<N>` added from take 1 on. Another voice string or text gives a new key and new audio, so changing how either is written orphans every finished line.
- **What made the sound isn't in the key:** a retrained voice or an updated engine keeps the key. The [record of the line](#what-made-a-line) covers that.
- **`retakes.json`** holds the take of each line, and the seed is 42 plus the take. `skipped.json` holds the highest take given up because its words were wrong, so the next take is always a new one.
- **A line without audio** is added to `pending.json` and gets an estimated length: 2.6 words per second, at least 1 second. Drafts and dry runs work with that.

### Pronunciations

`explainer/pronunciations.json` maps a written name to one spoken form for every voice, or to a form per engine with `*` for the rest. [`AGENTS.md`](../AGENTS.md#make-a-video-about-x) says how to choose an entry.

- Whole names are replaced, case-sensitive, also with a plural `s`, before a line goes to the engine. Subtitles, captions and word timings keep the written form.
- The key is made from the spoken text, so changing an entry generates again exactly the lines that contain the name.
- Before anything is generated, narration stops if an acronym, a mixed-case name or a word with digits has no entry. Names that look like ordinary words can't be found this way.
- There is no automatic search for the right form, because Whisper can only confirm names it knows. Spaced letters ("L L M") take about twice as long to say as the name itself.

### Checking the words

Whisper writes down what it hears, without temperature fallback, so the same audio gives the same text. That text is compared with the script word by word. Contractions are expanded, numbers become digits, and symbols and units get their spoken forms. Any difference fails the line, apart from these:

- **The same sound counts as the same word:** the same letters once joined ("data set" and "dataset"), the same number, or the same sounds from espeak-ng, without stress and vowel length. Up to three words can match up to three words.
- **Small words** may be missing or added: "the", "a", "an", "of", "and". Weak forms may swap, such as "and" heard as "in". A "$" that Whisper adds to an amount is ignored.
- **Names** may differ more: up to five words whose sounds are within 0.34 edit distance. Digits must be equal, "GPU" and "CPU" stay different, and a name can't absorb a negation. For a word in capitals that isn't spelt out the limit is 0.1, because it may be plain emphasis ("INCREASES").
- **A negation is never lost by joining words** ("notable" and "not able").

`PYTHONPATH=tests uv run python tests/narration_errors.py` measures how often the check is wrong, on what Whisper wrote for 481 real lines (`tests/data/narration_transcripts.json`), and `tests/test_narration_errors.py` holds those numbers in place. It accepts none of the scripts with a changed negation, number or opposite word, and 3 of 14,657 with any one word changed. Of 200 correct lines that the rules weren't written for, it rejects 3 at the first try, mostly words that run together ("Bees see" heard as "BC").

**After a failed check,** the line is tried again, up to `NARRATE_RETRIES` times (default 2). GPU voices get a new take. Kokoro says the same text the same way every time, so its speed changes instead: 3% faster, then 3% slower, also on the GPU worker. The key stays the same, which is safe because failed audio never reaches `voice/`.

### Checking the delivery

A line with the right words is also measured. Its level is taken every 10 ms relative to the line's own speech, because engines differ in loudness by up to 10 dB, and more than 40 dB below speech is silence. The limits lie outside everything measured on 281 lines with Kokoro, F5 and Chatterbox voices, apart from one Chatterbox line that stops at full volume:

| Check | Warns when | Measured in normal lines |
|---|---|---|
| pause inside a sentence | over 1.2 s | up to 1.10 s |
| pause after `.` `?` `!` `:` `;` `…` | over 2.5 s | up to 2.00 s |
| pace, from 8 words | under 1.2 or over 5.5 words per second | 1.32 to 5.02 |
| sound after the last word | over 0.45 s, or 1.5 s when that word has a digit | up to 0.39 s, or 0.53 s |
| last word cut off | the last 10 ms are above -20 dB | up to -26 dB |

- **The word before a pause** is the last one that ends before the silence does. Whisper gives a full stop its own time, often well into the pause, so comparing with the start of the silence picks the wrong word.
- **Pace** counts at most 1.2 s of each silence, so a long pause isn't reported twice.
- **Numbers** get a looser limit at the end, because Whisper ends them early.
- **What it misses:** a last word that is said twice (Whisper counts the repeat as part of the word), a cut in a word that had already faded, and most noise after a number.

A warning doesn't fail the line. GPU voices try new takes within the same retries, and the latest take with the right words is kept. The lines still warned about are listed at the end of the run.

### Loudness and word times

- **Levelling** brings each line to -16 LUFS with a true peak under -1.5 dBFS and keeps its length. A line is left alone only if it is within 1 LU of the target and its peak is under that ceiling, so running again doesn't process audio twice. It writes to a hidden file and then replaces the wav, so a stop can't leave half a file with a valid record.
- **Word times** come from Whisper's token times (`-dtw large.v3.turbo -nfa`), because its normal timestamps lag by about one word. A word starts where the one before it ends, and the first where the audio rises above -50 dBFS. Words that Whisper wrote differently get times spread over the gap by their length. Without Whisper, all times are estimated.
- **Each line is transcribed once.** `<key>.whisper.json` keeps Whisper's raw answer for trimming, checking and timing. Only a trimmed line is transcribed again. New audio must replace this file and delete `<key>.words.json`, or old word times stay.
- **One `whisper-cli` call takes the whole batch,** so the model loads once. It gets no `-of`: after an input that fails, whisper.cpp 1.9.6 would put the other transcripts under the wrong names. The progress bar reads the line `output_json: saving output to`, so if whisper.cpp changes that text, the bar only jumps to the end.

## File formats

### `voice/<key>.check.json`

```json
{"version": 2, "made_by": {"script": "9f2c…", "lock": "41ab…", "clip:s02": "77e0…", "text:s02": "c1d9…", "model": "5bb1f6ee…"}}
```

This record says that `<key>.wav` passed the check. A line without a valid record is never treated as finished: narration makes it again, and a final render stops and names it.

- **`version`** is `CHECK_VERSION` in `explainer/checks.py`. Raise it when what counts as a pass changes. Every line is then generated and checked again.
- **It is written where the line was checked.** The line's old record is deleted first, then the wav moves into `voice/`, and the new record moves last, so a stop in between leaves a line without a record. If a passed line has no record or another version, the GPU worker runs different code: nothing is saved, and the message asks for `explainer setup --gpu`.
- **It has no hash of the wav,** because levelling changes the wav after the check.

### What made a line

`made_by` holds one value for each thing that shapes the sound. They are hashes of contents, not dates, because processing can rewrite a clip that didn't change. Pinned models are recorded by revision, and Kokoro's packages by version.

| Engine | Recorded |
|---|---|
| Kokoro | the two model files, the engine script, and the versions of `kokoro-onnx` and `onnxruntime` |
| F5 | a trained voice's checkpoint and vocabulary, each reference clip and its text, the engine scripts, `gpu/uv.lock`, and the revisions of the vocoder and the base model (the base model only for an untrained voice) |
| Chatterbox | each reference clip and its text, the engine scripts, its own `uv.lock`, and the model's revision |

- **Compared once in each `explainer narrate`.** A line with any difference, or without `made_by`, is made again under the same key, and the run says why. Drafts and renders don't compare.
- **Whole files count,** so an unrelated edit to an engine script listed in `voice_kit/made_by.py`, or to a lock file in `gpu/`, also makes that engine's lines again. That is the safe side: no setting can be forgotten.
- **The GPU worker is asked what it uses** when the lines are made there: with a GPU voice, or with `--remote` or `EXPLAINER_REMOTE=yes`. If a clip, script, lock file or revision here differs from the worker's, the run stops and asks for `explainer setup --gpu`, because new audio would still use the old one. Checkpoints aren't compared that way, because only the worker's copy is used.
- **Before each try, the worker is asked again,** once it is the narration's turn. A setup or a new export may have changed the voice while it waited, and the new audio would be recorded as made by the old one. If anything differs from `made_by.json`, which was written before the wait, the run stops with exit code 75 from `compute.sh` and makes nothing.
- **Kokoro's lines count as the same wherever they were made,** because both computers use the same model files, script and packages. `uv.lock` and `gpu/uv.lock` must therefore have the same versions of `kokoro-onnx` and `onnxruntime`; a test checks it.
- **When the worker is off,** everything except the trained voice is compared with the files here. Lines that need no new audio are reused, with a message about what couldn't be checked. If one does need new audio, the run stops.
- **Large files** are hashed once and remembered in `voice_kit/generated/hashes.json`, until their size or date changes.
- **To add something that shapes the sound,** add it to `parts()` in `voice_kit/made_by.py` and its plain name to `NAMES` in `voice_kit/changed.py`. That engine's existing lines are then made again once.

### `delivery.json`

- **In a batch's folder:** `{key: [what was measured]}` for the lines with a delivery warning, and `{}` when there are none. If the file is missing, the GPU worker runs older code. Narration goes on and says so.
- **In `voice/`:** `{line: {key, take, engine, problems, shown}}`, the latest take of each such line that has the right words. A note goes away when its line gets new audio or leaves the video. `shown` is set when a run succeeds and lists the note, and the next `explainer narrate` with nothing new to make takes it as accepted. `explainer finish` never does.

### `pending.json`

```json
[{"key": "a8959681c310", "text": "But how does creature know…", "engine": "f5",
  "model": "ft3000", "ref": "s02+s05", "preset": "tuned"}]
```

| Optional field | Meaning |
|---|---|
| `line` | the written line, when names in it were respelled |
| `names` | each name in the line with its spoken form. It travels with the line because `pronunciations.json` on a GPU worker can be older |
| `seed` | default 42 |
| `clips` | the folder of the reference clips, default `clips` (F5 only) |

### `usage.json`

`{"seconds": {"<key>": 2.114}, "peak_gpu_mib": 2900}`, written by every engine beside the lines it made and read only when voices are compared. The seconds leave out loading the model. The memory is 0 for Kokoro, which runs on the CPU, and `null` on a GPU without CUDA.

### `voice_kit/clips/manifest.csv`

| Column | Meaning |
|---|---|
| `id` | `s05` is sentence 5 of session 01, and `f03` a free-talk clip; later sessions add their number, `02_s05` |
| `session` | the session's folder |
| `status` | `OK` (scripted) and `FREE` (free talk) passed the check, and only these are trained on. `CHECK` failed it, and `MISSING` wasn't found. `TONE` is used only once the tone check is enforced |
| `score` | how close the chosen take is to its sentence. It picks the take and doesn't decide the status |
| `takes`, `duration` | takes found, and the clip's seconds |
| `tone`, `tone_db` | the [tone check](#recording) |
| `file`, `text`, `heard` | the clip in `clips/`, the text used for training and references, and what Whisper heard |

### Audio

Recordings, cleaned recordings and clips are mono, 48 kHz, 24-bit WAV. Narration is mono, 24 kHz, and has to be 16-bit, because its length is read with Python's `wave` module. All lines of one script must share a sample rate, so a script has one voice.

## Drafts and final results

- **Only checked audio gets into a result.** Remotion videos and voice-overs build their track again from `script.md` before a render, so nothing that a draft estimated can get in. Manim runs with `EXPLAINER_FINAL_RENDER=1`: at the first line without checked audio it skips the drawing, then lists all such lines and fails.
- **A draft of a Remotion video** uses the audio of one voice: the saved publish voice, otherwise the one already in `public/`, otherwise the default or publish voice that has audio for more lines. A draft therefore never replaces the publish voice with the default one.
- **A draft of some lines** still runs a Manim scene from the start, without drawing, so a range near the end is slower. It has no sound and doesn't write `timeline.json` or `chapters.json`. A range past the end fails only when the scene has run, because the number of lines isn't known before.
- **Every render uses a new folder,** `.work/<n>/rendered-…/`. The mp4 must exist, have content, and have the right size and frame rate. The files then move to `output/`, or to the folder in it that already has the video, the main one last. A failed render therefore leaves an earlier result as it was.
- **Where a result goes** is decided before the work starts, so that a name that isn't clear stops it early, and again when the files are saved, because the video can be moved during a long render.
- **Deleting `.work/<n>/`** is the last step. It needs a plain name, no link in the path, and this render's result in `output/` with the size it had before it moved. Otherwise the files stay, and the message says why.
- **Several videos in `explainer finish`:** a failure doesn't stop the others, but Ctrl+C stops them all.
- **`finish.log`** also gets what other programs print, so standard error is replaced by a pipe during the run. It is closed before the folder is deleted, because Windows can't delete an open file.

### Chapters, transcript and subtitles

They are written before the working files are deleted, and if that fails, the render fails. Manim's times come from its own clock, which also places the audio. A remote render brings them back from the run that drew the video. A run at another frame rate can give other times, because waits are rounded down to whole frames.

Titles are read when the video is finished, so renaming a chapter needs no new narration. If the lines changed since the narration, the subtitles keep what is spoken, and chapters are placed by the lines that still match.

### The player

`explainer play` is a small server on top of Python's `http.server`, and one page without any library.

- **Byte ranges:** `http.server` ignores them, and without them Chrome can't seek and Safari doesn't play. `play.py` answers one range with `206`, and a range outside the file with `416`. Anything else, such as several ranges, gets the whole file, which HTTP allows.
- **Only listed files are served.** Each request reads `output/` again and looks its address up in that list, so an address is never used as a path. A link that leads out of `output/` isn't listed. Playlists and their parts are found by the same code as for `explainer move`, `playlists()` and `parts()` in `results.py`.
- **Only this computer:** it listens on `127.0.0.1`, on a free port. A request with another `Host` is refused, because a website can point its own name at `127.0.0.1` to read what is there.
- **An address holds the time the file was changed,** so a video that is rendered again while someone watches gives an error that asks to reload, not a mix of both files.
- **Pictures** are made by ffmpeg when the page asks for them: three moments of the video, of which the largest file is used, because a nearly empty frame gives a small one. Pictures and lengths are kept in memory until the video changes, and never written to `output/`.
- **Subtitles** are converted from `.srt` to WebVTT for each request, with `&`, `<` and `>` escaped, because WebVTT would read them as markup.

## Rendering

### Manim

- `NarratedScene` sets the frame from the pixel size before the camera exists: the short side is always 8 units. With `-r` alone, Manim keeps the landscape frame and stretches a vertical picture. A frame size set elsewhere, such as in a `manim.cfg`, is overridden.
- Manim names its media folders after the pixel height, so a vertical render lands in `1920p30/`.
- Drafts use `--disable_caching`, so they can't reuse an old partial movie. It costs no time.
- If the animations of a line run longer than its audio, the next line starts later. Nothing is cut.

### Remotion

- **One npm workspace:** the root `package.json` covers `.work/*`, so all videos share one `node_modules/`. Remotion is run from the root for the same reason: from `.work/<n>/`, each video would get its own headless browser and bundler cache. Remotion compiles the config file with the `tsconfig.json` in the root, which is why there is one.
- `package-lock.json` lists the local videos, so git ignores it. After a cleanup, `node_modules/<n>` is a dead link until the next `npm install`. Nothing reads it.
- It is started with `node`, not `npx`, which would offer to download missing packages.
- 4K uses `--scale=2` instead of a larger composition, so fonts and margins written in pixels keep their proportions.

### Fonts

Videos use only the fonts in `explainer/fonts/`. A font that is missing on the machine that renders is replaced without an error, so system fonts made remote renders look different.

Manim matches glyphs to characters one to one, and can switch off `liga` but not `calt`. Fonts that draw `->` or `<=` as one glyph, such as Inter and the normal JetBrains Mono, therefore fail in it. TeX Gyre Heros and JetBrains Mono NL work. Remotion loads its fonts from `public/fonts/` before the first frame.

### Remote rendering

`explainer render <n> --remote` renders on the SSH host of the voices. Rendering uses the CPU, not the GPU.

- **Each render gets a new folder** on the host, `<n>-<timestamp>-<pid>` in `RENDER_DIR` (default `~/explainer-render`), so nothing left by an earlier one can affect it. Only the download caches of uv and npm stay. The folder is deleted afterwards, also after a failure or Ctrl+C, once what still runs in it has been stopped.
- **Renders [wait their turn](#jobs-wait-their-turn)** in the `cpu` lane, so up to three run at once, next to a narration with a GPU voice. The worker needs Python 3 for that, but not `explainer setup --gpu`.
- **`package-lock.json` isn't copied.** One written on macOS lists only the macOS builds of some packages (npm/cli#4828), so a Linux install from it fails. The versions in `package.json` are exact instead.
- **`npm install` first prefers its cache** and tries online when that fails, because npm's cached list of versions can be too old.
- **Nothing is narrated there.** The voice settings are passed on so that a scene finds the same audio.
- **Lines without audio** are found here before anything is copied: from `script.md`, or for Manim from `lines.json` if it is newer than the scene and the chosen voices are still the same. Otherwise the scene finds them on the worker, possibly after drawing the lines before the first one, with the same message.
- **A Manim scene runs only there,** once, with `EXPLAINER_FINAL_RENDER=1`, by the same step as a remote draft.

`explainer draft <n> --remote` uses the same kind of folder, the same tool checks and the same lane, with the sizes of a local draft. A Remotion track is still assembled here.

How a Manim scene runs there, for a draft, a render, or the dry run that collects the lines for `narrate`, `redo` or `finish`:

- **`run_scene()` in `video.py` runs a Manim scene there** when it gets an `OnWorker`, which holds the name of the job, the command that does the same here, and the stopwatch. It returns the exit code, the scene's name and its lines, as it does without one. `timeline.json`, `chapters.json` and the mp4 end up where Manim would have put them here.
- **Files are copied back after a failure too,** and only then does `compute.sh` fail with the scene's exit code, so a range past the end gives the same message as here.
- **The scene's exit code also comes back as a file.** If it is missing or differs from the one of `compute.sh`, the worker failed and not the scene, and nothing here is replaced.
- **`timeline.json` and `chapters.json` aren't sent,** so what comes back was written by that run. A draft of some lines writes neither.
- **Files that come back get this computer's time,** because `sheet` picks the newest video.

### Stage timings

Every narration, render and remote draft ends with a line of timings and adds one JSON object to `.work/<n>/timings.jsonl`:

| Field | Meaning |
|---|---|
| `at`, `video`, `kind`, `status` | when, which video, `narrate`, `render`, `draft` or `names` (`--names-only` with a Manim scene on the worker), and the exit code |
| `engine`, `compute` | the voice engine, and where the GPU work ran; null when not used |
| `attempts`, `total` | tries, and seconds in total |
| `stages` | each with `stage`, `seconds`, `attempt`, and `lines` for a stage that works line by line |

Kokoro on this computer reports `generate`, `transcribe`, `trim` and `verify`. A GPU worker reports `generate` and `check`, which covers the last three and the word times, and over SSH also `transfer`. A remote render of a Remotion video reports `upload`, `render` (with installing packages) and `download`. A remote draft and a remote Manim render report `upload`, `prepare` (installing packages), `draw` and `download`, and so does a Manim dry run there, instead of `collect`. All report `wait` when another job on the worker was before them. Shell scripts add their stages to the file named in `EXPLAINER_TIMINGS`.

## Your own voice

`explainer/voice_model.py` runs the steps of `explainer voice`. The files below are in `voice_kit/`; training and scoring go through `scripts/compute.sh` to the GPU worker.

| Command | Files |
|---|---|
| `explainer voice new` | `new_session.py`, with the packs in `scripts/` |
| `explainer voice record` | `record.py`, `take_check.py` |
| `explainer voice process` | `process.py`, with `denoiser.py`, `cut_clips.py` (cuts and checks), `script_text.py`, `take_check.py` and `clip_store.py` (manifest and saved results), and the [word check](#checking-the-words) in `explainer/` |
| `explainer voice train` | `train.sh`, `training.py`, `heldout.py`; `kaggle_job.py` for Kaggle |
| `explainer voice eval` | `export_trained.py`, `eval_ckpts.py`; with `--voices`, `explainer/voice_comparison.py`, `compare_voices.py` and `voice_scale.py` |

Shared: `downloads.py` (pinned models), `refs.py` (joins reference clips), `f5_model.py`, `device.py`, `usage.py`. `score_dir.py` scores any folder of audio by hand.

### Recording

The recorder writes the raw sound to disk while you speak, so a crash still leaves a valid file. Cleaning happens once, during processing. [`voice_kit/README.md`](../voice_kit/README.md#1-record-a-new-session) lists the results of the check. The reasons behind its limits, which are at the top of `voice_kit/take_check.py`:

- **Background** is the median level between 0.3 and 1.8 s, and ends earlier if speech does start. Without clear silence there, it is the quietest 5% of the take.
- **15 dB above the background** is the least, because DeepFilterNet cleans steady noise well at around 20 dB.
- **Noise that wanders** by more than 6 dB in the opening silence blocks a take, because a denoiser removes only steady noise.
- **A peak under -60 dB** means that macOS refused the microphone, because it then sends silence.
- **Tone** compares 200–500 Hz with 2–8 kHz while you speak. It warns above 14.5 dB and calls a clip boomy above 18 dB, both for a voice at 150 Hz. The limits rise by 3.5 dB per octave, because a higher voice has its own first harmonics in the lower range. They come from Kokoro's and synthetic voices, so the check only reports (`TONE_ENFORCED`) until it is checked on real recordings.

### Processing

- **Denoising is at full strength.** A gentler setting leaves background noise that the clone copies. `-D` removes the filter's delay of 30 ms, and `deep-filter` can't read 24-bit files, so they are converted to 32-bit float first.
- **Finding a sentence:** windows from 4 words shorter to 5 words longer than the sentence, with a similarity of at least 0.6, so that small slips are tolerated. The best score wins, and a tie goes to the later take, because a retake is usually the good one.
- **Cutting:** in the middle of the longest quiet stretch near the word boundary. Fixed padding would catch the next sentence after a short pause, and F5 learns such leaked words.
- **Checking:** each clip is transcribed again and must match its sentence by the [same rules as narration](#checking-the-words). If it doesn't, the next take is tried.

**When clips are made again.** `cleaned/<session>/rows.json` holds a session's results with a key: its script, the names in it with their spoken forms, its recordings, the Whisper model, and a hash of the code that finds, cuts and checks clips. Any difference makes the clips of the session again, so a change to that code does it for every session. `SOURCES` in `process.py` lists its files, and `tests/test_clip_sources.py` fails when one is missing. The versions of `whisper-cli`, `ffmpeg` and `deep-filter` aren't in the key.

- **A cleaned recording** is used again only while `<stem>.source.json` beside it matches the size and time of both files. If the recording changes while it is being denoised, it is denoised again, up to three times. To denoise an unchanged recording again, delete its file from `cleaned/<session>/`.
- **Clips that a session no longer makes** move to `cleaned/<session>/retired/`, but only if they are still the files that this session wrote.
- **`manifest.csv`** is also written when a run stops partway, with the new rows of finished sessions and the earlier rows of the rest. Training reads only this file, so a stopped run must not hide finished clips. Rows leave it before their clips are replaced.

### Voice engines

- **Kokoro** runs on this computer, or on the GPU worker's CPU with `--remote` or `EXPLAINER_REMOTE=yes`. Each process uses exactly 2 threads, because its output depends on the number of threads; only the number of processes adapts to the computer, so that speed changes and sound doesn't. `KOKORO_JOBS` sets that number on this computer; the worker chooses its own. Different processors can still give slightly different audio.
- **F5** often starts a line with the end of its reference. The first three words of the line are looked for among the first 12 heard words, and if they start later with a similarity of at least 0.8, everything before them is cut. Silence added to a reference doesn't help, because F5 strips it.
- **Chatterbox** prepares a reference once and keeps it until a line needs another. Its inaudible watermark needs `pkg_resources`, hence `setuptools<81`.

### Training

- **F5 looks for `data` and `ckpts` beside its own package,** so setup links both to `train_data/` and `ckpts/`.
- **Held-out clips are chosen by sentence,** without case and punctuation, not by clip id, because ids change when a session is renamed. A held-out sentence is therefore left out in every session.
- **The seed is fixed,** but some GPU operations aren't deterministic. The same run record gives a very similar model, not an identical one.
- **Training stops if F5 skipped a clip** while preparing the data, so a run record never lists audio that wasn't used.
- **Checkpoints have to be exported.** F5 loads the averaged weights of a checkpoint, and that average hardly moves in a short fine-tune, so a raw checkpoint sounds like the original model. The export writes the trained weights in their place. It must leave out the keys `initted` and `step`, which F5's loader only filters out without a prefix.
- **On Kaggle,** the kernel carries the files it needs inside its own script, so it picks clips, pins models and writes records like the GPU worker does. A run that continues another names the earlier kernel as its source, never itself. This hasn't been tested against a real session limit.

### Scoring

- **Similarity** is the cosine similarity of Resemblyzer's speaker embeddings, against the average of your verified scripted clips without the held-out ones.
- **Pitch spread** is the standard deviation of the pitch (60–400 Hz) in semitones around its median.
- **A checkpoint's gain** over the original model is the average difference over the same sentences and seeds. A warning says when a checkpoint was trained on a test line, or when there is no record to tell.

`explainer voice eval --voices` puts voices of every engine through the same generation, trimming and check as narration. It refuses a reference that is held out or not verified.

- **The scale** goes from 0, the average of eight Kokoro voices, to 100, your held-out clips. Scores can lie outside it. If your clips don't score higher than the others, the comparison stops.
- **Mel match** compares 80 mel bands (50–8000 Hz) with your recording of the same words, aligned in time, relative to the level of the speech, and with a floor of -50 dB. Its 100 is the recording itself, which even a second reading of yours wouldn't reach. So don't compare its points with similarity points.
- **Ties:** two voices tie when their averages differ by no more than the larger of their two spreads between takes. With three takes that is close to a 95% interval. It covers differences between takes, not between sentences.

## The GPU worker

- **`Options` in `render.py` keeps what was typed apart from where the work runs.** `remote` is a typed `--remote`, `setting` is `EXPLAINER_REMOTE=yes`, and `there` is either. Only `remote` can cause a refusal or appear in a suggested command. Text that says how to work here instead comes from `here()`, because leaving out `--remote` doesn't help while the setting is on. `video_commands.py` reads the setting, so a function called from Python uses the worker only when it is told to.
- **`scripts/compute.sh` prints text for people.** `explainer` copies it to standard error, and its last line becomes the `problem` of a failure.
- **Names of voices and versions are checked before they reach the worker,** because they end up in a remote command without quotes.
- **The newest version** of a voice is the one trained last, not the one with the highest number.
- **Python scripts for the worker must be copied there.** `setup` over SSH has a fixed list of files, so a new script in `voice_kit/` has to be added to it.
- **Whisper is built on the worker** from the pinned source, with CUDA when `nvcc` is found. Another `whisper-cli` on its `PATH` isn't used.
- **With Docker,** the image holds the environments and Whisper, and `voice_kit/` is mounted into it. Containers run as the calling user, so files in it don't belong to root. The Hugging Face cache is a volume that stays.
- **The image's Whisper is built for the GPUs of its worker.** A build can't see them, so setup reads their types with `nvidia-smi` and passes them as `CUDA_ARCHITECTURES`. After a change of card, run `explainer setup --gpu` again.
- **A worker over SSH without a GPU works with Docker too,** slowly. Containers get `--gpus all` only if `nvidia-smi -L` works there, because Docker refuses it otherwise, and setup builds Whisper without CUDA, whose driver library is missing there. Training always asks for the GPU, unless `VK_DEVICE=cpu`, so Docker refuses to start it there: its container runs in the background, where nobody would see it stop.
- **Whisper starts about 4 seconds slower in a new container,** once per job, because the driver's compute cache is deleted with it.
- **`check_pending.sh` uses the image's Whisper in a container.** One that was built on the worker itself is visible there in `voice_kit/`, but its libraries aren't.
- **Ctrl+C while recording** belongs to the recorder, which stops a take with it, so `explainer` ignores it until the recorder ends.

### Jobs wait their turn

`scripts/worker_queue.py` runs each render, draft, narration, training, scoring, comparison and setup on the worker, also on a local one. `compute.sh` sends it along with every job, so it uses only Python's standard library and works on a worker that was never set up.

- **Two lanes:** `cpu` for renders, drafts and narrations with Kokoro, `gpu` for narrations with a GPU voice, training, scoring and comparing. `info`, `made-by`, `status`, `versions` and copying results back never wait.
- **Up to three jobs of the `cpu` lane run at once,** one for every four processor cores and 10 GB of memory, because a Manim scene keeps fewer than two cores busy, but a Remotion render in 4K uses over 7 GB. They still start in order. The `gpu` lane has one place. `CPU_JOBS` in `worker_queue.py` is the limit. A job of an older version doesn't say whether it is a setup, so nothing starts next to it.
- **Setup takes both lanes, alone,** because it replaces files that any job may be using. It waits for `cpu` first and keeps it while it waits for `gpu`. Nothing else takes two lanes, so jobs can't wait for each other in a circle. Behind a long training, the jobs of the `cpu` lane therefore wait for the setup too. This computer copies the files once the job has started on the worker, which waits for them and then installs.
- **`explainer voice train` queues twice,** once for setup and once for training. Setup has given up its lanes by then, so the two can't block each other.
- **Training outlives its runner** (`--background`). Once it has started, the runner leaves its processes and its ticket alone. Without Docker, the training inherits the lock; with Docker, a `docker wait` that goes on in the background holds it. The ticket ends with the last process that holds it, or with the container, and the next job removes the file. A client that is lost during the preparation still stops everything.
- **Whisper checks Kokoro's lines on the GPU if 3 GB of its memory is free,** measured with `nvidia-smi` when the check starts, and on the CPU otherwise. The job stays in the `cpu` lane, so it never waits for training. On the CPU a line takes about 13 seconds instead of half a second.
- **The queue is in `~/.cache/explainer-queue/`** on the worker. Its place can't be set, because computers with different settings share it. Older versions of this project don't know it, and run at once.
- **A ticket is a numbered file that its job keeps locked,** so the ticket of a job that died is recognised and removed. Numbers come from a counter. Taking a number, locking the ticket and looking at the others happen under one mutex; otherwise a ticket could be seen before it is locked, removed as dead, and two jobs would run at once.
- **The job inherits the lock, never the mutex.** If only the runner held it, a killed runner would free the lane while its job still runs. The ticket is deleted at the end, so a process that outlives its job can't hold the lane, except for training.
- **The runner is two processes that watch each other.** One listens to the computer that sent the job, the other waits and runs it. If either is killed, the other stops the job.
- **A lost client ends its job.** `compute.sh` sends an empty line every 15 seconds, for as long as it and the program that started it live. When its input closes, or stays silent for 2 minutes, a waiting job leaves the queue and a running one is stopped. A computer that sleeps longer than that loses its job.
- **A job is stopped with SIGTERM first,** and with SIGKILL after 5 seconds. Remotion's browser is in a process group of its own, and only Remotion's own handling of SIGTERM closes it.
- **A container has a name and is stopped with `docker kill`,** because stopping `docker run` leaves it running. A ticket also counts as live while its container runs. A job that is still waiting never stops a container, because a second training of the same version has the same container name.

A job with nothing ahead of it in its lane also waits while the worker is busy, and says what is missing: `waiting on the worker: busy with other programs (not enough free GPU memory)`. It keeps its place meanwhile.

| Lane | Starts when | Otherwise |
|---|---|---|
| `gpu` | a card has enough free memory, from `nvidia-smi` | stops after 30 minutes, because it would probably run out of memory |
| `cpu` | the 1-minute load is below the number of processor cores, and 8 GB of memory is available | starts anyway after 10 minutes, so that a machine that is always busy still works |

- **What a job needs of the GPU** is in `GPU_GB` in `worker_queue.py`, and `compute.sh` names the entry with `--uses`: 3 GB for the Whisper check alone (also a narration with `VK_DEVICE=cpu`), 6 GB for Chatterbox, 4 GB for F5-TTS, 13 GB for training. All of them were measured, and used up to 2.4, 4.5, 1.7 and 11.9 GB. F5-TTS gets more room, because its check needs 2.4 GB and long lines may need more than the short ones measured.
- **The 8 GB of memory are measured:** a Remotion render in 4K used 7.3 GB, one with Manim 1.7 GB.
- **Setup starts on a busy worker too** (`--uses nothing`). It needs no GPU memory and little of the rest, and while it waited, both lanes would stand still. Training and scoring with `VK_DEVICE=cpu` don't wait for GPU memory either.
- **Small machines:** a job never waits for more than 80% of a card's memory, or half of the computer's. Otherwise it could wait for something that never comes.
- **Several cards:** one with enough memory is enough, although the job may use another one.
- **A value that can't be read never holds a job back:** no `nvidia-smi`, no card, no `/proc`, or no answer within 10 seconds.
- **The check can't tell whose work it sees.** Jobs of the other lane count too, and the load stays high for a minute or so after a job ends. The time limits keep that from lasting.
- **Jobs run with `nice`,** and containers in the `cpu` lane (Kokoro) with fewer `--cpu-shares`. Both only help other programs to get processor time. They have no effect on the GPU, and `nice` has none between containers, so other programs can still be slowed down.

## Pinned downloads

- **Models** are pinned in `voice_kit/downloads.py` by revision or release, with the SHA-256 of every file. A file that doesn't match stops the run and is never replaced.
- **whisper.cpp** is pinned by tag and commit in `scripts/compute.sh` and `gpu/Dockerfile`, and by tag in the install steps of `explainer/setup.py`. Tests keep them equal.
- **Not pinned:** Homebrew's `whisper-cli` on a Mac, and the rest of Kaggle's Python packages, which the run record lists.
- **GitHub Actions** are pinned to full commits, because a tag can be moved to different code. To update one, read its release notes, get the commit with `gh api repos/<owner>/<repo>/commits/<tag> --jq .sha`, and change the commit and the version beside it everywhere the action is used.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `nvidia-smi`: "Driver/library version mismatch" | the NVIDIA driver was updated only in part | finish the update so that the libraries and the kernel module have the same version, then reboot if the old module is still loaded |
| A trained checkpoint sounds like the original model | it wasn't exported | score it with `explainer voice eval <version> --checkpoints <N>`, which exports it |
| Generated speech has a background hum | a noisy reference or noisy training audio | use clips from `clips/`, which are cleaned |
| Stray words in the narration | the reference clip repeats a word | use another reference clip |
| `ModuleNotFoundError: pkg_resources`, or Chatterbox fails to load with `'NoneType' object is not callable` | setuptools 81 or later removed `pkg_resources`, which the watermark needs | keep `setuptools<81` in that environment |
| `uv add chatterbox-tts` fails on `torch==2.6.0` | Chatterbox pins an old PyTorch, which can't run on RTX 50-series cards | keep the `override-dependencies` in `gpu/engines/chatterbox/pyproject.toml` |
| `deep-filter` stops with "TooWide" | it can't read 24-bit WAV | convert to `pcm_f32le` first, as processing does |
| `explainer voice process`: "couldn't download …/deep-filter-…" | the denoiser is downloaded when a recording first needs it | check the internet connection, then run it again |
| Words in a Manim `Text` split in the wrong place | ligatures ("fl", "ff") change the number of glyphs | `Text(..., disable_ligatures=True)`; spaces then count as submobjects |
| A `Text` glyph shows as a box | the font doesn't have it (`ₖ`) | use `MathTex` |
| A remote job always looks like it's still running | `pgrep -f name` inside `ssh '...'` matches its own command line | wait on a command that ends with the job, or check `nvidia-smi` |
| WSL2: `set: pipefail\r: invalid option name`, or slow builds | Windows line endings, or a repo under `/mnt/c` | keep the rules in `.gitattributes`, and clone inside the WSL file system (`~/...`) |
| WSL2: `nvidia-smi` works but CUDA fails | an NVIDIA driver was installed inside WSL, or PyTorch is too old for the card | install the driver on Windows only, and use the versions that `gpu/` pins |
