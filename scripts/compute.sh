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
  check <pending.json> <raw_dir> <voice_dir>  trim, time and verify generated lines with Whisper on the host
  train <version> [epochs]             start fine-tuning in the background
  status <version>                     GPU usage, latest update, saved checkpoints
  eval <version> <ckpt>...             export and score checkpoints
  fetch <version>                      copy evaluation samples back
  render <video> [scene_class]         render a narrated video at 1080p on the host, copy the mp4 back to output/
USAGE
  exit 1
}

ssh_info() {
  local extra=""
  [[ "$GPU_RUNTIME" == docker ]] && extra="; runtime: docker ($GPU_IMAGE)"
  echo "compute: ssh ($GPU_HOST:$GPU_DIR); device picked there at run time (cuda, mps, then cpu)$extra"
}

local_docker() {
  docker run --rm --gpus all \
    -v "$VK:/workspace" \
    -v "$REPO/explainer:/workspace/explainer:ro" \
    -v explainer-hf-cache:/root/.cache/huggingface \
    -w /workspace \
    ${VK_DEVICE:+-e VK_DEVICE="$VK_DEVICE"} \
    "$GPU_IMAGE" "$@"
}

ssh_env() {
  echo "export PATH=\$HOME/.local/bin:\$PATH${VK_DEVICE:+ VK_DEVICE=$VK_DEVICE};"
}

ssh_remote() {
  ssh "$GPU_HOST" "$(ssh_env) cd $GPU_DIR && $1"
}

