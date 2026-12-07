#!/usr/bin/env bash
set -euo pipefail

VERSION="${1:?usage: train.sh <version, e.g. v2> [epochs]}"
EPOCHS="${2:-300}"
NAME="mine_${VERSION}"
VK="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/bin:$PATH"
cd "$VK"
if [[ -x "/opt/vk/venv/bin/python" ]]; then
  PY=/opt/vk/venv/bin/python
  FINETUNE=/opt/vk/venv/bin/f5-tts_finetune-cli
else
  PY="uv run python"
  FINETUNE="uv run f5-tts_finetune-cli"
fi
$PY device.py --training

$PY - "$NAME" <<'EOF'
import csv, os, sys
from take_check import validate_training_manifest

validate_training_manifest("clips/manifest.csv")
rows = [r for r in csv.DictReader(open("clips/manifest.csv")) if r["file"] and r["status"] in ("OK", "FREE")]
with open("clips/metadata.csv", "w") as f:
    f.write("audio_file|text\n")
    for r in rows:
        f.write(os.path.abspath("clips/" + r["file"]) + "|" + r["text"] + "\n")
print(f"{sys.argv[1]}: {len(rows)} clips, {sum(float(r['duration']) for r in rows) / 60:.1f} minutes")
EOF

PREP_SCRIPT="$($PY -c "from importlib.resources import files; print(files('f5_tts') / 'train/datasets/prepare_csv_wavs.py')")"
$PY "$PREP_SCRIPT" \
  clips/metadata.csv "train_data/${NAME}_pinyin" | tail -3

if [[ "${VK_TRAIN_FG:-}" == "1" ]]; then
  $FINETUNE --exp_name F5TTS_v1_Base --dataset_name "$NAME" --finetune --tokenizer pinyin \
    --learning_rate 1e-5 --batch_size_per_gpu 3200 --batch_size_type frame --max_samples 64 --epochs "$EPOCHS" \
    --num_warmup_updates 100 --save_per_updates 300 --last_per_updates 100 --keep_last_n_checkpoints -1 \
    2>&1 | tee "train_${NAME}.log"
else
  nohup $FINETUNE --exp_name F5TTS_v1_Base --dataset_name "$NAME" --finetune --tokenizer pinyin \
    --learning_rate 1e-5 --batch_size_per_gpu 3200 --batch_size_type frame --max_samples 64 --epochs "$EPOCHS" \
    --num_warmup_updates 100 --save_per_updates 300 --last_per_updates 100 --keep_last_n_checkpoints -1 \
    > "train_${NAME}.log" 2>&1 < /dev/null &
  echo "training $NAME in background (pid $!); log: $VK/train_${NAME}.log; checkpoints: $VK/ckpts/$NAME/"
fi
