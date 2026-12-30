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
  narrate <video> <pending.json> <out_dir> [lane] [attempt]
                                       generate narration lines, then trim, time and verify them with Whisper there. The lane of the
                                       queue is gpu (the default) or cpu; Kokoro uses the attempt, from 0, to choose its speed.
                                       made_by.json beside pending.json says what the lines are made of
  made-by <pending.json>               print what the voices of those lines are made of there, as JSON
  train <version> [epochs]             start fine-tuning in the background
  status <version>                     GPU usage, latest update, saved checkpoints
  versions                             trained versions, the newest first
  eval <version> <ckpt>...             export and score checkpoints
  fetch <version>                      copy evaluation samples back
  compare <name> <voice>...            score voices on one scale, into voice_kit/generated/eval/<name>/
  render <video> [format] [quality]    render a narrated Remotion video on the host, copy the mp4 back to \$RENDER_OUT (default: output/)
  scene <what> <video> <out_dir> <scene_class> [manim options]
                                       run a Manim scene on the host, for a draft or a render, copy back what it made and its exit code
  remotion-draft <what> <video> <out_dir> [remotion options]
                                       draw a Remotion draft on the host, copy back the mp4 and the exit code
USAGE
  exit 1
}

with_setting() {
  if [[ "${EXPLAINER_REMOTE:-}" == yes ]]; then echo "$1"; else echo "$2"; fi
}

over_ssh() {
  [[ "$COMPUTE" == ssh ]]
}

in_docker() {
  [[ "$GPU_RUNTIME" == docker ]]
}

worker_info() {
  local runtime=""
  in_docker && runtime="; runtime: docker ($GPU_IMAGE)"
  if over_ssh; then
    echo "compute: ssh ($GPU_HOST:$GPU_DIR); device picked there at run time (cuda, mps, then cpu)$runtime"
  else
    echo "compute: local ($VK; device picked at run time: cuda, mps, then cpu$runtime)"
  fi
}

repo_commit() {
  git -C "$REPO" describe --always --dirty --abbrev=40 --exclude '*' 2> /dev/null || echo unknown
}

ssh_env() {
  echo "export PATH=\$HOME/.local/bin:\$PATH${VK_DEVICE:+ VK_DEVICE=$VK_DEVICE};"
}

on_worker() {
  local commands="$1"
  shift
  if over_ssh; then
    ssh "$@" "$GPU_HOST" "$(ssh_env) $commands"
  else
    bash -c "$commands"
  fi
}

quoted() {
  printf "'%s'" "$(sed "s/'/'\\\\''/g" <<< "$1")"
}

stay_in_touch() {
  local first="" parent state seconds=0
  exec 2> /dev/null
  while read -r parent state < <(ps -o ppid= -o stat= -p $$) && [[ "$state" != Z* && "$parent" == "${first:=$parent}" ]]; do
    if ((seconds++ % 15 == 0)); then echo || return 0; fi
    sleep 1
  done
}

run_in_turn() {
  local lane="$1" what="$2" job="$3" container="${4:-}" uses="${5:-}" background="${6:-}" queue="$JOB_FOLDER/worker_queue.py"
  if over_ssh; then
    on_worker "cat > $queue" < "$REPO/scripts/worker_queue.py" || return
  else
    queue="$(as_words "$REPO/scripts/worker_queue.py")"
  fi
  on_worker "command -v python3 > /dev/null || { echo 'error: Python 3 is not installed on the worker' >&2; exit 1; }; \
python3 $queue --lane $lane --what '$what' --folder $JOB_FOLDER${container:+ --container $container}${uses:+ --uses $uses}${background:+ --background} nice bash -c $(quoted "$job")" \
    -o ServerAliveInterval=15 -o ServerAliveCountMax=8 < <(stay_in_touch)
}

make_job_folder() {
  JOB="$(attempt_name "$1")"
  JOB_FOLDER="$WORKER_DIR/generated/$JOB"
  trap clean_up_job EXIT
  on_worker "mkdir -p $JOB_FOLDER"
}

clean_up_job() {
  rm -f "${NARRATION_LOG:-}"
  on_worker "rm -rf $JOB_FOLDER" 2> /dev/null || true
}

in_worker_folder() {
  on_worker "cd $WORKER_DIR && $1"
}

