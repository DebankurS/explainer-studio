# voice_kit

Your voice, as a model you can keep improving. You record sessions on the local machine (the recorder runs on macOS, Linux and Windows; processing needs macOS or Linux), turn them into clean clips, fine-tune a TTS model on the GPU host, and narrate videos with the result.

The steps, in order:

```bash
explainer voice new 02_general
explainer voice record 02_general
explainer voice process
explainer voice train v2
explainer voice status v2
explainer voice eval v2
```

Each command ends by naming the next step, and explains itself with `--help`. [Improving your voice model](#improving-your-voice-model) goes through them one by one.

```
voice record ──► sessions/NN_name/ ──voice process──► clips/ + manifest.csv ──voice train──► GPU host: train.sh ─► ckpts/mine_vK/
live meter       script.md                            denoised,                              export_trained.py → trained_N.pt
quality check    part*.wav, freetalk_*.wav            one per sentence                       eval_ckpts.py → choose checkpoint
                 <take>.qc.json reports               (voice train syncs them)               EXPLAINER_VOICE = "mine:ftvK-N:..."
```

## Current voice (reference setup)

| | |
|---|---|
| **Model** | F5-TTS v1 Base fine-tuned on session 01 (36 clips, 4.6 min), checkpoint 3000 → `ft3000` |
| **Reference** | `s02+s05` (two clips joined), fully denoised |
| **Sampling** | `tuned`: 64 steps, cfg 1.5 |
| **Publishing alternative** | Chatterbox with the same reference (`chatterbox:s02+s05`) |

## Layout

```
voice_kit/
  scripts/            reusable script packs: core, conversational, emphasis, numbers, freetalk prompts
  new_session.py      assembles a session script from packs (`explainer voice new`)
  record.py           records a take with a live meter (`explainer voice record`)
  take_check.py       per-take quality check (OK / will be cleaned / blocked)
  sessions/
    02_general/       script.md, ready to record (mostly free talk)   ← next session
  clips/              processed clips from all sessions + manifest.csv   (generated, git-ignored)
  cleaned/            denoised session audio                             (generated, git-ignored)
  generated/          narration batches and evaluation output            (generated, git-ignored)
  models/             ggml-large-v3-turbo.bin (Whisper)                  (download, git-ignored)
  tools/deep-filter   DeepFilterNet3 binary                              (download, git-ignored)
  process.py          sessions → clips (local machine)
  verify.py           checks generated narration against its text with Whisper and records the lines that pass; also warns about long pauses, odd pace and bad endings (where it was generated)
  made_by.py          lists what a voice is made of: model, reference clips, scripts, packages (where it was generated)
  changed.py          finds the finished lines whose voice changed since (local machine)
  accept.py           moves the lines that passed into the video's voice/ folder (local machine)
  transcribe.py       transcribes a narration batch once, caching <key>.whisper.json beside each wav (where it was generated)
  trim_leak.py        cuts the reference leak from the start of F5 output (where it was generated)
  check_pending.sh    transcription, trim, word timings and verification for a batch (GPU host)
  train.sh            builds a dataset and starts fine-tuning version vK (GPU host)
  training.py         picks the training clips, writes the run record, starts F5 with a fixed seed (GPU host)
  heldout.txt         sentences never trained on; heldout.py splits the clips by them
  downloads.py        every model download, with its pinned version and checksum
  f5_model.py         loads F5 with the pinned base model and vocoder (GPU host)
  export_trained.py   makes an F5 checkpoint usable for inference (GPU host)
  eval_ckpts.py       compares checkpoints with zero-shot F5; score_dir.py scores any folder (GPU host)
  compare_voices.py   compares voices of any engine on one scale; voice_scale.py holds the maths (GPU host)
  usage.py            records how long an engine took and its peak GPU memory (GPU host)
  narrate.py          F5-TTS batch narration (GPU host)
  refs.py             builds reference audio from clip ids (GPU host)
  device.py           picks cuda, mps or cpu (GPU host)
  run_pending.sh      dispatches a narration batch to the right engine (GPU host)
  engines/            per-engine generation scripts (GPU host)
```

`scripts/compute.sh` runs GPU jobs on the backend set by `COMPUTE` in `config.env` (`ssh`, `local` or `kaggle`; it defaults to `ssh` when `GPU_HOST` is set). Its verbs are `setup`, `run-pending`, `train`, `status`, `versions` (trained versions, the newest first), `eval`, `fetch`, `compare` (score voices on one scale), `made-by` (what the voices of a batch are made of there), `check` (transcribe, trim, time and verify a generated batch on the host) and `render` (`explainer render <name> --remote`; see `docs/TECH_NOTES.md`). With `COMPUTE=ssh`, `setup` copies the GPU-host files and `clips/` to `$GPU_HOST:$GPU_DIR`; with `COMPUTE=local`, jobs run directly in `voice_kit/` on a Linux machine with an NVIDIA GPU without SSH; with `COMPUTE=kaggle`, `setup` uploads `clips/` as a private Kaggle dataset, for **training only** (narration stays local or on `ssh`). Set `GPU_RUNTIME=docker` in `config.env` to run those GPU worker jobs (narration engines, F5 training, and evaluation; not Manim, Remotion, or recording) inside the `gpu/Dockerfile` container via `docker run --gpus all`—supported on Linux (NVIDIA Container Toolkit) and Windows (Docker Desktop's WSL2 backend; free for personal use, education, and small businesses, paid for larger companies). Docker on macOS cannot reach Metal, so Macs keep running natively. The containers run as your user, so everything they write to `voice_kit/` (`generated/`, `ckpts/`, `train_data/`, logs) stays yours, and the Hugging Face cache lives in the `explainer-hf-cache` volume. Training runs detached in a container named `explainer_train_mine_<version>`: follow it with `docker logs -f explainer_train_mine_<version>` (or `explainer voice status`), and stop it with `docker stop`. `GPU_RUNTIME=native` (the default) uses uv environments on the host instead. Engines pick their device with `device.py`: CUDA, then MPS, then CPU, and `setup` prints the one it found. A CPU fallback prints a warning; training refuses to run on the CPU. Set `VK_DEVICE` (`cuda`, `mps` or `cpu`) in `config.env` to override; `compute.sh` passes it to the worker.

---

## Improving your voice model

This section stays open. Each new session adds more of your voice, and retraining folds everything recorded so far into a new model version.

### 1. Record a new session

**Free talk is the main ingredient.** Unscripted speech teaches the model your natural rhythm, phrasing, and emphasis, and it works for any topic. Short scripted packs fill in sounds, numbers, and formats you might not hit by chance. Aim for at least two-thirds free talk.

**Create the session:**

```bash
explainer voice new 03_weekend
explainer voice new 03_weekend --packs core conversational --talk 6
explainer voice new 03_weekend --prompts explain story compare
```

The default is the `core` and `numbers` packs (about 3 minutes of reading) plus 5 random free-talk prompts (about 8 minutes). The other forms choose the packs, the number of prompts, or the exact prompts.

This writes `sessions/03_weekend/script.md`, with the sentences to read and the free-talk prompts, each with its take id.

| Packs (`voice_kit/scripts/`) | Content |
|---|---|
| `core` | 25 everyday sentences covering the sounds of English |
| `conversational` | transitions, asides, and questions ("Okay, so here's where it gets interesting.") |
| `emphasis` | contrast and stress ("This step is cheap. That one is expensive.") |
| `numbers` | numbers, dates, units, acronyms, names |
| `freetalk.md` | 15 open prompts: explain, story, process, opinion, describe, compare, teach, problem, excited, calm, questions, numbers, summary, advice, reflect |

Add your own pack by dropping a Markdown file with numbered sentences into `voice_kit/scripts/`. Domain packs (your field's vocabulary) are a good idea once you know what your videos will cover.

**Record each take** with the built-in recorder (no extra app needed; macOS, Linux and Windows):

```bash
explainer voice record 03_weekend
explainer voice record 03_weekend freetalk_story
```

The first records the next take that isn't recorded yet. The second records the take you name, also again.

- **Choosing the mic:** the first time, it offers your system's default microphone ("Record from 'Your Mic'? [Y/n]"). Press Enter to accept, or `n` to pick another from a list. The choice is saved as `REC_DEVICE` in `config.env`, so later takes just start. Switch any time with `explainer voice record <session> --choose-mic`.
- It shows the sentences (or the free-talk prompt) for the take. Press Enter, stay silent for 2 seconds while the meter says "stay silent", speak, then press Enter to stop. The live meter marks the -12 dB peak target with `|`.
- It saves raw mono, 48 kHz, 24-bit WAV (no denoising or level changes), then **checks the take** and gives one of three results:

| Result | When | What happens |
|---|---|---|
| **OK** | voice 35 dB or more above the background | kept |
| **OK, will be cleaned** | voice 15–35 dB above a steady background | kept; `explainer voice process` removes the noise. Press `c` to hear a cleaned preview. |
| **BLOCKED** | clipping, audio dropouts, the mic sending silence, a take under 5 s, background noise that wanders, voice less than 15 dB above the background, or a severely boomy tone | not kept as the take; record again |

- It also notes, without blocking: peaks far from -12 dB, a missing 2 s silence at the start, clicks, mains hum, DC offset, a slightly boomy tone (`tone: warn`), and a virtual, call-app or Bluetooth mic. Both a tone warning and block suggest moving back from the mic, angling it slightly off-axis, moving away from walls and corners, and using the mic's low-cut if it has one.
- After a take: `p` plays it, `c` plays a cleaned preview, `r` records again.
- Nothing is deleted. Earlier and blocked takes move to `sessions/<session>/prev/`, and each take gets a `<take>.qc.json` report.
- macOS asks for microphone permission for your terminal app the first time. If it was refused, the mic sends pure silence and the take is blocked; allow it under System Settings > Privacy & Security > Microphone.
- Linux needs PortAudio: `sudo apt install libportaudio2`.
- On Windows with WSL2, either record natively on Windows from a second clone on a Windows drive with its own uv (see the WSL2 notes in the main README), copy the session folder into the WSL clone, and check it with `explainer voice record <session> <take> --check` inside WSL2; or install `libportaudio2` and `pulseaudio-utils` in WSL2 to record through WSLg.

Another app works too: save mono, 48 kHz, 24-bit WAV as `sessions/<session>/<take>.wav`, then run the same checks with `explainer voice record <session> <take> --check`.

Recording tips:
- Same mic, same distance (a hand-span or more away, about 15–20 cm), same input level across all sessions, so the model learns one consistent voice.
- Angle the mic slightly off-axis, record away from walls and corners, and enable the mic's low-cut filter if it has one to avoid low-mid boom.
- Turn off noise suppression and voice processing.
- Scripted parts: 2 s of silence first, about 1 s between sentences. Don't read the numbers. Repeat flubbed lines; the best take is kept automatically.
- About 15–20 minutes in total (across sessions) is a good target; 30 minutes or more should be a big step up.

### 2. Process (local machine)

```bash
explainer voice process
```

For every new or changed session, `process.py`:
1. Denoises the audio with DeepFilterNet at full strength (cached in `cleaned/`).
2. Transcribes it with word timestamps (Whisper with DTW timing, no temperature fallback, so reruns give the same result).
3. Finds every script sentence and keeps the best take of any repeat.
4. Cuts each clip in the longest silence near the word boundary, so a short pause between sentences doesn't leak the next sentence into the clip. Free talk is cut by sentence into 2–12 s clips.
5. **Verifies every clip:** transcribes the cut clip again and compares it with its sentence, then checks its spectral tone balance (200–500 Hz vs 2–8 kHz). Every word must match, by spelling or by sound, however numbers and symbols are written; only "the", "a", "an", "of" and "and" may be missing. Names may be spelt differently if they sound close. It is the same check as for narration. If the best take fails, the next take is tried.

A session is skipped, and its earlier results reused, while its script, recordings and clips are unchanged. Updating `process.py`, `take_check.py`, `explainer/words.py` or `explainer/line_match.py` rebuilds every session, and changing the pronunciation of a name rebuilds the sessions whose script contains it. After upgrading `whisper-cli`, run `explainer voice process --fresh` to rebuild them yourself (if you interrupt it, use `--fresh` again). Cleaned audio is still reused while its recording is unchanged; a replaced recording is always denoised again, even if the new file has an older date. To denoise an unchanged recording again, delete its cleaned file from `cleaned/<session>/`. Clips a session no longer produces (a sentence removed from its script, for example) move to `cleaned/<session>/retired/`.

If a run stops partway, `manifest.csv` keeps the sessions it finished, and the earlier rows of the ones it didn't reach. Fix the cause and run `explainer voice process` again to finish the rest.

Give each session its own number: two sessions with the same number write the same clip names. The later one wins, and the earlier one's manifest rows then point at the wrong audio, so don't train until you've renamed one and run `explainer voice process` again.

Clip ids:
- Session 01: `s01`…, `f02`…
- Later sessions are prefixed with their number: `02_s01`, `02_f03`.

Statuses: `OK` (scripted, verified) and `FREE` (free talk, verified) are used for training. `CHECK` means the clip didn't match: a misread word, a different number, or a cut that caught part of the next sentence; the `heard` column shows what the clip says. `CHECK` and `MISSING` clips are **not** trained on. If the clip is right and Whisper only misspelt a name, add the name to `explainer/pronunciations.json` and run `explainer voice process` again (with `--fresh` if the name is only in free talk). The `tone` column flags boomy clips (`block`), and the summary prints how many there are; they are still trained on until the tone check is calibrated on real recordings, so treat it as advice for the next session. To fix a `CHECK` clip, record it again.

### 3. Train a new version (GPU host or local Linux CUDA)

Run training on the same Linux machine with an NVIDIA GPU (`COMPUTE=local` in `config.env`), or on any SSH-reachable Linux machine with an NVIDIA GPU (`GPU_HOST` and `GPU_DIR` in `config.env`: your workstation, a Windows PC running Linux in WSL2, or a rented cloud GPU). Run `explainer setup --gpu` once, then:

```bash
explainer voice train v2
explainer voice status v2
```

- `explainer voice train` checks `manifest.csv` first (and notes how many clips sound boomy and from which sessions), syncs the clips and scripts, then starts fine-tuning in the background on the GPU host. Add `--epochs 400` to change the length.
- `explainer voice status` shows the epoch, the latest update, how busy the GPU is and the saved checkpoints.

Under the hood, `train.sh v2` builds `clips/metadata.csv` from the `OK` and `FREE` clips that aren't held out, prepares the dataset `mine_v2`, and runs F5-TTS fine-tuning: 300 epochs by default, learning rate 1e-5, a checkpoint every 300 updates. On a 16 GB RTX 50-series GPU, 4.6 minutes of data trains at about 2 updates per second, about 30 minutes for 3,000 updates. Training is finished when `explainer voice status` shows the GPU idle.

A new version never touches the old one: checkpoints go to `ckpts/mine_v2/` on the GPU host.

**Held-out sentences:** `heldout.txt` lists eight sentences from the `core` and `numbers` packs. Every clip that says one of them, in any session, stays out of training and out of the similarity reference, so `explainer voice eval` can judge the model on sentences it has never seen. Record at least one of those two packs. If you only use your own packs, add some of their sentences to the list before your first training run, then leave the list alone: changing it makes older versions incomparable.

**Run record:** every `explainer voice train` writes `ckpts/mine_v2/run-<time>.json` before F5 starts. It holds the code commit (ending in `-dirty` if you had uncommitted changes), the hash of `uv.lock`, the seed, the F5 settings, the base model's checksum, and each training clip's id, checksum and text with one hash for the whole dataset. `existing_checkpoints` lists what was already there, so any checkpoint not in it came from this run or a later one. The record contains what you said, so keep it as private as the clips.

**Cloud GPU tips:**
- At least 16 GB of VRAM; any recent NVIDIA card works.
- Install uv on the box, add its SSH host to `~/.ssh/config`, and run `explainer setup --gpu`. That installs every engine and checks the GPU.
- Copy back what you need (`trained_N.pt`, about 0.7 GB) before shutting the instance down: `rsync -a $GPU_HOST:$GPU_DIR/ckpts/ backup/`.

**Kaggle free GPUs (`COMPUTE=kaggle`, training only):**
- Set `COMPUTE=kaggle` in `config.env` and place your own Kaggle API token at `~/.kaggle/kaggle.json` (`chmod 600`; the tool never prompts for or stores credentials). The username comes from that file; set `KAGGLE_USER` in `config.env` only if you authenticate with `KAGGLE_USERNAME` and `KAGGLE_KEY` instead. The kaggle CLI runs through `uvx` at a pinned version.
- The kernel installs the same F5-TTS version as the GPU host, checked against its checksum, and downloads its vocabulary and base model, so it needs internet access, which Kaggle only grants to phone-verified accounts (Settings > Phone verification).
- `explainer setup --gpu`, also the first step of `explainer voice train`, uploads the verified clips in `voice_kit/clips/`, without the held-out ones, as a **private** Kaggle dataset and waits until Kaggle has processed it. It prints no device: the GPU is assigned when the kernel runs. `explainer voice train v2` then pushes a private kernel on a T4 (`--accelerator NvidiaTeslaT4`).
- The kernel exports each checkpoint to `trained_<update>.pt` (about 0.7 GB) as soon as it's saved and deletes the 5.4 GB `model_<update>.pt`, so a run stays under Kaggle's 20 GB output limit. A default run (300 epochs) should finish in one session. If it doesn't, the kernel stops itself after 10 hours, right after saving `model_last.pt`, and running `explainer voice train v2` again pushes a follow-up kernel (`explainer-train-mine-v2-r2`, and so on) that attaches the previous run's output and resumes from it. This resume path hasn't been tested against a real session cap yet. The free tier gives about 30 GPU hours a week.
- `explainer voice status v2` shows the status of each run. `explainer voice eval v2 --checkpoints <N> <N>` downloads only the exported checkpoints, the vocabulary and the run records, once, then scores them locally in the `gpu/` environment: on CUDA or MPS, or slowly on the CPU.
- **Terms:** Kaggle's Terms limit use to internal, personal, non-commercial use, and your recordings are uploaded to Kaggle as a private dataset.

### 4. Pick the best checkpoint

```bash
explainer voice eval v2
explainer voice eval v2 --checkpoints 1200 1800 2400 3000 --refs 02_s02+02_s05
```

The first lists the checkpoints, and scores nothing. The second scores the ones you name.

`--refs` names the reference clips by id (default `s02+s05`, from session 01); pick about 8–10 s of clean, verified clips. Use the same refs in `EXPLAINER_VOICE`.

The reference clips can't be held-out ones. This exports each checkpoint, scores it and zero-shot F5 (the original model with the same reference) on the GPU host, and copies the samples to `voice_kit/generated/eval/mine_v2/` on your laptop.

> ⚠️ **Exporting is required before using an F5 checkpoint.** F5-TTS inference loads the checkpoint's EMA weights, a slow average whose step counter is inherited from pretraining. After a short fine-tune they've barely moved (0.02%, against 0.94% for the real weights), so a raw `model_N.pt` sounds just like the original model. `export_trained.py` (run by `explainer voice eval`) writes the real weights to `trained_N.pt` (0.67 GB).

Every voice reads each held-out sentence you have a verified recording of, with three seeds:

| Score | Measures | Good |
|---|---|---|
| similarity | speaker-embedding similarity to your real clips, held-out ones excluded. The first line printed is what your own recordings of the same sentences score | higher |
| against zero-shot | how much closer to your voice than zero-shot F5 on the same sentences and seeds, with the lowest and highest seed, and on how many samples | above zero with every seed; if the range crosses zero, the fine-tune isn't clearly better |
| pitch spread | pitch variation in semitones | close to your real recordings' value (7.62 in the reference setup); lower sounds flat or robotic |
| tone | low-mid (200–500 Hz) vs presence (2–8 kHz) balance in dB and verdict (`ok` / `warn` / `block`) | `ok`, close to your real clips |

`results.json`, next to the samples, has every sample's scores and the run records. A checkpoint trained before held-out sentences existed has no run record, so a warning says it may have been trained on them. Similarity from before version 0.22.0 used other sentences and another reference, so don't compare it with newer scores.

Then listen. The numbers only shortlist; your ear decides.

**Compare voices of different engines** with the same command:

```bash
explainer voice eval --voices mine:ftv2-2400:02_s02+02_s05:tuned chatterbox:02_s02+02_s05 kokoro:af_heart
```

It takes any voice strings that `EXPLAINER_VOICE` takes, needs `COMPUTE=ssh` or `local`, and changes no settings. After updating from an older version, run `explainer setup --gpu` once first. A `mine` checkpoint has to be exported, which `explainer voice eval v2 --checkpoints` does. Every voice reads the same held-out sentences, three times each (Kokoro once, because it always sounds the same), and you get one table:

| Column | Measures |
|---|---|
| similarity | the speaker similarity above, from 0 (the average of eight other speakers) to 100 (your own recordings of the same sentences), then its lowest and highest take, and the raw value |
| mel match | how close the sound is to your recording of the same words, moment by moment, on the same kind of scale, then the raw distance in dB (lower is better). 100 is the recording itself, so even you wouldn't reach it by reading the sentence again: compare voices with each other, not with their similarity |
| pitch, tone | pitch spread and tone, as above |
| words | takes that pass the check for narration at the first try |
| speed | seconds of audio per second of generation, without loading the model |
| GPU memory | the most the engine needed at once |

Below the table are the **ties**: voices whose scores differ by no more than one of them varies between takes, so the scores can't separate them. The shortlist holds the best voice on each measure and every voice that ties with it. It doesn't choose for you. The samples and `results.json` are in `voice_kit/generated/eval/compare-<time>/`, which git ignores.

### 5. Switch to the new voice

Set `EXPLAINER_VOICE=mine:ftv2-<N>:s02+s05:tuned` in `config.env` (for example `mine:ftv2-2400:s02+s05:tuned`). A newer session's clips can serve as references too (for example `02_s04`). Then run `explainer narrate` for each video you want re-narrated.

Delete raw checkpoints you don't need. Each `model_N.pt` is 5.4 GB; keep the exported `trained_N.pt` you use.

---

## Reference

### Training history

| Version | Data | Result |
|---|---|---|
| v1 (`mine`) | session 01: 36 clips, 4.6 min, 3,000 updates | `ft3000` chosen by ear |

v1 bake-off (3 test lines each, one seed, before held-out sentences):

| Voice | Similarity | Pitch spread (target 7.62) | Word accuracy |
|---|---|---|---|
| F5 original | 0.908 | 6.67 | 95.6% |
| F5 v1, checkpoint 1200 | 0.915 | 6.72 | 95.0% |
| **F5 v1, checkpoint 3000 (chosen)** | **0.921** | 5.82 | 95.6% (before leak trimming) |
| Qwen3-TTS (removed) | 0.893 | 5.38 | 99.7% |
| **Chatterbox (publishing)** | 0.893 | 7.63 | 99.5% |

### Lessons learned

- **Denoise fully for training and references.** Raw or gently denoised audio teaches the clone the room hum.
- **Reference leak:** F5-TTS repeats the end of its reference ("But stick with me") at the start of a line. Padding the reference with silence doesn't help, because F5 strips the silence. `trim_leak.py` fixes it after generation.
- **A reference clip that repeats a word** (one that said "matrix" three times) causes stray words. Avoid such clips as references.
- **Don't watch a remote process with `pgrep -f name` inside `ssh '...'`.** It matches its own command line.
- `deep-filter` can't read 24-bit WAV ("TooWide"), so `process.py` converts to 32-bit float first.
