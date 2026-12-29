#!/usr/bin/env bash
set -euo pipefail

source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/timings.sh"
VK="$REPO/voice_kit"

usage() {
  cat <<USAGE
usage: scripts/compute.sh <verb> [args]
  info                                 the backend in use (COMPUTE in config.env)
  setup                                install or update the engines where jobs run
  run-pending <pending.json> <out_dir> generate narration lines with a GPU engine
  made-by <pending.json>               print what the voices of those lines are made of there, as JSON
  check <pending.json> <raw_dir> <out_dir>  trim, time and verify generated lines with Whisper on the host
  train <version> [epochs]             start fine-tuning in the background
  status <version>                     GPU usage, latest update, saved checkpoints
  versions                             trained versions, the newest first
  eval <version> <ckpt>...             export and score checkpoints
  fetch <version>                      copy evaluation samples back
  compare <name> <voice>...            score voices on one scale, into voice_kit/generated/eval/<name>/
  render <video> <scene_class or ""> [format] [quality]
                                       render a narrated video on the host, copy the mp4 back to \$RENDER_OUT (default: output/)
USAGE
  exit 1
}

ssh_info() {
  local extra=""
  [[ "$GPU_RUNTIME" == docker ]] && extra="; runtime: docker ($GPU_IMAGE)"
  echo "compute: ssh ($GPU_HOST:$GPU_DIR); device picked there at run time (cuda, mps, then cpu)$extra"
}

repo_commit() {
  git -C "$REPO" describe --always --dirty --abbrev=40 --exclude '*' 2> /dev/null || echo unknown
}

local_docker() {
  docker run --rm --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$VK:/workspace" \
    -v "$REPO/explainer:/workspace/explainer:ro" \
    -v explainer-hf-cache:/cache/huggingface \
    -w /workspace \
    ${VK_DEVICE:+-e VK_DEVICE="$VK_DEVICE"} \
    ${VK_REFS:+-e VK_REFS="$VK_REFS"} \
    "$@"
}

ssh_docker() {
  echo "docker run --rm --gpus all --user \$(id -u):\$(id -g) -e HOME=/tmp -v \"\$PWD:/workspace\" -v explainer-hf-cache:/cache/huggingface -w /workspace${VK_DEVICE:+ -e VK_DEVICE=$VK_DEVICE}${VK_REFS:+ -e VK_REFS=$VK_REFS}"
}

