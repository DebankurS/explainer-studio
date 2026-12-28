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
else
  PY="uv run python"
fi
$PY device.py --training
$PY training.py metadata "$NAME" "$EPOCHS"

PREP_SCRIPT="$($PY -c "from importlib.resources import files; print(files('f5_tts') / 'train/datasets/prepare_csv_wavs.py')")"
$PY "$PREP_SCRIPT" \
  clips/metadata.csv "train_data/${NAME}_pinyin" | grep -E "[Ss]kipping|^For "
$PY training.py record "$NAME" "$EPOCHS"

if [[ "${VK_TRAIN_FG:-}" == "1" ]]; then
  $PY training.py finetune "$NAME" "$EPOCHS" 2>&1 | tee "train_${NAME}.log"
else
  nohup $PY training.py finetune "$NAME" "$EPOCHS" > "train_${NAME}.log" 2>&1 < /dev/null &
  echo "training $NAME in background (pid $!); log: $VK/train_${NAME}.log; checkpoints: $VK/ckpts/$NAME/"
fi
