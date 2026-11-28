#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
set -a; source "$REPO/config.env"; set +a
VK="$REPO/voice_kit"

ENGINES=()
for d in "$REPO"/gpu/engines/*/; do ENGINES+=("$(basename "$d")"); done

ssh "$GPU_HOST" "mkdir -p $GPU_DIR/clips $GPU_DIR/ckpts $GPU_DIR/generated $GPU_DIR/train_data/Emilia_ZH_EN_pinyin $(printf "$GPU_DIR/engines/%s " "${ENGINES[@]}")"

rsync -a "$VK"/{narrate.py,refs.py,export_trained.py,eval_ckpts.py,score_dir.py,train.sh,run_pending.sh} "$REPO"/gpu/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/"
for e in "${ENGINES[@]}"; do
  rsync -a "$VK"/engines/"$e"*.py "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/engines/$e/"
done
if [[ -f "$VK/clips/manifest.csv" ]]; then
  rsync -a --delete "$VK/clips/" "$GPU_HOST:$GPU_DIR/clips/"
fi

ssh "$GPU_HOST" bash -s -- "$GPU_DIR" <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
cd "${1/#\~/$HOME}"
uv sync --quiet
for e in engines/*/; do (cd "$e" && uv sync --quiet); done
LIB=.venv/lib/python3.12
[[ -e $LIB/data ]] || ln -s "$PWD/train_data" $LIB/data
[[ -e $LIB/ckpts ]] || ln -s "$PWD/ckpts" $LIB/ckpts
VOCAB=train_data/Emilia_ZH_EN_pinyin/vocab.txt
[[ -f $VOCAB ]] || uv run python -c "from cached_path import cached_path; import shutil; shutil.copy(cached_path('hf://SWivid/F5-TTS/F5TTS_v1_Base/vocab.txt'), '$VOCAB')"
uv run python -c "import torch; print('GPU ready:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
REMOTE