docker_setup_script() {
  cat <<'SETUP'
set -euo pipefail
cd "${1/#\~/$HOME}"
IMAGE="$2"
command -v docker > /dev/null || { echo "docker is not installed on this machine: install Docker Engine and the NVIDIA Container Toolkit (Linux), or Docker Desktop with the WSL2 backend (Windows)" >&2; exit 1; }
mkdir -p clips ckpts generated models train_data/Emilia_ZH_EN_pinyin
docker build -t "$IMAGE" "$3"
run() { docker run --rm --gpus all --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/workspace" -v explainer-hf-cache:/cache/huggingface -w /workspace ${VK_DEVICE:+-e VK_DEVICE="$VK_DEVICE"} "$IMAGE" "$@"; }
run python downloads.py f5-vocab whisper kokoro kokoro-voices
run python device.py
SETUP
}

run_engine() {
  local log rc=0
  log="$(mktemp)"
  "$@" 2>&1 | tee "$log" | { grep --line-buffered -aE "^PROGRESS|Error|error:|warning:" || true; } | progress_bars || rc=$?
  if [[ $rc -ne 0 ]]; then
    echo "the narration engine failed (exit $rc); its last output:" >&2
    tail -n 20 "$log" >&2
    rm -f "$log"
    exit "$rc"
  fi
  rm -f "$log"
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
uv sync --quiet --locked
for e in engines/*/; do (cd "$e" && uv sync --quiet --locked); done
LIB="$(uv run python -c "from pathlib import Path; import sysconfig; print(Path(sysconfig.get_path('purelib')).parent)")"
[[ -e "$LIB/data" ]] || ln -s "$PWD/train_data" "$LIB/data"
[[ -e "$LIB/ckpts" ]] || ln -s "$PWD/ckpts" "$LIB/ckpts"
CUDA=OFF
for d in /usr/local/cuda/bin /usr/lib/wsl/lib; do [[ -d "$d" ]] && PATH="$PATH:$d"; done
command -v nvcc > /dev/null && CUDA=ON
WHISPER_CPP_REF=v1.9.6
WHISPER_CPP_COMMIT=96ec4d9823e9d0211944172da35f9f29134af990
BUILT=whisper.cpp/build/built-commit
if [[ ! -x whisper.cpp/build/bin/whisper-cli || "$(cat "$BUILT" 2> /dev/null)" != "$WHISPER_CPP_COMMIT" ]]; then
  command -v cmake > /dev/null || { echo "cmake is missing; install it (Ubuntu: sudo apt install cmake build-essential)" >&2; exit 1; }
  echo "whisper.cpp: getting $WHISPER_CPP_REF"
  [[ -d whisper.cpp/.git ]] || git init -q whisper.cpp
  git -C whisper.cpp fetch -q --depth 1 https://github.com/ggml-org/whisper.cpp "$WHISPER_CPP_COMMIT"
  git -C whisper.cpp checkout -q --detach "$WHISPER_CPP_COMMIT"
  LOG="$PWD/whisper-build.log"
  echo "whisper.cpp: building whisper-cli (CUDA $CUDA; about 10 minutes with CUDA), also logged to $LOG"
  if ! { cmake -S whisper.cpp -B whisper.cpp/build -DGGML_CUDA=$CUDA -DCMAKE_BUILD_TYPE=Release && cmake --build whisper.cpp/build -j --config Release --target whisper-cli; } 2>&1 | tee "$LOG"; then
    echo "whisper.cpp: build failed; full log in $LOG" >&2
    exit 1
  fi
  echo "$WHISPER_CPP_COMMIT" > "$BUILT"
  echo "whisper.cpp: built"
fi
uv run python downloads.py f5-vocab whisper kokoro kokoro-voices
uv run python device.py
SETUP
}

ssh_setup() {
  local engines=()
  for d in "$REPO"/gpu/engines/*/; do engines+=("$(basename "$d")"); done
  ssh "$GPU_HOST" "mkdir -p $GPU_DIR/clips $GPU_DIR/ckpts $GPU_DIR/generated $GPU_DIR/models $GPU_DIR/train_data/Emilia_ZH_EN_pinyin $(printf "$GPU_DIR/engines/%s " "${engines[@]}")"
  rsync -a "$VK"/{narrate.py,refs.py,device.py,take_check.py,export_trained.py,eval_ckpts.py,score_dir.py,compare_voices.py,voice_scale.py,usage.py,train.sh,run_pending.sh,check_pending.sh,process.py,clip_store.py,cut_clips.py,denoiser.py,script_text.py,trim_leak.py,verify.py,heldout.py,heldout.txt,downloads.py,training.py,f5_model.py,made_by.py} "$REPO"/gpu/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/"
  rsync -a --delete --exclude __pycache__ "$REPO/explainer/" "$GPU_HOST:$GPU_DIR/explainer/"
  rsync -a "$VK/engines/kokoro_gen.py" "$GPU_HOST:$GPU_DIR/engines/"
  for e in "${engines[@]}"; do
    rsync -a "$VK"/engines/"$e"*.py "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$GPU_HOST:$GPU_DIR/engines/$e/"
  done
  if [[ -f "$VK/clips/manifest.csv" ]]; then
    rsync -a --delete "$VK/clips/" "$GPU_HOST:$GPU_DIR/clips/"
  fi
  if [[ "$GPU_RUNTIME" == docker ]]; then
    rsync -a --delete --exclude .venv --exclude __pycache__ "$REPO/gpu/" "$GPU_HOST:$GPU_DIR/gpu/"
    docker_setup_script | ssh "$GPU_HOST" "$(ssh_env) bash -s -- $GPU_DIR $GPU_IMAGE gpu"
    return
  fi
  setup_worker_script | ssh "$GPU_HOST" "$(ssh_env) bash -s -- $GPU_DIR"
}

ssh_run_pending() {
  local pending="$1" out="$2" name
  name="$(basename "$out")"
  echo "generating on $GPU_HOST"
  mkdir -p "$out"
  local t
  t=$(now)
  rsync -a "$pending" "$GPU_HOST:$GPU_DIR/generated/${name}.pending.json"
  stage_done transfer "$t"
  t=$(now)
  if [[ "$GPU_RUNTIME" == docker ]]; then
    run_engine ssh_remote "rm -rf generated/${name} && $(ssh_docker) $GPU_IMAGE ./run_pending.sh generated/${name}.pending.json generated/${name}"
  else
    run_engine ssh "$GPU_HOST" "$(ssh_env) rm -rf $GPU_DIR/generated/${name} && $GPU_DIR/run_pending.sh $GPU_DIR/generated/${name}.pending.json $GPU_DIR/generated/${name}"
  fi
  stage_done generate "$t" "${TIMINGS_LINES:-}"
  t=$(now)
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${name}/" "$out/"
  stage_done transfer "$t"
}

ssh_made_by() {
  local run="uv run python"
  [[ "$GPU_RUNTIME" == docker ]] && run="$(ssh_docker) -i $GPU_IMAGE python"
  ssh -o ConnectTimeout=10 "$GPU_HOST" "$(ssh_env) cd $GPU_DIR || exit 3; [ -f made_by.py ] || exit 3; $run made_by.py" < "$1"
}

ssh_check() {
  local pending="$1" name out="$3"
  name="$(basename "$2")"
  local t
  t=$(now)
  rsync -a "$pending" "$GPU_HOST:$GPU_DIR/generated/${name}.pending.json"
  stage_done transfer "$t"
  t=$(now)
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "$(ssh_docker) $GPU_IMAGE ./check_pending.sh generated/${name}.pending.json generated/${name} generated/${name}_checked" | progress_bars
  else
    ssh "$GPU_HOST" "$(ssh_env) $GPU_DIR/check_pending.sh $GPU_DIR/generated/${name}.pending.json $GPU_DIR/generated/${name} $GPU_DIR/generated/${name}_checked" | progress_bars
  fi
  stage_done check "$t" "${TIMINGS_LINES:-}"
  t=$(now)
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${name}_checked/" "$out/"
  ssh "$GPU_HOST" "rm -rf $GPU_DIR/generated/${name} $GPU_DIR/generated/${name}_checked $GPU_DIR/generated/${name}.pending.json"
  stage_done transfer "$t"
}

ssh_train() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "$(ssh_docker) -d --name explainer_train_mine_$1 -e VK_TRAIN_FG=1 -e VK_COMMIT=$(repo_commit) $GPU_IMAGE ./train.sh $1 ${2:-300}"
    echo "training mine_$1 in container explainer_train_mine_$1 on $GPU_HOST (ssh $GPU_HOST docker logs -f explainer_train_mine_$1; docker stop explainer_train_mine_$1 to cancel)"
  else
    ssh_remote "VK_COMMIT=$(repo_commit) ./train.sh $1 ${2:-300}"
  fi
}

