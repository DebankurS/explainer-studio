# Voice model playbook

Follow this when recording, processing, training, evaluating or deploying a voice. The steps and commands are in `voice_kit/README.md` → "Improving your voice model"; read that first. This file holds only what an agent has to do differently.

- Recording: `make session name=<NN_name>` creates `voice_kit/sessions/<NN_name>/`, `make record session=<NN_name> take=<id>` records a take, and `make voice-process` turns sessions into `voice_kit/clips/`, skipping unchanged ones (`fresh=1` rebuilds all of them).

## Recording a session with the user

1. **Hand over the recorder.** It needs an interactive terminal, so the user runs `make record` in their own terminal tab, in the same terminal app as the agent (macOS grants mic access per app). Give them the exact command and the take ids from `script.md`. After a take: `p` plays it, `c` plays a cleaned preview, `r` records again, Enter keeps it.
2. **Review each take** from `voice_kit/sessions/<NN_name>/<take>.qc.json` (or `make record session=<NN_name> take=<id> check=1`; exit 1 means blocked).
   - `block`: tell the user the fix for each reason (lower the gain, move closer, stop the noise source, allow mic access) and ask for `r`. A boomy `tone` is only a warning for now: share the fix (move back a hand-span or more, angle slightly off-axis, move away from walls/corners, enable the mic's low-cut) without blocking the take. Blocked audio is kept in `prev/`; never move it back by hand.
   - `clean`: fine; `make voice-process` removes steady noise. `ok`: fine. If `tone` is `warn`, share the placement fix before the next take.
   - 🔍 Compare against the session's other takes: `peak_db` and `speech_db` within about 2 dB, `floor_db` no more than 6 dB worse, and the same `device`. Drift means the gain, distance or room changed; say so before the next take.
3. **Process.** `make voice-process`, then report the `CHECK` and `MISSING` lines, and any clip whose `tone` is `block`, (with what each `CHECK` clip says, from `heard`) and the verified minutes it prints. `CHECK` and `MISSING` clips aren't trained on; offer to re-record them. Boomy clips are still trained on while the tone check is uncalibrated, so only share the placement fix for the next session. Under 30 minutes in total, suggest another session.
4. 🔍 **Before `make train` or `make deploy-gpu`:** with `COMPUTE=ssh`, they sync `voice_kit/clips/` to the GPU host with `--delete` (with `COMPUTE=local`, they run directly against `voice_kit/clips/`; with `COMPUTE=kaggle`, they upload the verified clips as a new version of a private Kaggle dataset). Voices whose references name clips (`EXPLAINER_VOICE=…:s02+s05`) break when those clip ids change or disappear. Check `config.env`, tell the user, and agree new reference clips first.
5. **Keep it private.** Takes, `.qc.json` reports, device names and level measurements describe the user's voice and room. They stay local: never in commits, PRs, issues or docs.

## Training and evaluation

- Training: `make train version=vK` starts fine-tuning on the compute backend in the background and takes hours. It notes how many clips sound boomy and from which sessions, but trains on them; pass the placement fix on for the next session. Hand it over as a long job (`AGENTS.md`): the user checks `make train-status version=vK` and tells you when the checkpoints are there.
- Evaluation: `make train-eval version=vK ckpts="..."` exports, scores, and copies samples to `voice_kit/generated/eval/`. Always go through `export_trained.py`: a raw F5 checkpoint loads barely-changed EMA weights.
- The owner chooses voices by ear: shortlist with scores, then play samples on request.
- `make deploy-gpu` (a long job the first time: it builds whisper.cpp, or the `gpu/Dockerfile` image when `GPU_RUNTIME=docker`) sets up the compute backend (`COMPUTE` in `config.env`; `local` on this Linux GPU machine, `ssh` when `GPU_HOST` is set, or `kaggle` for training-only runs) and prints the device it found. If it says `cpu` or warns `no GPU found`, stop and tell the user; a CPU run takes hours. With `COMPUTE=kaggle` it only uploads the clips as a private dataset and prints no device; the kernel gets a T4 when it runs. With `COMPUTE=ssh`, inside `ssh '...'`, `pgrep -f <name>` matches its own command line (with `COMPUTE=local` there is no such wrapper); use `pgrep -x` or check `make train-status` instead.