as_words() {
  if over_ssh; then
    printf '%s\n' "$*"
  elif [[ $# -gt 0 ]]; then
    printf '%q ' "$@" | sed 's/ $//'
  fi
}

docker_run() {
  local code="" gpus="\$(PATH=\$PATH:/usr/lib/wsl/lib nvidia-smi -L > /dev/null 2>&1 && echo --gpus all)"
  [[ -z "${NEEDS_A_GPU:-}" ]] || gpus="--gpus all"
  over_ssh || code=" -v $(as_words "$REPO/explainer:/workspace/explainer:ro")"
  echo "docker run --rm $gpus --user \$(id -u):\$(id -g) -e HOME=/tmp -v \"\$PWD:/workspace\"$code -v explainer-hf-cache:/cache/huggingface -w /workspace${VK_DEVICE:+ -e $(as_words "VK_DEVICE=$VK_DEVICE")}${VK_REFS:+ -e $(as_words "VK_REFS=$VK_REFS")}${*:+ $(as_words "$@")} $(as_words "$GPU_IMAGE")"
}

docker_run_in_lane() {
  local lane="$1"
  shift
  if [[ "$lane" == cpu ]]; then set -- --cpu-shares 256 "$@"; fi
  docker_run "$@"
}

python_on_worker() {
  if in_docker; then
    echo "$(docker_run "$@") python"
  else
    echo "uv run python"
  fi
}

docker_setup_script() {
  cat <<'SETUP'
set -euo pipefail
cd "${1/#\~/$HOME}"
IMAGE="$2"
NAME="$4"
command -v docker > /dev/null || { echo "docker is not installed on this machine: install Docker Engine and the NVIDIA Container Toolkit (Linux), or Docker Desktop with the WSL2 backend (Windows)" >&2; exit 1; }
mkdir -p clips ckpts generated models train_data/Emilia_ZH_EN_pinyin
PATH="$PATH:/usr/lib/wsl/lib"
GPUS=() CUDA=OFF ARCHITECTURES=""
if nvidia-smi -L > /dev/null 2>&1; then
  GPUS=(--gpus all) CUDA=ON
  ARCHITECTURES="$({ nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2> /dev/null || true; } | sed -nE 's/^ *([0-9]+)\.([0-9]) *$/\1\2-real/p' | sort -u | paste -sd ';' -)"
  [[ -n "$ARCHITECTURES" ]] || echo "warning: couldn't read the type of this machine's GPU, so Whisper isn't built for it and may be slow or fail" >&2
else
  echo "warning: this machine has no NVIDIA GPU that works (nvidia-smi failed), so Whisper is built for the CPU" >&2
fi
docker build --build-arg "CUDA=$CUDA" --build-arg "CUDA_ARCHITECTURES=$ARCHITECTURES" -t "$IMAGE" "$3"
run() { docker run --rm --name "$NAME" ${GPUS[@]+"${GPUS[@]}"} --user "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/workspace" -v explainer-hf-cache:/cache/huggingface -w /workspace ${VK_DEVICE:+-e VK_DEVICE="$VK_DEVICE"} "$IMAGE" "$@"; }
run python downloads.py f5-vocab whisper kokoro kokoro-voices
run python device.py
SETUP
}

GENERATED="NARRATION GENERATED"
PREPARED="DRAWING STARTS"

job_started() {
  [[ "$1" == "QUEUE started"* ]] || return 1
  if [[ "$1" == *waiting ]]; then
    stage_done wait "$t"
    t=$(now)
  fi
}

show_narration() {
  local log="$1" line generating=yes worth_showing='^PROGRESS|Error|error:|warning:' LC_ALL=C t
  t=$(now)
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ -z "$generating" ]]; then
      printf '%s\n' "$line"
    elif job_started "$line"; then
      continue
    elif [[ "$line" == "waiting on the worker: "* ]]; then
      printf '%s\n' "$line"
    elif [[ "$line" == "$GENERATED" ]]; then
      generating=""
      rm -f "$log"
      stage_done generate "$t" "${TIMINGS_LINES:-}"
      t=$(now)
    else
      printf '%s\n' "$line" >> "$log"
      if [[ "$line" =~ $worth_showing ]]; then printf '%s\n' "$line"; fi
    fi
  done
  [[ -n "$generating" ]] || stage_done check "$t" "${TIMINGS_LINES:-}"
}