ssh_status() {
  ssh_remote "PATH=\"\$PATH:/usr/lib/wsl/lib\" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader; \
    tail -c 3000 train_mine_$1.log 2>/dev/null | tr \"\r\" \"\n\" | grep -a \"update=\" | tail -1; \
    ls ckpts/mine_$1 2>/dev/null || echo \"no checkpoints yet\""
}

versions_script() {
  cat <<'VERSIONS'
{
  ls -t | sed -n 's/^train_mine_\(.*\)\.log$/\1/p' | while read -r v; do [ ! -d "ckpts/mine_$v" ] || echo "$v"; done
  ls -t ckpts | sed -n 's/^mine_//p'
} 2> /dev/null
VERSIONS
}

ssh_versions() {
  ssh_remote "$(versions_script)"
}

ssh_eval() {
  local version="$1"
  shift
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "$(ssh_docker) -e VK_DATASET=mine_$version -e VK_REFS=${VK_REFS:-s02+s05} $GPU_IMAGE bash -c '/opt/vk/venv/bin/python export_trained.py $* && /opt/vk/venv/bin/python eval_ckpts.py ${*/#/trained_}'"
  else
    ssh_remote "VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python export_trained.py $* && VK_DATASET=mine_$version VK_REFS=${VK_REFS:-s02+s05} uv run python eval_ckpts.py ${*/#/trained_}"
  fi
}

