# voice_kit

Your voice, as a model you can keep improving. You record sessions on the local machine, turn them into clean clips, fine-tune a TTS model on the GPU host, and narrate videos with the result.

```
sessions/NN_name/  ──process.py──►  clips/ (+ manifest.csv)  ──deploy──►  GPU host: train.sh ──► ckpts/mine_vK/
  script.md + part*.wav               denoised, one per sentence                export_trained.py → trained_N.pt
  + freetalk.wav                                                                eval_ckpts.py → choose checkpoint
                                                                                EXPLAINER_VOICE = "mine:ftvK-N:..."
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
  sessions/
    01_initial/       script.md + recordings (recordings are git-ignored)
    02_expand/        script.md, ready to record   ← next session
  clips/              processed clips from all sessions + manifest.csv   (generated, git-ignored)
  cleaned/            denoised session audio                             (generated, git-ignored)
  generated/          narration batches and evaluation output            (generated, git-ignored)
  models/             ggml-large-v3-turbo.bin (Whisper)                  (download, git-ignored)
  tools/deep-filter   DeepFilterNet3 binary                              (download, git-ignored)
  process.py          sessions → clips (local machine)
  verify.py           checks generated narration against its text with Whisper (local machine)
  trim_leak.py        cuts the reference leak from the start of F5 output (local machine)
  train.sh            builds a dataset and starts fine-tuning version vK (GPU host)
  export_trained.py   makes an F5 checkpoint usable for inference (GPU host)
  eval_ckpts.py       scores checkpoints; score_dir.py scores any folder (GPU host)
  narrate.py          F5-TTS batch narration (GPU host)
  refs.py             builds reference audio from clip ids (GPU host)
  run_pending.sh      dispatches a narration batch to the right engine (GPU host)
  engines/            per-engine generation scripts (GPU host)
```

`scripts/deploy_gpu.sh` copies the GPU-host files and `clips/` to `$GPU_HOST:$GPU_DIR`.

---

## Improving your voice model

This section stays open. Each new session adds more of your voice, and retraining folds everything recorded so far into a new model version.

### 1. Record a new session

1. Edit `sessions/02_expand/script.md`, or copy it to `sessions/03_<topic>/script.md`. Keep the `## Part N` headings and the `N. sentence` format. Add the vocabulary, phrasing, and styles your future videos will need.
2. Record with a decent USB mic, using the same setup every time:
   - Speak from a consistent distance, about 10 cm.
   - Set the input level so peaks reach about -12 dB, never clipping.
   - Mono, 48 kHz, export as **WAV, 24-bit PCM**.
   - Turn off noise suppression and voice processing.
   - 2 s of silence first, about 1 s between sentences. Don't read the numbers. Repeat flubbed lines; the best take is kept automatically.
3. Save `part1.wav`, `part2.wav`, … and `freetalk.wav` (2–3 min unscripted) into the session folder.

Tips for a better model:
- Variety beats volume: questions, emphasis, asides, excitement, slow careful explanation.
- Unscripted free talk is the most valuable minute for minute.
- Keep the mic setup identical across sessions so the model learns one consistent voice.
- About 10–15 minutes in total is a good next target; 30 minutes or more should be a big step up.

### 2. Process (local machine)

```bash
uv run python voice_kit/process.py
```

For every session, `process.py`:
1. Denoises the audio with DeepFilterNet at full strength (cached in `cleaned/`).
2. Transcribes it with word timestamps.
3. Finds every script sentence and keeps the best take of any repeat.
4. Cuts free talk into 2–12 s clips at quiet points.

Clip ids:
- Session 01: `s01`…, `f02`…
- Later sessions are prefixed with their number: `02_s01`, `02_f03`.

Every sentence should come out `OK`. `CHECK` means the take differed slightly from the script (fine if you said it differently on purpose). `MISSING` means the sentence wasn't found.

### 3. Train a new version (GPU host)

```bash
scripts/deploy_gpu.sh
ssh "$GPU_HOST" '~/voice_kit/train.sh v2'
```

`deploy_gpu.sh` syncs the clips and scripts. `train.sh v2` then:
1. Builds `clips/metadata.csv` from the manifest.
2. Prepares the dataset `mine_v2`.
3. Starts fine-tuning in the background: 300 epochs by default (`train.sh v2 400` to change), learning rate 1e-5, a checkpoint every 300 updates.

On a 16 GB RTX 50-series GPU, 4.6 minutes of data trains at about 2 updates per second, about 30 minutes for 3,000 updates. More data takes proportionally longer. Progress is in `~/voice_kit/train_mine_v2.log`. Training is finished when `nvidia-smi` shows the GPU idle.

A new version never touches the old one: checkpoints go to `ckpts/mine_v2/`.

### 4. Pick the best checkpoint (GPU host)

```bash
cd ~/voice_kit
VK_DATASET=mine_v2 uv run python export_trained.py 1200 1800 2400 3000
VK_DATASET=mine_v2 uv run python eval_ckpts.py trained_1200 trained_1800 trained_2400 trained_3000
```

> ⚠️ **Always export before using an F5 checkpoint.** F5-TTS inference loads the checkpoint's EMA weights, a slow average whose step counter is inherited from pretraining. After a short fine-tune they've barely moved (0.02%, against 0.94% for the real weights), so a raw `model_N.pt` sounds just like the original model. `export_trained.py` writes the real weights to `trained_N.pt` (0.67 GB).

`eval_ckpts.py` scores each checkpoint on 3 test lines:

| Score | Measures | Good |
|---|---|---|
| similarity | speaker-embedding similarity to your real clips | higher |
| pitch spread | pitch variation in semitones | close to your real recordings' value (7.62 in the reference setup); lower sounds flat or robotic |

Then listen. The numbers only shortlist; your ear decides. Samples are in `~/voice_kit/generated/eval/mine_v2/`.

### 5. Switch to the new voice

Set `EXPLAINER_VOICE=mine:ftv2-<N>:s02+s05:tuned` in `config.env`. A newer session's clips can serve as references too (for example `02_s04`). Then run `scripts/narrate.sh` for each video you want re-narrated.

Delete raw checkpoints you don't need. Each `model_N.pt` is 5.4 GB; keep the exported `trained_N.pt` you use.

---

## Reference

### Training history

| Version | Data | Result |
|---|---|---|
| v1 (`mine`) | session 01: 36 clips, 4.6 min, 3,000 updates | `ft3000` chosen by ear |

v1 bake-off (3 test lines each):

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
