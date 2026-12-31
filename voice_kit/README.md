# Making your own voice

You record yourself, turn the recordings into clean clips, train a voice model on a machine with an NVIDIA GPU, and narrate videos with the result. Recording and processing run on your own computer (processing needs macOS or Linux, also in WSL2). Every new session can train a better version, and older versions stay usable. Folders without a longer path are in `voice_kit/`.

**Only clone a voice with consent:** your own, or that of someone who has explicitly agreed. Your recordings and everything made from them stay out of git; keep them private.

```bash
explainer voice record 02_general
explainer voice process
explainer voice train v2
explainer voice status v2
explainer voice eval v2
```

Without training, Chatterbox can imitate your voice from a few clips: do steps 1 and 2, run `explainer setup --gpu`, then set `EXPLAINER_VOICE=chatterbox:02_s02+02_s05`, with your own [clip ids](#2-process), in `config.env`. The [licences](../README.md#licences) decide which voice you may use for published work.

## Set up the GPU worker

The GPU worker is the Linux machine that trains and speaks your voice, and also Kokoro's voices with `--remote` or [`EXPLAINER_REMOTE=yes`](../docs/STYLES.md#working-on-the-gpu-worker). Choose one in `config.env`:

| Setting | The worker is |
|---|---|
| `GPU_HOST=<ssh name>` | a machine you reach over SSH: a workstation, a Windows PC with Linux in WSL2, or a rented GPU. Files go into `GPU_DIR` there. For another port, use a `Host` alias in `~/.ssh/config` |
| `COMPUTE=local` | this computer, if it runs Linux and has an NVIDIA GPU |
| `COMPUTE=kaggle` | [Kaggle's free GPUs](#train-on-kaggle), for training only |

It needs about 16 GB of GPU memory for training, and `python3`, `uv`, `rsync`, `ffmpeg` and a C compiler (on Ubuntu: `sudo apt install python3 rsync ffmpeg build-essential cmake`). Then run this once, and again after updating this repo:

```bash
explainer setup --gpu
```

It installs the voice engines and Whisper, and checks the GPU. Over SSH, it also **replaces the voice clips on the worker with the ones on this computer.** If it finds no GPU, a warning says so: narration is then very slow, and training refuses to start. `VK_DEVICE` (`cuda`, `mps` or `cpu`) in `config.env` overrides its choice. Setup waits until nothing else runs on the worker, and later jobs wait for it.

**With Docker** (optional), set `GPU_RUNTIME=docker` to run the voice engines, training and scoring in a container instead. It needs the NVIDIA Container Toolkit on Linux to use a GPU, or Docker Desktop with WSL2 on Windows, which is free for personal use, education and small businesses, and paid for larger companies. On a Mac, Docker can't use the GPU. To stop a training run, use `docker stop explainer_train_mine_<version>`.

**On a rented GPU,** copy the exported checkpoints (`trained_N.pt`, about 0.7 GB each) back before you shut it down: `rsync -a $GPU_HOST:$GPU_DIR/ckpts/ backup/`.

## Improving your voice model

### 1. Record a new session

The session `02_general` is ready to record. To make another, give it a number of its own:

```bash
explainer voice new 03_weekend
explainer voice new 03_weekend --packs core conversational --talk 6
explainer voice new 03_weekend --prompts explain story compare
```

The first makes about 3 minutes of sentences to read, from the packs `core` and `numbers`, and 5 random prompts for about 8 minutes of free talk. The others choose the packs, the number of prompts, or the prompts. All of it is in `sessions/03_weekend/script.md`. Two sessions with the same number overwrite each other's clips; if that happened, rename one and process again before you train.

- **Free talk matters most.** It teaches the model your natural rhythm, so aim for at least two-thirds. Aim for 15–20 minutes in total, across sessions; 30 or more should be a big step up.
- **Packs** are the files in [`scripts/`](scripts/): `core` (the sounds of English), `conversational`, `emphasis` and `numbers`, and the prompts in `freetalk.md`. A Markdown file with numbered sentences there is a pack of your own, for example with the words of your field.
- **Record `core` or `numbers` at least once.** They hold the sentences of `heldout.txt`, which are never trained on, so that step 4 can judge the model on sentences it hasn't seen. If you only use packs of your own, add some of their sentences to that list before the first training, then leave it alone, or versions can't be compared.

Then record, take by take. The second form records a certain take, also again:

```bash
explainer voice record 03_weekend
explainer voice record 03_weekend freetalk_story
```

The first time, you choose the microphone. It is saved as `REC_DEVICE` in `config.env`, and `--choose-mic` changes it later. Press Enter, stay silent for 2 seconds, speak, and press Enter to stop. The `|` on the meter marks the peak to aim for, -12 dB. Each take is then checked:

| Result | When | What happens |
|---|---|---|
| **OK** | voice 35 dB or more above the background | kept |
| **OK, will be cleaned** | voice 15–35 dB above a steady background | kept; the next step removes the noise, and `c` plays a cleaned preview |
| **BLOCKED** | clipping, dropouts, silence from the mic, under 5 s, a background that wanders, or a voice less than 15 dB above it | not kept as the take; record again |

It also notes smaller problems, such as a boomy tone or a Bluetooth mic. Nothing is deleted: earlier and blocked takes move to `sessions/<session>/prev/`.

- **Keep it the same in every session:** the same mic and input level, 15–20 cm away, slightly off-axis, away from walls and corners. Use the mic's low-cut if it has one, and turn off noise suppression and voice processing.
- **When reading,** leave about 1 second between sentences and don't read the numbers. Repeat a line you got wrong; the best take is kept.
- **macOS** asks once whether your terminal may use the microphone. If you refused, takes are silent and blocked; allow it in System Settings > Privacy & Security > Microphone.
- **Linux** needs `sudo apt install libportaudio2`, and **WSL2** also `pulseaudio-utils`.
- **Windows without WSL2** can also record. Install uv (`winget install astral-sh.uv`), clone the repo a second time on a Windows drive, and run `uv run python voice_kit/record.py <session> <take>` there, not from a `\\wsl$\` path. Then copy the session's folder into the copy in WSL and check each take as below.
- **With another app,** save mono, 48 kHz, 24-bit WAV as `sessions/<session>/<take>.wav`, then run `explainer voice record <session> <take> --check`.

### 2. Process

`explainer voice process` cleans each recording, finds the sentences, cuts them into clips, and checks every clip against its text with [the same rules as narration](../docs/TECH_NOTES.md#checking-the-words). `clips/manifest.csv` lists the result. A clip's id is its sentence or free-talk number with the session's number in front, such as `02_s01` or `02_f03`; session 01 has no number in front.

| Status | Meaning |
|---|---|
| `OK`, `FREE` | read or free talk that passed the check. Only these are trained on |
| `CHECK` | the clip says something else, shown under `heard`. Record it again. If only a name is spelt differently, add it to `explainer/pronunciations.json` and process again, with `--fresh` if the name is only in free talk |
| `MISSING` | the sentence wasn't found. Record it again |

A clip whose `tone` is `block` sounds boomy. It is still trained on, so take it as advice for the next session. Unchanged sessions are skipped. Use `--fresh` to make all clips again, after upgrading `whisper-cli` or when a `--fresh` run was interrupted. If a run stops partway, fix the cause and run it again; finished sessions are kept.

### 3. Train a new version

```bash
explainer voice train v2
explainer voice status v2
```

The first copies the clips to the worker and starts training in the background: 300 epochs, or as many as you give with `--epochs`. On a recent 16 GB GPU, 5 minutes of clips take about 30 minutes. It has ended when `status` shows an idle GPU. Training waits for the jobs before it, and narrations, scoring and setup started later wait until it has ended. While a setup waits, renders, drafts and Kokoro narrations on the worker wait too. If other programs use the GPU, training waits up to 30 minutes for enough free memory, then stops.

Each version has its own folder on the worker, `ckpts/mine_v2/`, with a checkpoint every 300 updates. `run-<time>.json` there records what it was trained with. It contains what you said, so keep it as private as the clips.

#### Train on Kaggle

**Terms:** Kaggle allows only internal, personal, non-commercial use, and your clips are uploaded to it as a **private** dataset.

- **Before you start:** verify your phone number on Kaggle, because training needs internet access there. Save your API token as `~/.kaggle/kaggle.json` (`chmod 600`). If you use `KAGGLE_USERNAME` and `KAGGLE_KEY` instead, also set `KAGGLE_USER` in `config.env`.
- **Limits:** about 30 GPU hours a week. A default run should fit in one session. A longer one stops itself after 10 hours, and `explainer voice train v2` then continues it; that hasn't been tested against a real limit yet.
- **Scoring** runs on this computer, and is slow without a GPU. `explainer voice eval` downloads the checkpoints first.

### 4. Pick the best checkpoint

```bash
explainer voice eval v2
explainer voice eval v2 --checkpoints 1800 2400 3000 --refs 02_s02+02_s05
```

The first lists the checkpoints. The second exports the ones you name, which they need before any use, and scores them next to the original F5 model. `--refs` names the clips to imitate, about 8–10 s of clean ones that aren't held out, and the same ones you'll use in step 5; without it, `s02+s05` from session 01 is used. The samples and `results.json` are copied to `generated/eval/mine_v2/`.

Every voice reads the held-out sentences you have recorded, three times each:

| Score | Measures | Good |
|---|---|---|
| similarity | how close the voice is to your real clips. The first line shows what your own recordings score | higher |
| against zero-shot | the gain over the original model, with its lowest and highest seed | above zero with every seed; otherwise the training didn't clearly help |
| pitch spread | how much the pitch varies, in semitones | close to your real recordings; lower sounds flat |
| tone | the balance of low and high sounds | `ok`, close to your real clips |

The numbers only make a shortlist. Listen to the samples, and let your ear decide.

#### Compare voices of different engines

```bash
explainer voice eval --voices mine:ftv2-2400:02_s02+02_s05:tuned chatterbox:02_s02+02_s05 kokoro:af_heart
```

This needs a worker of your own, not Kaggle, and exported checkpoints. The table shows pitch and tone as above, and:

| Column | Measures |
|---|---|
| similarity | from 0, the average of eight other speakers, to 100, your own recordings, with the lowest and highest take |
| mel match | how close the sound is to your recording of the same words. 100 is the recording itself, so compare it only between voices, not with similarity |
| words | takes that pass the check for narration at the first try |
| speed, GPU memory | seconds of audio for each second of work, and the most memory the engine needed |

**Ties** are voices whose scores are too close to separate. The shortlist has the best voice on each measure and all that tie with it. The samples are in `generated/eval/compare-<time>/`.

### 5. Switch to the new voice

Set `EXPLAINER_VOICE=mine:ftv2-2400:02_s02+02_s05:tuned` in `config.env`, with your version, checkpoint and reference clips, then run `explainer narrate` for each video you want in the new voice. Raw checkpoints (`model_N.pt`) take 5.4 GB each; delete the ones you don't need, and keep the `trained_N.pt` you use.