ssh_fetch() {
  mkdir -p "$VK/generated/eval/mine_$1"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/eval/mine_$1/" "$VK/generated/eval/mine_$1/"
}

ssh_compare() {
  rsync -a "$REPO/explainer/pronunciations.json" "$GPU_HOST:$GPU_DIR/explainer/"
  if [[ "$GPU_RUNTIME" == docker ]]; then
    ssh_remote "$(ssh_docker) $GPU_IMAGE python compare_voices.py $*"
  else
    ssh_remote "uv run python compare_voices.py $*"
  fi
  mkdir -p "$VK/generated/eval/$1"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/eval/$1/" "$VK/generated/eval/$1/"
}

ssh_render() {
  local video="$1" scene="${2:-}" src="$REPO/.work/$1" dir args word name size fps media scale
  [[ -d "$src" ]] || { echo "no such video: .work/$video" >&2; exit 1; }
  args="$(cd "$REPO" && uv run explainer format-args "$video" --format "${3:-landscape}" --quality "${4:-1080}")" || exit 1
  for word in $args; do
    case "$word" in
      name=*) name="${word#*=}" ;;
      size=*) size="${word#*=}" ;;
      fps=*) fps="${word#*=}" ;;
      media=*) media="${word#*=}" ;;
      scale=*) scale="${word#*=}" ;;
    esac
  done
  dir="${RENDER_DIR:-explainer-render}/$video-$(date +%Y%m%d-%H%M%S)-$$"
  REMOTE_RENDER_DIR="$dir"
  trap 'ssh "$GPU_HOST" "[ ! -s $REMOTE_RENDER_DIR/group ] || kill -- -\$(cat $REMOTE_RENDER_DIR/group) 2> /dev/null; rm -rf $REMOTE_RENDER_DIR" || true' EXIT
  echo "rendering on $GPU_HOST in a fresh folder, $dir (removed afterwards)"
  local t
  t=$(now)
  ssh "$GPU_HOST" "mkdir -p $dir/.work/$video $dir/output"
  rsync -a "$REPO"/{pyproject.toml,uv.lock,README.md} "$GPU_HOST:$dir/"
  rsync -a --exclude __pycache__ "$REPO/explainer/" "$GPU_HOST:$dir/explainer/"
  local skip=(--exclude /node_modules --exclude /out --exclude /media --exclude /sheets --exclude /draft.mp4 --exclude /wrong-size.mp4 --exclude '/rendered-*' --exclude '/*.log' --exclude __pycache__ --exclude pending.json)
  [[ -f "$src/package.json" ]] && skip+=(--exclude /voice)
  rsync -a "${skip[@]}" "$src/" "$GPU_HOST:$dir/.work/$video/"
  local out="${RENDER_OUT:-$REPO/output}"
  mkdir -p "$out"
  local tty=()
  [[ -t 0 ]] && tty=(-t)
  if [[ -f "$src/package.json" ]]; then
    [[ -f "$src/public/timeline.json" ]] || { echo "no .work/$video/public/timeline.json: run explainer narrate $video first" >&2; exit 1; }
    rsync -a "$REPO"/{package.json,tsconfig.json} "$GPU_HOST:$dir/"
    ssh "$GPU_HOST" "cat > $dir/render.sh" <<'REMOTE'