setup_worker_script() {
  cat <<'SETUP'
set -euo pipefail
command -v uv > /dev/null || { echo "uv is not installed on this machine: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
cd "${1/#\~/$HOME}"
uv sync --quiet
for e in engines/*/; do (cd "$e" && uv sync --quiet); done
LIB="$(uv run python -c "from pathlib import Path; import sysconfig; print(Path(sysconfig.get_path('purelib')).parent)")"
[[ -e "$LIB/data" ]] || ln -s "$PWD/train_data" "$LIB/data"
[[ -e "$LIB/ckpts" ]] || ln -s "$PWD/ckpts" "$LIB/ckpts"
VOCAB=train_data/Emilia_ZH_EN_pinyin/vocab.txt
[[ -f "$VOCAB" ]] || uv run python -c "from cached_path import cached_path; import shutil; shutil.copy(cached_path('hf://SWivid/F5-TTS/F5TTS_v1_Base/vocab.txt'), '$VOCAB')"
CUDA=OFF
for d in /usr/local/cuda/bin /usr/lib/wsl/lib; do [[ -d "$d" ]] && PATH="$PATH:$d"; done
command -v nvcc > /dev/null && CUDA=ON
whisper_ready() {
  [[ -x whisper.cpp/build/bin/whisper-cli ]] && return 0
  local w
  w="$(command -v whisper-cli)" || return 1
  [[ "$CUDA" == OFF ]] || ldd "$w" 2> /dev/null | grep -qE "libcuda|libcublas|ggml-cuda"
}
if ! whisper_ready; then
  command -v cmake > /dev/null || { echo "cmake is missing; install it (Ubuntu: sudo apt install cmake build-essential)" >&2; exit 1; }
  if [[ ! -d whisper.cpp ]]; then
    echo "whisper.cpp: cloning"
    git clone -q --depth 1 https://github.com/ggml-org/whisper.cpp
  fi
  LOG="$PWD/whisper-build.log"
  echo "whisper.cpp: building whisper-cli (CUDA $CUDA; about 10 minutes with CUDA), also logged to $LOG"
  if ! { cmake -S whisper.cpp -B whisper.cpp/build -DGGML_CUDA=$CUDA -DCMAKE_BUILD_TYPE=Release && cmake --build whisper.cpp/build -j --config Release --target whisper-cli; } 2>&1 | tee "$LOG"; then
    echo "whisper.cpp: build failed; full log in $LOG" >&2
    exit 1
  fi
  echo "whisper.cpp: built"
fi
WM=models/ggml-large-v3-turbo.bin
if [[ ! -f "$WM" ]]; then
  echo "whisper model: downloading ggml-large-v3-turbo.bin (1.6 GB)"
  curl -fL --progress-bar -o "$WM.part" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
  mv "$WM.part" "$WM"
fi
uv run python device.py
SETUP
}

ssh_setup() {
  local engines=()
  for d in "$REPO"/gpu/engines/*/; do engines+=("$(basename "$d")"); done
  ssh "$GPU_HOST" "mkdir -p $GPU_DIR/clips $GPU_DIR/ckpts $GPU_DIR/generated $GPU_DIR/models $GPU_DIR/train_data/Emilia_ZH_EN_pinyin $(printf "$GPU_DIR/engines/%s " "${engines[@]}")"
  rsync -a "$VK"/{narrate.py,refs.py,device.py,export_trained.py,eval_ckpts.py,score_dir.py,train.sh,run_pending.sh,check_pending.sh,process.py,trim_leak.py,verify.py} "$REPO"/gpu/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/"
  rsync -a --delete --exclude __pycache__ "$REPO/explainer/" "$GPU_HOST:$GPU_DIR/explainer/"
  for e in "${engines[@]}"; do
    rsync -a "$VK"/engines/"$e"*.py "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/engines/$e/"
  done
  if [[ -f "$VK/clips/manifest.csv" ]]; then
    rsync -a --delete "$VK/clips/" "$GPU_HOST:$GPU_DIR/clips/"
  fi
  if [[ "$GPU_RUNTIME" == docker ]]; then
    rsync -a --delete "$REPO/gpu/" "$GPU_HOST:$GPU_DIR/gpu/"
    ssh "$GPU_HOST" "$(ssh_env) cd $GPU_DIR && command -v docker > /dev/null && docker build -t $GPU_IMAGE -f gpu/Dockerfile . && docker run --rm --gpus all -v \"\$PWD:/workspace\" -v explainer-hf-cache:/root/.cache/huggingface -w /workspace $GPU_IMAGE /opt/vk/venv/bin/python -c \"import os; os.makedirs('train_data/Emilia_ZH_EN_pinyin', exist_ok=True)\" && { [[ -f train_data/Emilia_ZH_EN_pinyin/vocab.txt ]] || docker run --rm -v \"\$PWD:/workspace\" -w /workspace $GPU_IMAGE /opt/vk/venv/bin/python -c \"from cached_path import cached_path; import shutil; shutil.copy(cached_path('hf://SWivid/F5-TTS/F5TTS_v1_Base/vocab.txt'), 'train_data/Emilia_ZH_EN_pinyin/vocab.txt')\"; } && { [[ -f models/ggml-large-v3-turbo.bin ]] || { echo 'whisper model: downloading ggml-large-v3-turbo.bin (1.6 GB)'; curl -fL --progress-bar -o models/ggml-large-v3-turbo.bin.part https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin && mv models/ggml-large-v3-turbo.bin.part models/ggml-large-v3-turbo.bin; }; } && docker run --rm --gpus all -v \"\$PWD:/workspace\" -w /workspace ${VK_DEVICE:+-e VK_DEVICE=$VK_DEVICE} $GPU_IMAGE /opt/vk/venv/bin/python device.py"
    return
  fi
  setup_worker_script | ssh "$GPU_HOST" "$(ssh_env) bash -s -- $GPU_DIR"
}

ssh_run_pending() {
  local pending="$1" out="$2" name
  name="$(basename "$out")"
  echo "generating on $GPU_HOST"
  mkdir -p "$out"
  rsync -a "$pending" "$GPU_HOST:$GPU_DIR/generated/${name}.pending.json"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh "$GPU_HOST" "$(ssh_env) cd $GPU_DIR && docker run --rm --gpus all -v \"\$PWD:/workspace\" -v explainer-hf-cache:/root/.cache/huggingface -w /workspace ${VK_DEVICE:+-e VK_DEVICE=$VK_DEVICE} $GPU_IMAGE ./run_pending.sh generated/${name}.pending.json generated/${name}" 2>&1 | grep --line-buffered -aE "^PROGRESS|Error|error:|warning:" | progress_bars || true
  else
    ssh "$GPU_HOST" "$(ssh_env) $GPU_DIR/run_pending.sh $GPU_DIR/generated/${name}.pending.json $GPU_DIR/generated/${name}" 2>&1 | grep --line-buffered -aE "^PROGRESS|Error|error:|warning:" | progress_bars || true
  fi
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${name}/" "$out/"
}

ssh_check() {
  local pending="$1" name out="$3"
  name="$(basename "$2")"
  rsync -a "$pending" "$GPU_HOST:$GPU_DIR/generated/${name}.pending.json"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh "$GPU_HOST" "$(ssh_env) cd $GPU_DIR && docker run --rm --gpus all -v \"\$PWD:/workspace\" -w /workspace $GPU_IMAGE ./check_pending.sh generated/${name}.pending.json generated/${name} generated/${name}_checked" | progress_bars
  else
    ssh "$GPU_HOST" "$(ssh_env) $GPU_DIR/check_pending.sh $GPU_DIR/generated/${name}.pending.json $GPU_DIR/generated/${name} $GPU_DIR/generated/${name}_checked" | progress_bars
  fi
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${name}_checked/" "$out/"
}

ssh_train() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "docker run -d --rm --name explainer_train_mine_$1 --gpus all -v \"\$PWD:/workspace\" -v explainer-hf-cache:/root/.cache/huggingface -e VK_TRAIN_FG=1 ${VK_DEVICE:+-e VK_DEVICE=$VK_DEVICE} -w /workspace $GPU_IMAGE ./train.sh $1 ${2:-300}"
  else
    ssh_remote "./train.sh $1 ${2:-300}"
  fi
}