show_job() {
  local stage="${1:-}" line t
  t=$(now)
  while IFS= read -r line || [[ -n "$line" ]]; do
    if job_started "$line"; then
      cat
      if [[ -n "$stage" ]]; then stage_done "$stage" "$t"; fi
      return
    fi
    printf '%s\n' "$line"
  done
}

show_drawing() {
  local line t
  t=$(now)
  while IFS= read -r line || [[ -n "$line" ]]; do
    if job_started "$line"; then
      continue
    elif [[ "$line" == "$PREPARED" ]]; then
      stage_done prepare "$t"
      t=$(now)
      cat
      stage_done draw "$t"
      return
    fi
    printf '%s\n' "$line"
  done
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

copy_to_worker() {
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
  if in_docker; then
    rsync -a --delete --exclude .venv --exclude __pycache__ "$REPO/gpu/" "$GPU_HOST:$GPU_DIR/gpu/"
  fi
}

check_for_a_gpu() {
  PATH="$PATH:/usr/lib/wsl/lib" nvidia-smi -L > /dev/null 2>&1 || { echo "COMPUTE=local found no NVIDIA GPU (nvidia-smi failed); install the NVIDIA driver, or use COMPUTE=ssh with GPU_HOST" >&2; exit 1; }
}

link_into_voice_kit() {
  local e f
  mkdir -p "$VK/clips" "$VK/ckpts" "$VK/generated" "$VK/models" "$VK/train_data/Emilia_ZH_EN_pinyin"
  for d in "$REPO"/gpu/engines/*/; do
    e="$(basename "$d")"
    mkdir -p "$VK/engines/$e"
    for f in "$VK"/engines/"$e"*.py; do
      [[ -f "$f" ]] && ln -sfn "../$(basename "$f")" "$VK/engines/$e/$(basename "$f")"
    done
  done
  if in_docker; then
    [[ ! -L "$VK/explainer" ]] || rm "$VK/explainer"
    return
  fi
  cp "$REPO"/gpu/{pyproject.toml,uv.lock} "$VK/"
  ln -sfn "$REPO/explainer" "$VK/explainer"
  for d in "$REPO"/gpu/engines/*/; do
    e="$(basename "$d")"
    cp "$REPO"/gpu/engines/"$e"/{pyproject.toml,uv.lock} "$VK/engines/$e/"
  done
}

copy_files() {
  if over_ssh; then copy_to_worker; else link_into_voice_kit; fi
  on_worker "touch $JOB_FOLDER/copied"
}

copy_in_turn() {
  local line t
  t=$(now)
  while IFS= read -r line || [[ -n "$line" ]]; do
    if job_started "$line"; then
      trap 'on_worker "rm -rf $JOB_FOLDER"' EXIT
      copy_files < /dev/null
      trap - EXIT
      cat
      return
    fi
    printf '%s\n' "$line"
  done
}

worker_setup() {
  local script=setup_worker_script words="$WORKER_DIR" container="" image_files=gpu
  over_ssh || check_for_a_gpu
  make_job_folder setup
  if in_docker; then
    over_ssh || image_files="$REPO/gpu"
    container="explainer_$JOB"
    script=docker_setup_script
    words+=" $(as_words "$GPU_IMAGE" "$image_files") $container"
  fi
  on_worker "cat > $JOB_FOLDER/setup.sh" < <("$script")
  run_in_turn cpu,gpu "setup of the worker" "until [ -e $JOB_FOLDER/copied ]; do [ -d $JOB_FOLDER ] || exit 1; sleep 1; done; bash $JOB_FOLDER/setup.sh $words" "$container" nothing 2>&1 | copy_in_turn
}

plain() {
  echo "${1//[^A-Za-z0-9_.-]/_}"
}

attempt_name() {
  echo "$(plain "$1")-$(date +%Y%m%d-%H%M%S)-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
}

ENGINE_CHANGED=75

same_engine() {
  local compare="import json, sys; before, now = (json.load(open(path)) for path in sys.argv[1:]); sys.exit($ENGINE_CHANGED * any(before.get(voice) != made_by for voice, made_by in now.items()))"
  echo "$1 made_by.py < $2/pending.json > $2/made_by_now.json && $1 -c $(quoted "$compare") $2/made_by.json $2/made_by_now.json"
}

narration_job() {
  local kit="$1" files="$2" scripts="$3" lane="$4" try="$5"
  echo "export VOICE_KIT=$kit && $scripts/run_pending.sh $files/pending.json $files/raw $try && echo && echo $GENERATED && \
$scripts/check_pending.sh $files/pending.json $files/raw $files/checked $lane"
}

unless_on_the_cpu() {
  if [[ "${VK_DEVICE:-}" == cpu ]]; then echo "$2"; else echo "$1"; fi
}

gpu_memory_for() {
  if [[ "${VK_DEVICE:-}" == cpu ]]; then
    echo whisper
  elif grep -Eq '"engine": *"chatterbox"' "$1"; then
    echo chatterbox
  else
    echo f5
  fi
}

worker_narrate() {
  local pending="$2" out="$3" lane="${4:-gpu}" try="${5:-0}" attempt job scripts made_by uses="" container="" rc=0 t
  if over_ssh; then echo "generating on $GPU_HOST"; else echo "generating locally"; fi
  mkdir -p "$out"
  made_by="$(dirname "$pending")/made_by.json"
  attempt="$(attempt_name "$1")"
  NARRATION_LOG="$(mktemp)"
  JOB_FOLDER="$WORKER_DIR/generated/$attempt"
  trap clean_up_job EXIT
  t=$(now)
  on_worker "mkdir $JOB_FOLDER && cat > $JOB_FOLDER/pending.json" < "$pending"
  if over_ssh; then
    rsync -a "$VK"/{run_pending.sh,check_pending.sh} "$made_by" "$GPU_HOST:$JOB_FOLDER/"
    stage_done transfer "$t"
  else
    cp "$made_by" "$VK/generated/$attempt/"
  fi
  if in_docker; then
    scripts=.
    if over_ssh; then scripts="generated/$attempt"; fi
    container="explainer_$attempt"
    job="cd $WORKER_DIR && $(docker_run_in_lane "$lane" --name "$container") nice bash -c $(quoted "$(same_engine /opt/vk/venv/bin/python "generated/$attempt") && $(narration_job . "generated/$attempt" "$scripts" "$lane" "$try")")"
  else
    scripts="$WORKER_DIR"
    if over_ssh; then scripts="$JOB_FOLDER"; fi
    job="(cd $WORKER_DIR && $(same_engine "uv run python" "generated/$attempt")) && $(narration_job "$WORKER_DIR" "$JOB_FOLDER" "$scripts" "$lane" "$try")"
  fi
  [[ "$lane" != gpu ]] || uses="$(gpu_memory_for "$pending")"
  run_in_turn "$lane" "narration of $(plain "$1")" "$job" "$container" "$uses" 2>&1 | show_narration "$NARRATION_LOG" | progress_bars || rc=$?
  if [[ $rc -eq $ENGINE_CHANGED ]]; then
    echo "the voice engine on the worker changed while this narration waited" >&2
    exit "$rc"
  elif [[ $rc -ne 0 ]]; then
    if [[ -f "$NARRATION_LOG" ]]; then
      echo "the narration on the worker failed (exit $rc); its last output:" >&2
      tail -n 20 "$NARRATION_LOG" >&2
    fi
    exit "$rc"
  fi
  if over_ssh; then
    t=$(now)
    rsync -a "$GPU_HOST:$JOB_FOLDER/checked/" "$out/"
    stage_done transfer "$t"
  else
    cp -a "$VK/generated/$attempt/checked/." "$out"/
  fi
}

worker_made_by() {
  on_worker "cd $WORKER_DIR || exit 3; [ -f made_by.py ] || exit 3; $(python_on_worker -i) made_by.py" -o ConnectTimeout=10 < "$1"
}

worker_train() {
  local train container="explainer_train_mine_$1" where="" logs="docker logs" uses
  train="./train.sh $(as_words "$1" "${2:-300}")"
  make_job_folder "train-$1"
  uses="$(unless_on_the_cpu training nothing)"
  if ! in_docker; then
    run_in_turn gpu "training of $(plain "$1")" "cd $WORKER_DIR && VK_COMMIT=$(repo_commit) $train" "" "$uses" background 2>&1 | show_job
    return
  fi
  run_in_turn gpu "training of $(plain "$1")" "cd $WORKER_DIR && $(NEEDS_A_GPU="$(unless_on_the_cpu yes "")" docker_run -d --name "$container" -e VK_TRAIN_FG=1 -e "VK_COMMIT=$(repo_commit)") $train && \
{ nohup docker wait $(as_words "$container") > /dev/null 2>&1 < /dev/null & }" "$(as_words "$container")" "$uses" background 2>&1 | show_job
  if over_ssh; then
    where=" on $GPU_HOST"
    logs="ssh $GPU_HOST docker logs"
  fi
  echo "training mine_$1 in container $container$where ($logs -f $container; docker stop $container to cancel)"
}

worker_status() {
  local errors=""
  over_ssh || errors=" 2>/dev/null"
  in_worker_folder "PATH=\"\$PATH:/usr/lib/wsl/lib\" nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader$errors; \
    tail -c 3000 $(as_words "train_mine_$1.log") 2>/dev/null | tr \"\r\" \"\n\" | grep -a \"update=\" | tail -1; \
    ls $(as_words "ckpts/mine_$1") 2>/dev/null || echo \"no checkpoints yet\""
}

versions_script() {
  cat <<'VERSIONS'
{
  ls -t | sed -n 's/^train_mine_\(.*\)\.log$/\1/p' | while read -r v; do [ ! -d "ckpts/mine_$v" ] || echo "$v"; done
  ls -t ckpts | sed -n 's/^mine_//p'
} 2> /dev/null
VERSIONS
}

worker_versions() {
  in_worker_folder "$(versions_script)"
}

worker_eval() {
  local version="$1" settings python script container=""
  shift
  make_job_folder "eval-$version"
  settings=("VK_DATASET=mine_$version" "VK_REFS=${VK_REFS:-s02+s05}")
  if in_docker; then
    python=/opt/vk/venv/bin/python
    script="$python export_trained.py $(as_words "$@") && $python eval_ckpts.py $(as_words "${@/#/trained_}")"
    container="explainer_$JOB"
    script="$(docker_run --name "$container" -e "${settings[0]}" -e "${settings[1]}") bash -c $(quoted "$script")"
  else
    python="$(as_words "${settings[@]}") uv run python"
    script="$python export_trained.py $(as_words "$@") && $python eval_ckpts.py $(as_words "${@/#/trained_}")"
  fi
  run_in_turn gpu "scoring of $(plain "$version")" "cd $WORKER_DIR && $script" "$container" "$(unless_on_the_cpu f5 nothing)" 2>&1 | show_job
}

fetch_scores() {
  over_ssh || return 0
  mkdir -p "$VK/generated/eval/$1"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/eval/$1/" "$VK/generated/eval/$1/"
}

worker_fetch() {
  fetch_scores "mine_$1"
}

worker_compare() {
  local names="" container=""
  make_job_folder compare
  if over_ssh; then
    on_worker "cat > $JOB_FOLDER/pronunciations.json" < "$REPO/explainer/pronunciations.json"
    names="cp $JOB_FOLDER/pronunciations.json $WORKER_DIR/explainer/ && "
  fi
  if in_docker; then container="explainer_$JOB"; fi
  run_in_turn gpu "comparison of $(($# - 1)) voices" "${names}cd $WORKER_DIR && $(python_on_worker ${container:+--name "$container"}) compare_voices.py $(as_words "$@")" "$container" "$(unless_on_the_cpu chatterbox whisper)" 2>&1 | show_job
  fetch_scores "$1"
}

new_job_folder() {
  JOB_FOLDER="${RENDER_DIR:-explainer-render}/$1-$(date +%Y%m%d-%H%M%S)-$$"
  trap clean_up_job EXIT
}

copy_video() {
  local video="$1" src="$REPO/.work/$1"
  local skip=(--exclude /node_modules --exclude /out --exclude /media --exclude /sheets --exclude /draft.mp4 --exclude /wrong-size.mp4 --exclude '/rendered-*' --exclude '/*.log' --exclude __pycache__ --exclude pending.json)
  shift
  [[ -f "$src/package.json" ]] && skip+=(--exclude /voice)
  ssh "$GPU_HOST" "mkdir -p $JOB_FOLDER/.work/$video $JOB_FOLDER/output"
  rsync -a "$REPO"/{pyproject.toml,uv.lock,README.md} "$GPU_HOST:$JOB_FOLDER/"
  rsync -a --exclude __pycache__ "$REPO/explainer/" "$GPU_HOST:$JOB_FOLDER/explainer/"
  rsync -a "${skip[@]}" "$@" "$src/" "$GPU_HOST:$JOB_FOLDER/.work/$video/"
}

copy_remotion_packages() {
  rsync -a "$REPO"/{package.json,tsconfig.json} "$GPU_HOST:$JOB_FOLDER/"
}

prepare_remotion_script() {
  cat <<'REMOTE'
set -euo pipefail
[[ -s "$HOME/.nvm/nvm.sh" ]] && source "$HOME/.nvm/nvm.sh" > /dev/null
cd "${1/#\~/$HOME}"
command -v npx > /dev/null || { echo "Node.js 20.19+ is not installed on this host" >&2; exit 1; }
npm install --loglevel=error --no-audit --no-fund --prefer-offline || npm install --loglevel=error --no-audit --no-fund
REMOTE
}

prepare_manim_script() {
  cat <<'REMOTE'
set -euo pipefail
command -v uv > /dev/null || { echo "uv is not installed on the GPU host: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
cd "${1/#\~/$HOME}"
command -v latex > /dev/null || { echo "LaTeX is not installed on this host (Ubuntu: sudo apt install texlive-latex-extra texlive-fonts-recommended texlive-science dvisvgm)" >&2; exit 1; }
pkg-config --exists pangocairo 2> /dev/null || { echo "Pango and Cairo headers are missing on this host; Manim builds its text library from source on Linux (Ubuntu: sudo apt install libpango1.0-dev libcairo2-dev pkg-config)" >&2; exit 1; }
uv sync --quiet
export PYTHONWARNINGS="ignore::SyntaxWarning" PYTHONDONTWRITEBYTECODE=1
REMOTE
}

worker_render() {
  over_ssh || { echo "COMPUTE=local already renders locally; run: $(with_setting "EXPLAINER_REMOTE=no " "")explainer render $1" >&2; exit 1; }
  local video="$1" src="$REPO/.work/$1" out="${RENDER_OUT:-$REPO/output}" dir args word name scale t
  [[ -d "$src" ]] || { echo "no such video: .work/$video" >&2; exit 1; }
  [[ -f "$src/package.json" ]] || { echo ".work/$video isn't a Remotion video; run: explainer render $video$(with_setting "" " --remote")" >&2; exit 1; }
  [[ -f "$src/public/timeline.json" ]] || { echo "no .work/$video/public/timeline.json: run explainer narrate $video first" >&2; exit 1; }
  args="$(cd "$REPO" && uv run explainer format-args "$video" --format "${2:-landscape}" --quality "${3:-1080}")" || exit 1
  for word in $args; do
    case "$word" in
      name=*) name="${word#*=}" ;;
      scale=*) scale="${word#*=}" ;;
    esac
  done
  new_job_folder "$video"
  dir="$JOB_FOLDER"
  echo "rendering on $GPU_HOST in a fresh folder, $dir (removed afterwards)"
  t=$(now)
  copy_video "$video"
  mkdir -p "$out"
  copy_remotion_packages
  {
    prepare_remotion_script
    cat <<'REMOTE'
npx remotion render ".work/$2/src/index.ts" Video "output/$3.mp4" --config=".work/$2/remotion.config.ts" --public-dir=".work/$2/public" --props="{\"format\":\"$4\"}" --scale="$5"
REMOTE
  } | ssh "$GPU_HOST" "cat > $dir/render.sh"
  stage_done upload "$t"
  run_in_turn cpu "render of $(plain "$video")" "bash $dir/render.sh $dir $video $name ${2:-landscape} $scale" 2>&1 | show_job render
  t=$(now)
  rsync -a "$GPU_HOST:$dir/output/$name.mp4" "$out/"
  stage_done download "$t"
}

SCENE_SETTINGS=(EXPLAINER_VOICE EXPLAINER_PUBLISH_VOICE EXPLAINER_VIDEO_VOICE EXPLAINER_DRAFT_LINES EXPLAINER_FINAL_RENDER)

start_drawing() {
  over_ssh || { echo "with COMPUTE=local the GPU worker is this computer; run the command $(with_setting "with EXPLAINER_REMOTE=no in front of it" "without --remote")" >&2; exit 1; }
  [[ -d "$REPO/.work/$2" ]] || { echo "no such video: .work/$2" >&2; exit 1; }
  new_job_folder "$2"
  echo "$1 of $2: on $GPU_HOST in a fresh folder, $JOB_FOLDER (removed afterwards)"
}

draw_and_copy_back() {
  local what="$1" video="$2" out="$3" job="" name word rc=0 copied=0 t
  shift 3
  for name in "${SCENE_SETTINGS[@]}"; do
    [[ -z "${!name:-}" ]] || job+="export $name=$(quoted "${!name}"); "
  done
  job+="bash $JOB_FOLDER/draw.sh $JOB_FOLDER $video"
  for word in "$@"; do job+=" $(quoted "$word")"; done
  run_in_turn cpu "$what of $(plain "$video")" "$job" 2>&1 | show_drawing || rc=$?
  [[ $rc -ne 255 ]] || exit "$rc"
  t=$(now)
  mkdir -p "$out"
  rsync -a "$GPU_HOST:$JOB_FOLDER/output/" "$out/" || copied=$?
  stage_done download "$t"
  [[ $rc -eq 0 ]] || exit "$rc"
  exit "$copied"
}

worker_scene() {
  local t
  t=$(now)
  start_drawing "$1" "$2"
  copy_video "$2" --exclude /timeline.json --exclude /chapters.json
  {
    prepare_manim_script
    echo "echo '$PREPARED'"
    cat <<'REMOTE'
output="$PWD/output" video="$2" scene="$3" code=0
shift 3
export EXPLAINER_LINES_REPORT="$output/lines.json"
cd ".work/$video"
uv run manim "$@" --media_dir media "$video.py" "$scene" || code=$?
for file in timeline.json chapters.json "media/videos/$video"/*/"$scene.mp4"; do
  if [[ -f "$file" ]]; then
    mkdir -p "$output/made/$(dirname "$file")"
    mv "$file" "$output/made/$file"
  fi
done
echo "$code" > "$output/exit_code"
exit "$code"
REMOTE
  } | ssh "$GPU_HOST" "cat > $JOB_FOLDER/draw.sh"
  stage_done upload "$t"
  draw_and_copy_back "$@"
}

worker_remotion_draft() {
  local t
  t=$(now)
  start_drawing "$1" "$2"
  copy_video "$2"
  copy_remotion_packages
  {
    prepare_remotion_script
    echo "echo '$PREPARED'"
    cat <<'REMOTE'
video="$2" code=0
shift 2
mkdir -p output/made
npx remotion render ".work/$video/src/index.ts" Video output/made/draft.mp4 --config=".work/$video/remotion.config.ts" --public-dir=".work/$video/public" "$@" || code=$?
echo "$code" > output/exit_code
exit "$code"
REMOTE
  } | ssh "$GPU_HOST" "cat > $JOB_FOLDER/draw.sh"
  stage_done upload "$t"
  draw_and_copy_back "$@"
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

kaggle_narrate() {
  echo "COMPUTE=kaggle is for training only (Kaggle bans server farming); use kokoro locally or set GPU_HOST for narration" >&2
  exit 1
}

kaggle_render() {
  echo "COMPUTE=kaggle is for training only; run $(with_setting "EXPLAINER_REMOTE=no explainer render $1" "explainer render $1 without --remote")" >&2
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
    WORKER_DIR="$GPU_DIR"
    [[ -n "${GPU_HOST:-}" ]] || { echo "COMPUTE=ssh needs GPU_HOST in config.env (any SSH-reachable Linux machine with an NVIDIA GPU)" >&2; exit 1; } ;;
  local)
    WORKER_DIR="$(printf %q "$VK")"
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

case "$COMPUTE" in
  ssh | local) FN="worker_${VERB//-/_}" ;;
  *) FN="${COMPUTE}_${VERB//-/_}" ;;
esac
if ! declare -F "$FN" > /dev/null; then
  if [[ "$COMPUTE" == none ]]; then
    hint=""
    [[ "$VERB" == narrate ]] && hint=" (for narration without one, use EXPLAINER_VOICE=kokoro:af_heart)"
    echo "no compute backend for '$VERB': set GPU_HOST in config.env$hint" >&2
  else
    usage
  fi
  exit 1
fi
"$FN" "$@"