set -euo pipefail
ps -o pgid= $$ | tr -d ' ' > "$(dirname "$0")/group"
[[ -s "$HOME/.nvm/nvm.sh" ]] && source "$HOME/.nvm/nvm.sh" > /dev/null
cd "${1/#\~/$HOME}"
command -v npx > /dev/null || { echo "Node.js 20.19+ is not installed on this host" >&2; exit 1; }
npm install --loglevel=error --no-audit --no-fund --prefer-offline || npm install --loglevel=error --no-audit --no-fund
npx remotion render ".work/$2/src/index.ts" Video "output/$3.mp4" --config=".work/$2/remotion.config.ts" --public-dir=".work/$2/public" --props="{\"format\":\"$4\"}" --scale="$5"
REMOTE
    stage_done upload "$t"
    t=$(now)
    ssh ${tty[@]+"${tty[@]}"} "$GPU_HOST" "bash $dir/render.sh $dir $video $name ${3:-landscape} $scale"
    stage_done render "$t"
    t=$(now)
    rsync -a "$GPU_HOST:$dir/output/$name.mp4" "$out/"
    stage_done download "$t"
  else
    [[ -n "$scene" ]] || { echo "no NarratedScene class found in .work/$video/$video.py" >&2; exit 1; }
    ssh "$GPU_HOST" "cat > $dir/render.sh" <<'REMOTE'
set -euo pipefail
ps -o pgid= $$ | tr -d ' ' > "$(dirname "$0")/group"
command -v uv > /dev/null || { echo "uv is not installed on the GPU host: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
cd "${1/#\~/$HOME}"
command -v latex > /dev/null || { echo "LaTeX is not installed on this host (Ubuntu: sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm)" >&2; exit 1; }
pkg-config --exists pangocairo 2> /dev/null || { echo "Pango and Cairo headers are missing on this host; Manim builds its text library from source on Linux (Ubuntu: sudo apt install libpango1.0-dev libcairo2-dev pkg-config)" >&2; exit 1; }
uv sync --quiet
export PYTHONWARNINGS="ignore::SyntaxWarning" PYTHONDONTWRITEBYTECODE=1
cd ".work/$2"
uv run manim -r "$5" --frame_rate "$6" --media_dir media "$2.py" "$3"
if [[ -s voice/pending.json ]]; then echo "warning: some lines had no narration; run explainer narrate $2 first" >&2; fi
mv "media/videos/$2/$7/$3.mp4" "../../output/$4.mp4"
REMOTE
    stage_done upload "$t"
    t=$(now)
    ssh ${tty[@]+"${tty[@]}"} "$GPU_HOST" "$(ssh_env)${EXPLAINER_VOICE:+ export EXPLAINER_VOICE='$EXPLAINER_VOICE';}${EXPLAINER_PUBLISH_VOICE:+ export EXPLAINER_PUBLISH_VOICE='$EXPLAINER_PUBLISH_VOICE';} bash $dir/render.sh $dir $video $scene $name $size $fps $media"
    stage_done render "$t"
    t=$(now)
    rsync -a "$GPU_HOST:$dir/output/$name.mp4" "$out/"
    stage_done download "$t"
  fi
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
  for d in "$REPO"/gpu/engines/*/; do
    e="$(basename "$d")"
    mkdir -p "$VK/engines/$e"
    for f in "$VK"/engines/"$e"*.py; do
      [[ -f "$f" ]] && ln -sfn "../$(basename "$f")" "$VK/engines/$e/$(basename "$f")"
    done
  done
  if [[ "$GPU_RUNTIME" == docker ]]; then
    [[ -L "$VK/explainer" ]] && rm "$VK/explainer"
    docker_setup_script | bash -s -- "$VK" "$GPU_IMAGE" "$REPO/gpu"
    return
  fi
  cp "$REPO"/gpu/{pyproject.toml,uv.lock} "$VK/"
  ln -sfn "$REPO/explainer" "$VK/explainer"
  for d in "$REPO"/gpu/engines/*/; do
    e="$(basename "$d")"
    cp "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$VK/engines/$e/"
  done
  setup_worker_script | bash -s -- "$VK"
}

