#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/config.sh"
VK="$REPO/voice_kit"

usage() {
  cat <<USAGE
usage: scripts/compute.sh <verb> [args]
  info                                 the backend in use (COMPUTE in config.env)
  setup                                install or update the engines where jobs run
  run-pending <pending.json> <out_dir> generate narration lines with a GPU engine
  train <version> [epochs]             start fine-tuning in the background
  status <version>                     GPU usage, latest update, saved checkpoints
  eval <version> <ckpt>...             export and score checkpoints
  fetch <version>                      copy evaluation samples back
  render <video> [scene_class]         render a narrated video at 1080p on the host, copy the mp4 back
USAGE
  exit 1
}

ssh_info() {
  echo "compute: ssh ($GPU_HOST:$GPU_DIR); device picked there at run time (cuda, mps, then cpu)"
}

ssh_env() {
  echo "export PATH=\$HOME/.local/bin:\$PATH${VK_DEVICE:+ VK_DEVICE=$VK_DEVICE};"
}

ssh_remote() {
  ssh "$GPU_HOST" "$(ssh_env) cd $GPU_DIR && $1"
}

ssh_setup() {
  local engines=()
  for d in "$REPO"/gpu/engines/*/; do engines+=("$(basename "$d")"); done
  ssh "$GPU_HOST" "mkdir -p $GPU_DIR/clips $GPU_DIR/ckpts $GPU_DIR/generated $GPU_DIR/train_data/Emilia_ZH_EN_pinyin $(printf "$GPU_DIR/engines/%s " "${engines[@]}")"
  rsync -a "$VK"/{narrate.py,refs.py,device.py,export_trained.py,eval_ckpts.py,score_dir.py,train.sh,run_pending.sh} "$REPO"/gpu/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/"
  for e in "${engines[@]}"; do
    rsync -a "$VK"/engines/"$e"*.py "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/engines/$e/"
  done
  if [[ -f "$VK/clips/manifest.csv" ]]; then
    rsync -a --delete "$VK/clips/" "$GPU_HOST:$GPU_DIR/clips/"
  fi
  ssh "$GPU_HOST" "$(ssh_env) bash -s -- $GPU_DIR" <<'REMOTE'
set -euo pipefail
cd "${1/#\~/$HOME}"
uv sync --quiet
for e in engines/*/; do (cd "$e" && uv sync --quiet); done
LIB=.venv/lib/python3.12
[[ -e $LIB/data ]] || ln -s "$PWD/train_data" $LIB/data
[[ -e $LIB/ckpts ]] || ln -s "$PWD/ckpts" $LIB/ckpts
VOCAB=train_data/Emilia_ZH_EN_pinyin/vocab.txt
[[ -f $VOCAB ]] || uv run python -c "from cached_path import cached_path; import shutil; shutil.copy(cached_path('hf://SWivid/F5-TTS/F5TTS_v1_Base/vocab.txt'), '$VOCAB')"
uv run python device.py
REMOTE
}

ssh_run_pending() {
  local pending="$1" out="$2" name
  name="$(basename "$out")"
  echo "generating on $GPU_HOST"
  mkdir -p "$out"
  rsync -a "$pending" "$GPU_HOST:$GPU_DIR/generated/${name}.pending.json"
  ssh "$GPU_HOST" "$(ssh_env) $GPU_DIR/run_pending.sh $GPU_DIR/generated/${name}.pending.json $GPU_DIR/generated/${name}" 2>&1 | grep -aE "^\[|Error|error:|warning:" || true
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${name}/" "$out/"
}

ssh_train() {
  ssh_remote "./train.sh $1 ${2:-300}"
}

ssh_status() {
  ssh_remote "PATH=\"\$PATH:/usr/lib/wsl/lib\" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader; \
    tail -c 3000 train_mine_$1.log 2>/dev/null | tr \"\r\" \"\n\" | grep -a \"update=\" | tail -1; \
    ls ckpts/mine_$1 2>/dev/null || echo \"no checkpoints yet\""
}

ssh_eval() {
  local version="$1"
  shift
  ssh_remote "VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python export_trained.py $* && VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python eval_ckpts.py ${*/#/trained_}"
}

ssh_fetch() {
  mkdir -p "$VK/generated/eval/mine_$1"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/eval/mine_$1/" "$VK/generated/eval/mine_$1/"
}

