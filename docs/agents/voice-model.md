# Voice model playbook

Follow this when recording, processing, training, evaluating or deploying a voice. The steps and commands are in `voice_kit/README.md` → "Improving your voice model"; read that first. This file holds only what an agent has to do differently.

- Recording: `make session name=<NN_name>` creates `voice_kit/sessions/<NN_name>/`, `make record session=<NN_name> take=<id>` records a take (the user runs it: it needs an interactive terminal; agents check a take with `check=1`, exit 1 means blocked), and `make voice-process` turns all sessions into `voice_kit/clips/`.
- Training: `make train version=vK` starts fine-tuning on the GPU host in the background; `make train-status version=vK` shows progress.
- Evaluation: `make train-eval version=vK ckpts="..."` exports, scores, and copies samples to `voice_kit/generated/eval/`. Always go through `export_trained.py`: a raw F5 checkpoint loads barely-changed EMA weights.
- The owner chooses voices by ear: shortlist with scores, then play samples on request.
- `make deploy-gpu` sets up the compute backend (`COMPUTE` in `config.env`; `ssh` when `GPU_HOST` is set) and prints the device it found. If it says `cpu` or warns `no GPU found`, stop and tell the user; a CPU run takes hours. Inside `ssh '...'`, `pgrep -f <name>` matches its own command line; use `pgrep -x` or check `make train-status` instead.