local_run_pending() {
  local pending="$1" out="$2" name
  name="$(basename "$out")"
  echo "generating locally"
  mkdir -p "$out"
  local t
  t=$(now)
  if [[ "$GPU_RUNTIME" == docker ]]; then
    cp "$pending" "$VK/generated/${name}.pending.json"
    [[ "$(realpath -m "$out")" == "$(realpath -m "$VK/generated/${name}")" ]] || rm -rf "$VK/generated/${name}"
    run_engine local_docker "$GPU_IMAGE" ./run_pending.sh "generated/${name}.pending.json" "generated/${name}"
    rm -f "$VK/generated/${name}.pending.json"
    [[ "$(realpath -m "$out")" == "$(realpath -m "$VK/generated/${name}")" ]] || { cp -a "$VK/generated/${name}/." "$out"/ && rm -rf "$VK/generated/${name}"; }
  else
    run_engine "$VK/run_pending.sh" "$pending" "$out"
  fi
  stage_done generate "$t" "${TIMINGS_LINES:-}"
}

local_made_by() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    local_docker -i "$GPU_IMAGE" python made_by.py < "$1"
  else
    (cd "$VK" && uv run python made_by.py < "$1")
  fi
}

local_check() {
  local pending="$1" raw="$2" out="$3" name checked="${2}_checked"
  name="$(basename "$raw")"
  local t
  t=$(now)
  if [[ "$GPU_RUNTIME" == docker ]]; then
    cp "$pending" "$VK/generated/${name}.pending.json"
    local_docker "$GPU_IMAGE" ./check_pending.sh "generated/${name}.pending.json" "generated/${name}" "generated/${name}_checked" | progress_bars
    mkdir -p "$out"
    cp -a "$VK/generated/${name}_checked/." "$out"/
    rm -rf "$VK/generated/${name}_checked"
  else
    "$VK/check_pending.sh" "$pending" "$raw" "$checked" | progress_bars
    mkdir -p "$out"
    cp -a "$checked"/. "$out"/
    rm -rf "$checked"
  fi
  stage_done check "$t" "${TIMINGS_LINES:-}"
}

local_train() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    local_docker -d --name "explainer_train_mine_$1" -e VK_TRAIN_FG=1 -e VK_COMMIT="$(repo_commit)" "$GPU_IMAGE" ./train.sh "$1" "${2:-300}"
    echo "training mine_$1 in container explainer_train_mine_$1 (docker logs -f explainer_train_mine_$1; docker stop explainer_train_mine_$1 to cancel)"
    return
  fi
  VK_COMMIT="$(repo_commit)" "$VK/train.sh" "$1" "${2:-300}"
}

local_status() {
  PATH="$PATH:/usr/lib/wsl/lib" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader 2>/dev/null || true
  tail -c 3000 "$VK/train_mine_$1.log" 2>/dev/null | tr "\r" "\n" | grep -a "update=" | tail -1 || true
  ls "$VK/ckpts/mine_$1" 2>/dev/null || echo "no checkpoints yet"
}

local_versions() {
  (cd "$VK" && bash -c "$(versions_script)")
}

local_eval() {
  local version="$1"
  shift
  if [[ "$GPU_RUNTIME" == docker ]]; then
    local_docker "$GPU_IMAGE" bash -c 'v="$1"; shift; VK_DATASET="mine_$v" VK_REFS="${VK_REFS:-s02+s05}" /opt/vk/venv/bin/python export_trained.py "$@" && VK_DATASET="mine_$v" VK_REFS="${VK_REFS:-s02+s05}" /opt/vk/venv/bin/python eval_ckpts.py "${@/#/trained_}"' _ "$version" "$@"
    return
  fi
  (cd "$VK" && VK_DATASET="mine_$version" VK_REFS="${VK_REFS:-s02+s05}" uv run python export_trained.py "$@" && VK_DATASET="mine_$version" VK_REFS="${VK_REFS:-s02+s05}" uv run python eval_ckpts.py "${@/#/trained_}")
}