ssh_render() {
  local video="$1" scene="${2:-}" dir="${RENDER_DIR:-explainer-render}" src="$REPO/videos/$1"
  [[ -d "$src" ]] || { echo "no such video: videos/$video" >&2; exit 1; }
  echo "rendering on $GPU_HOST:$dir"
  ssh "$GPU_HOST" "mkdir -p $dir/videos/$video"
  rsync -a "$REPO"/{pyproject.toml,uv.lock,README.md} "$GPU_HOST:$dir/"
  rsync -a --delete "$REPO/explainer/" "$GPU_HOST:$dir/explainer/"
  rsync -a --delete --exclude node_modules --exclude out --exclude media --exclude pending.json "$src/" "$GPU_HOST:$dir/videos/$video/"
  if [[ -f "$src/package.json" ]]; then
    ssh "$GPU_HOST" "bash -s -- $dir/videos/$video $video" <<'REMOTE'
set -euo pipefail
[[ -s "$HOME/.nvm/nvm.sh" ]] && source "$HOME/.nvm/nvm.sh" > /dev/null
cd "${1/#\~/$HOME}"
command -v npx > /dev/null || { echo "Node.js 20.19+ is not installed on this host" >&2; exit 1; }
[[ -f node_modules/.package-lock.json && node_modules/.package-lock.json -nt package-lock.json ]] || npm ci --silent --no-audit --no-fund
npx remotion render Video "out/$2.mp4" --log=error
REMOTE
    mkdir -p "$src/out"
    rsync -a "$GPU_HOST:$dir/videos/$video/out/$video.mp4" "$src/out/"
    echo "video: videos/$video/out/$video.mp4"
  else
    [[ -n "$scene" ]] || { echo "no NarratedScene class found in videos/$video/$video.py" >&2; exit 1; }
    ssh "$GPU_HOST" "$(ssh_env)${EXPLAINER_VOICE:+ export EXPLAINER_VOICE='$EXPLAINER_VOICE';}${EXPLAINER_PUBLISH_VOICE:+ export EXPLAINER_PUBLISH_VOICE='$EXPLAINER_PUBLISH_VOICE';} bash -s -- $dir $video $scene" <<'REMOTE'
set -euo pipefail
cd "${1/#\~/$HOME}"
command -v latex > /dev/null || { echo "LaTeX is not installed on this host (Ubuntu: sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm)" >&2; exit 1; }
uv sync --quiet
cd "videos/$2"
uv run manim -r 1920,1080 --frame_rate 30 --progress_bar none "$2.py" "$3"
if [[ -s voice/pending.json ]]; then echo "warning: some lines had no narration; run make narrate video=$2 first" >&2; fi
REMOTE
    local out="media/videos/$video/1080p30"
    mkdir -p "$src/$out"
    rsync -a --exclude partial_movie_files "$GPU_HOST:$dir/videos/$video/$out/" "$src/$out/"
    echo "video: videos/$video/$out/$scene.mp4"
  fi
}

none_info() {
  echo "compute: none (Kokoro runs locally; set COMPUTE or GPU_HOST in config.env for other engines and training)"
}

[[ $# -ge 1 ]] || usage
VERB="$1"
shift
case "$COMPUTE" in
  ssh)
    [[ -n "${GPU_HOST:-}" ]] || { echo "COMPUTE=ssh needs GPU_HOST in config.env (any SSH-reachable Linux machine with an NVIDIA GPU)" >&2; exit 1; } ;;
  "")
    COMPUTE=none ;;
  local | kaggle)
    [[ "$VERB" == info ]] && { echo "compute: $COMPUTE (not supported yet)"; exit 0; }
    echo "COMPUTE=$COMPUTE is not supported yet; use COMPUTE=ssh with GPU_HOST" >&2
    exit 1 ;;
  *)
    echo "unknown COMPUTE=$COMPUTE; expected ssh (local and kaggle are planned)" >&2
    exit 1 ;;
esac

FN="${COMPUTE}_${VERB//-/_}"
if ! declare -F "$FN" > /dev/null; then
  if [[ "$COMPUTE" == none ]]; then
    hint=""
    [[ "$VERB" == run-pending ]] && hint=" (for narration without one, use EXPLAINER_VOICE=kokoro:af_heart)"
    echo "no compute backend for '$VERB': set GPU_HOST in config.env$hint" >&2
  else
    usage
  fi
  exit 1
fi
"$FN" "$@"