ssh_status() {
  ssh_remote "PATH=\"\$PATH:/usr/lib/wsl/lib\" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader; \
    tail -c 3000 train_mine_$1.log 2>/dev/null | tr \"\r\" \"\n\" | grep -a \"update=\" | tail -1; \
    ls ckpts/mine_$1 2>/dev/null || echo \"no checkpoints yet\""
}

ssh_eval() {
  local version="$1"
  shift
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "docker run --rm --gpus all -v \"\$PWD:/workspace\" -v explainer-hf-cache:/root/.cache/huggingface -e VK_DATASET=mine_$version -e VK_REFS=${VK_REFS:-s02+s05} ${VK_DEVICE:+-e VK_DEVICE=$VK_DEVICE} -w /workspace $GPU_IMAGE bash -lc '/opt/vk/venv/bin/python export_trained.py $* && /opt/vk/venv/bin/python eval_ckpts.py ${*/#/trained_}'"
  else
    ssh_remote "VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python export_trained.py $* && VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python eval_ckpts.py ${*/#/trained_}"
  fi
}

ssh_fetch() {
  mkdir -p "$VK/generated/eval/mine_$1"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/eval/mine_$1/" "$VK/generated/eval/mine_$1/"
}

ssh_render() {
  local video="$1" scene="${2:-}" src="$REPO/.work/$1" dir
  [[ -d "$src" ]] || { echo "no such video: .work/$video" >&2; exit 1; }
  dir="${RENDER_DIR:-explainer-render}/$video-$(date +%Y%m%d-%H%M%S)-$$"
  trap "ssh $GPU_HOST 'rm -rf $dir' || true" EXIT
  echo "rendering on $GPU_HOST in a fresh folder, $dir (removed afterwards)"
  ssh "$GPU_HOST" "mkdir -p $dir/.work/$video $dir/output"
  rsync -a "$REPO"/{pyproject.toml,uv.lock,README.md} "$GPU_HOST:$dir/"
  rsync -a --exclude __pycache__ "$REPO/explainer/" "$GPU_HOST:$dir/explainer/"
  local skip=(--exclude /node_modules --exclude /out --exclude /media --exclude /sheets --exclude /draft.mp4 --exclude '/*.log' --exclude __pycache__ --exclude pending.json)
  [[ -f "$src/package.json" ]] && skip+=(--exclude /voice)
  rsync -a "${skip[@]}" "$src/" "$GPU_HOST:$dir/.work/$video/"
  mkdir -p "$REPO/output"
  local tty=()
  [[ -t 0 ]] && tty=(-t)
  if [[ -f "$src/package.json" ]]; then
    [[ -f "$src/public/timeline.json" ]] || { echo "no .work/$video/public/timeline.json: run make voiceover video=$video first" >&2; exit 1; }
    rsync -a "$REPO"/{package.json,tsconfig.json} "$GPU_HOST:$dir/"
    ssh "$GPU_HOST" "cat > $dir/render.sh" <<'REMOTE'
set -euo pipefail
[[ -s "$HOME/.nvm/nvm.sh" ]] && source "$HOME/.nvm/nvm.sh" > /dev/null
cd "${1/#\~/$HOME}"
command -v npx > /dev/null || { echo "Node.js 20.19+ is not installed on this host" >&2; exit 1; }
npm install --loglevel=error --no-audit --no-fund --prefer-offline || npm install --loglevel=error --no-audit --no-fund
npx remotion render ".work/$2/src/index.ts" Video "output/$2.mp4" --config=".work/$2/remotion.config.ts" --public-dir=".work/$2/public"
REMOTE
    ssh ${tty[@]+"${tty[@]}"} "$GPU_HOST" "bash $dir/render.sh $dir $video"
    rsync -a "$GPU_HOST:$dir/output/$video.mp4" "$REPO/output/"
  else
    [[ -n "$scene" ]] || { echo "no NarratedScene class found in .work/$video/$video.py" >&2; exit 1; }
    ssh "$GPU_HOST" "cat > $dir/render.sh" <<'REMOTE'
set -euo pipefail
command -v uv > /dev/null || { echo "uv is not installed on the GPU host: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
cd "${1/#\~/$HOME}"
command -v latex > /dev/null || { echo "LaTeX is not installed on this host (Ubuntu: sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm)" >&2; exit 1; }
pkg-config --exists pangocairo 2> /dev/null || { echo "Pango and Cairo headers are missing on this host; Manim builds its text library from source on Linux (Ubuntu: sudo apt install libpango1.0-dev libcairo2-dev pkg-config)" >&2; exit 1; }
uv sync --quiet
export PYTHONWARNINGS="ignore::SyntaxWarning" PYTHONDONTWRITEBYTECODE=1
cd ".work/$2"
uv run manim -r 1920,1080 --frame_rate 30 --media_dir media "$2.py" "$3"
if [[ -s voice/pending.json ]]; then echo "warning: some lines had no narration; run make narrate video=$2 first" >&2; fi
mv "media/videos/$2/1080p30/$3.mp4" "../../output/$2.mp4"
REMOTE
    ssh ${tty[@]+"${tty[@]}"} "$GPU_HOST" "$(ssh_env)${EXPLAINER_VOICE:+ export EXPLAINER_VOICE='$EXPLAINER_VOICE';}${EXPLAINER_PUBLISH_VOICE:+ export EXPLAINER_PUBLISH_VOICE='$EXPLAINER_PUBLISH_VOICE';} bash $dir/render.sh $dir $video $scene"
    rsync -a "$GPU_HOST:$dir/output/$video.mp4" "$REPO/output/"
  fi
  echo "video: output/$video.mp4"
}

local_info() {
  local extra=""
  [[ "$GPU_RUNTIME" == docker ]] && extra="; runtime: docker ($GPU_IMAGE)"
  echo "compute: local ($VK; device picked at run time: cuda, mps, then cpu$extra)"
}

local_setup() {
  local e f
  PATH="$PATH:/usr/lib/wsl/lib" nvidia-smi -L > /dev/null 2>&1 || { echo "COMPUTE=local found no NVIDIA GPU (nvidia-smi failed); install the NVIDIA driver, or use COMPUTE=ssh with GPU_HOST" >&2; exit 1; }
  mkdir -p "$VK/clips" "$VK/ckpts" "$VK/generated" "$VK/models" "$VK/train_data/Emilia_ZH_EN_pinyin"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    [[ "$(uname -s)" != "Darwin" ]] || { echo "Docker on macOS cannot reach Metal; use GPU_RUNTIME=native on macOS" >&2; exit 1; }
    command -v docker > /dev/null || { echo "docker is missing; install Docker (Linux) or Docker Desktop with WSL2 backend (Windows)" >&2; exit 1; }
    docker build -t "$GPU_IMAGE" -f "$REPO/gpu/Dockerfile" "$REPO"
    local vocab="$VK/train_data/Emilia_ZH_EN_pinyin/vocab.txt"
    [[ -f "$vocab" ]] || local_docker /opt/vk/venv/bin/python -c "from cached_path import cached_path; import shutil; shutil.copy(cached_path('hf://SWivid/F5-TTS/F5TTS_v1_Base/vocab.txt'), 'train_data/Emilia_ZH_EN_pinyin/vocab.txt')"
    local wm="$VK/models/ggml-large-v3-turbo.bin"
    if [[ ! -f "$wm" ]]; then
      echo "whisper model: downloading ggml-large-v3-turbo.bin (1.6 GB)"
      curl -fL --progress-bar -o "$wm.part" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
      mv "$wm.part" "$wm"
    fi
    local_docker /opt/vk/venv/bin/python device.py
    return
  fi
  cp "$REPO"/gpu/{pyproject.toml,uv.lock} "$VK/"
  ln -sfn "$REPO/explainer" "$VK/explainer"
  for d in "$REPO"/gpu/engines/*/; do
    e="$(basename "$d")"
    mkdir -p "$VK/engines/$e"
    cp "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$VK/engines/$e/"
    for f in "$VK"/engines/"$e"*.py; do
      [[ -f "$f" ]] && ln -sfn "../$(basename "$f")" "$VK/engines/$e/$(basename "$f")"
    done
  done
  setup_worker_script | bash -s -- "$VK"
}

local_run_pending() {
  local pending="$1" out="$2" name
  name="$(basename "$out")"
  echo "generating locally"
  mkdir -p "$out"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    cp "$pending" "$VK/generated/${name}.pending.json"
    local_docker ./run_pending.sh "generated/${name}.pending.json" "generated/${name}" 2>&1 | grep --line-buffered -aE "^PROGRESS|Error|error:|warning:" | progress_bars || true
    cp -a "$VK/generated/${name}/." "$out"/
    return
  fi
  "$VK/run_pending.sh" "$pending" "$out" 2>&1 | grep --line-buffered -aE "^PROGRESS|Error|error:|warning:" | progress_bars || true
}

local_check() {
  local pending="$1" raw="$2" out="$3" name checked="${2}_checked"
  name="$(basename "$raw")"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    cp "$pending" "$VK/generated/${name}.pending.json"
    local_docker ./check_pending.sh "generated/${name}.pending.json" "generated/${name}" "generated/${name}_checked" | progress_bars
    mkdir -p "$out"
    cp -a "$VK/generated/${name}_checked/." "$out"/
    rm -rf "$VK/generated/${name}_checked"
    return
  fi
  "$VK/check_pending.sh" "$pending" "$raw" "$checked" | progress_bars
  mkdir -p "$out"
  cp -a "$checked"/. "$out"/
  rm -rf "$checked"
}

local_train() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    docker run -d --rm --name "explainer_train_mine_$1" --gpus all \
      -v "$VK:/workspace" \
      -v "$REPO/explainer:/workspace/explainer:ro" \
      -v explainer-hf-cache:/root/.cache/huggingface \
      -e VK_TRAIN_FG=1 \
      ${VK_DEVICE:+-e VK_DEVICE="$VK_DEVICE"} \
      -w /workspace \
      "$GPU_IMAGE" ./train.sh "$1" "${2:-300}"
    return
  fi
  "$VK/train.sh" "$1" "${2:-300}"
}

local_status() {
  PATH="$PATH:/usr/lib/wsl/lib" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader 2>/dev/null || true
  tail -c 3000 "$VK/train_mine_$1.log" 2>/dev/null | tr "\r" "\n" | grep -a "update=" | tail -1 || true
  ls "$VK/ckpts/mine_$1" 2>/dev/null || echo "no checkpoints yet"
}

local_eval() {
  local version="$1"
  shift
  if [[ "$GPU_RUNTIME" == docker ]]; then
    local_docker bash -lc 'v="$1"; shift; VK_DATASET="mine_$v" VK_REFS="${VK_REFS:-s02+s05}" /opt/vk/venv/bin/python export_trained.py "$@" && VK_DATASET="mine_$v" VK_REFS="${VK_REFS:-s02+s05}" /opt/vk/venv/bin/python eval_ckpts.py "${@/#/trained_}"' _ "$version" "$@"
    return
  fi
  (cd "$VK" && VK_DATASET="mine_$version" VK_REFS="${VK_REFS:-s02+s05}" uv run python export_trained.py "$@" && VK_DATASET="mine_$version" VK_REFS="${VK_REFS:-s02+s05}" uv run python eval_ckpts.py "${@/#/trained_}")
}

local_fetch() {
  :
}

local_render() {
  echo "COMPUTE=local already renders locally; run: make render video=$1" >&2
  exit 1
}

none_info() {
  echo "compute: none (Kokoro runs locally; set COMPUTE or GPU_HOST in config.env for other engines and training)"
}

[[ $# -ge 1 ]] || usage
VERB="$1"
shift
case "$GPU_RUNTIME" in
  native | docker) ;;
  *)
    echo "unknown GPU_RUNTIME=$GPU_RUNTIME; expected native or docker" >&2
    exit 1 ;;
esac

case "$COMPUTE" in
  ssh)
    [[ -n "${GPU_HOST:-}" ]] || { echo "COMPUTE=ssh needs GPU_HOST in config.env (any SSH-reachable Linux machine with an NVIDIA GPU)" >&2; exit 1; } ;;
  local)
    if [[ "$VERB" != info && "$(uname -s)" != Linux ]]; then
      echo "COMPUTE=local needs Linux with an NVIDIA GPU (this is $(uname -s)); use COMPUTE=ssh with GPU_HOST instead" >&2
      exit 1
    fi ;;
  "")
    COMPUTE=none ;;
  kaggle)
    [[ "$VERB" == info ]] && { echo "compute: $COMPUTE (not supported yet)"; exit 0; }
    echo "COMPUTE=$COMPUTE is not supported yet; use COMPUTE=local or COMPUTE=ssh with GPU_HOST" >&2
    exit 1 ;;
  *)
    echo "unknown COMPUTE=$COMPUTE; expected local or ssh (kaggle is planned)" >&2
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