local_fetch() {
  :
}

local_compare() {
  if [[ "$GPU_RUNTIME" == docker ]]; then
    local_docker "$GPU_IMAGE" python compare_voices.py "$@"
  else
    (cd "$VK" && uv run python compare_voices.py "$@")
  fi
}

local_render() {
  echo "COMPUTE=local already renders locally; run: explainer render $1" >&2
  exit 1
}

KAGGLE_CLI_VERSION=2.2.5

kaggle_cmd() {
  uvx --from "kaggle==$KAGGLE_CLI_VERSION" --with six kaggle "$@"
}

kaggle_slugs() {
  local user version="${1:-}"
  user="$(uv run --project "$REPO" python "$VK/kaggle_job.py" user)"
  KAGGLE_DATASET="${KAGGLE_DATASET:-$user/explainer-voice-clips}"
  KAGGLE_KERNEL="${KAGGLE_KERNEL:-$user/explainer-train-mine-$version}"
  KAGGLE_RUNS="$VK/generated/kaggle/mine_$version.runs"
}

kaggle_run_dir() {
  echo "$VK/generated/kaggle/out_${1//\//_}"
}

kaggle_finished() {
  local dir
  dir="$(kaggle_run_dir "$1")"
  mkdir -p "$dir"
  kaggle_cmd kernels output "$1" -p "$dir" -o -q --file-pattern 'status\.json$' > /dev/null 2>&1 || return 1
  uv run --project "$REPO" python "$VK/kaggle_job.py" finished "$dir"
}

kaggle_info() {
  echo "compute: kaggle (training only, on a T4; uploads voice_kit/clips/ as a private Kaggle dataset; kaggle CLI $KAGGLE_CLI_VERSION)"
}

kaggle_setup() {
  kaggle_slugs
  local stage="$VK/generated/kaggle/dataset" status
  uv run --project "$REPO" python "$VK/kaggle_job.py" dataset "$VK/clips" "$stage" "$KAGGLE_DATASET"
  if kaggle_cmd datasets status "$KAGGLE_DATASET" > /dev/null 2>&1; then
    kaggle_cmd datasets version -p "$stage" -m "update voice clips" -r zip
  else
    kaggle_cmd datasets create -p "$stage" -r zip
  fi
  echo "waiting for Kaggle to process $KAGGLE_DATASET"
  for _ in $(seq 60); do
    status="$(kaggle_cmd datasets status "$KAGGLE_DATASET" 2>/dev/null || true)"
    [[ "$status" == *ready* ]] && { echo "dataset ready"; return; }
    sleep 10
  done
  echo "Kaggle hasn't finished processing $KAGGLE_DATASET after 10 minutes (status: ${status:-unknown}); run explainer voice train again later" >&2
  exit 1
}

kaggle_train() {
  local version="$1" epochs="${2:-300}" prev="" slug n=1 status
  kaggle_slugs "$version"
  mkdir -p "$(dirname "$KAGGLE_RUNS")"
  if [[ -s "$KAGGLE_RUNS" ]]; then
    prev="$(tail -1 "$KAGGLE_RUNS")"
    n=$(($(wc -l < "$KAGGLE_RUNS") + 1))
    status="$(kaggle_cmd kernels status "$prev" 2>&1 || true)"
    case "$status" in
      *RUNNING* | *QUEUED* | *running* | *queued*)
        echo "$prev is still running; check it with explainer voice status $version" >&2
        exit 1 ;;
    esac
    if kaggle_finished "$prev"; then
      echo "mine_$version already finished in $prev; use explainer voice eval, or pick a new version" >&2
      exit 1
    fi
    echo "resuming mine_$version from $prev"
  fi
  slug="$KAGGLE_KERNEL"
  ((n > 1)) && slug="$KAGGLE_KERNEL-r$n"
  local kdir="$VK/generated/kaggle/kernel_mine_$version"
  VK_COMMIT="$(repo_commit)" uv run --project "$REPO" python "$VK/kaggle_job.py" kernel "$kdir" "$slug" "$KAGGLE_DATASET" "$version" --epochs "$epochs" --resume "$prev"
  kaggle_cmd kernels push -p "$kdir" --accelerator NvidiaTeslaT4
  echo "$slug" >> "$KAGGLE_RUNS"
  echo "training mine_$version on Kaggle as $slug; check it with explainer voice status $version"
}

