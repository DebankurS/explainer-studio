#!/usr/bin/env bash
set -euo pipefail

PENDING="$(realpath "$1")"
RAW="$(realpath "$2")"
OUT="$(realpath -m "$3")"
LANE="${4:-gpu}"
VK="$(cd "${VOICE_KIT:-$(dirname "$0")}" && pwd)"
export PATH="$HOME/.local/bin:$PATH:/usr/lib/wsl/lib"
[[ -d /opt/vk/venv ]] || export PATH="$VK/whisper.cpp/build/bin:$PATH"
export EXPLAINER_WHISPER_MODEL="$VK/models/ggml-large-v3-turbo.bin"
export PYTHONUNBUFFERED=1
exec 2>&1

run_py() {
  if [[ -x "/opt/vk/venv/bin/python" ]]; then
    /opt/vk/venv/bin/python "$@"
  else
    command -v uv > /dev/null || { echo "uv is not installed on the GPU host: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
    uv run python "$@"
  fi
}

gpu_has_room() {
  nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits 2> /dev/null |
    awk -v needed=3072 '$1 + 0 < needed { full = 1 } END { exit full || !NR }'
}

if [[ "$LANE" == cpu ]] && ! gpu_has_room; then
  echo "Whisper checks these lines on the worker's CPU, which is slower, because its GPU may not have 3 GB of free memory"
  export CUDA_VISIBLE_DEVICES=""
fi

rm -rf "$OUT"
mkdir -p "$OUT"
cd "$VK"
run_py - "$PENDING" "$RAW" "$OUT" <<'PY'
import json, sys
from pathlib import Path
from explainer.words import transcribe_new
transcribe_new(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2], sys.argv[3], lambda i, n: print(f"PROGRESS transcribe {i} {n}", flush=True))
PY
run_py trim_leak.py "$PENDING" "$OUT"
run_py - "$PENDING" "$OUT" <<'PY'
import json, sys
from pathlib import Path
import soundfile as sf
from explainer.words import ensure_words
items = json.loads(Path(sys.argv[1]).read_text())
for i, item in enumerate(items, 1):
    wav = Path(sys.argv[2]) / f"{item['key']}.wav"
    ensure_words(wav, item.get("line", item["text"]), sf.info(str(wav)).duration)
    print(f"PROGRESS timings {i} {len(items)}", flush=True)
PY
run_py verify.py "$PENDING" "$OUT"