kaggle_status() {
  local run
  kaggle_slugs "$1"
  [[ -s "$KAGGLE_RUNS" ]] || { echo "no Kaggle runs for mine_$1 yet"; return; }
  while read -r run; do
    kaggle_cmd kernels status "$run"
  done < "$KAGGLE_RUNS"
}

kaggle_versions() {
  mkdir -p "$VK/generated/kaggle"
  ls -t "$VK/generated/kaggle" | sed -n 's/^mine_\(.*\)\.runs$/\1/p'
}

kaggle_fetch() {
  local version="$1" run dir
  local ckpts="$VK/ckpts/mine_$version" vocab="$VK/train_data/mine_${version}_pinyin"
  kaggle_slugs "$version"
  [[ -s "$KAGGLE_RUNS" ]] || { echo "no Kaggle runs for mine_$version yet" >&2; exit 1; }
  mkdir -p "$ckpts" "$vocab"
  while read -r run; do
    dir="$(kaggle_run_dir "$run")"
    if [[ ! -f "$dir/.fetched" ]]; then
      case "$(kaggle_cmd kernels status "$run" 2>&1 || true)" in
        *COMPLETE* | *complete* | *ERROR* | *error*) ;;
        *) echo "$run hasn't finished yet; skipping it"; continue ;;
      esac
      mkdir -p "$dir"
      kaggle_cmd kernels output "$run" -p "$dir" -o --file-pattern '(trained_[0-9]+\.pt|vocab\.txt|status\.json|run-[0-9TZ]+\.json)$'
      touch "$dir/.fetched"
    fi
    find "$dir" \( -name 'trained_*.pt' -o -name 'run-*.json' \) -exec cp -a {} "$ckpts"/ \;
    find "$dir" -path "*mine_${version}_pinyin/vocab.txt" -exec cp -a {} "$vocab"/ \;
  done < "$KAGGLE_RUNS"
  echo "checkpoints: $ckpts"
}

kaggle_eval() {
  local version="$1" missing=() u
  shift
  kaggle_fetch "$version"
  for u in "$@"; do
    [[ -f "$VK/ckpts/mine_$version/trained_$u.pt" ]] || missing+=("$u")
  done
  [[ ${#missing[@]} -eq 0 ]] || { echo "not downloaded from Kaggle: ${missing[*]} (have: $(ls "$VK/ckpts/mine_$version" | tr '\n' ' '))" >&2; exit 1; }
  echo "scoring locally with the gpu/ environment (device: cuda, then mps, then cpu; slow on the CPU)"
  (cd "$VK" && VK_DATASET="mine_$version" VK_REFS="${VK_REFS:-s02+s05}" uv run --project "$REPO/gpu" python eval_ckpts.py "${@/#/trained_}")
}

kaggle_compare() {
  echo "COMPUTE=kaggle is for training only; set GPU_HOST in config.env (or COMPUTE=local) to compare voices" >&2
  exit 1
}

kaggle_run_pending() {
  echo "COMPUTE=kaggle is for training only (Kaggle bans server farming); use kokoro locally or set GPU_HOST for narration" >&2
  exit 1
}

kaggle_check() {
  kaggle_run_pending
}

kaggle_render() {
  echo "COMPUTE=kaggle is for training only; run explainer render $1 without --remote" >&2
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
    ;;
  *)
    echo "unknown COMPUTE=$COMPUTE; expected local, ssh or kaggle" >&2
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
