#!/usr/bin/env bash
set -euo pipefail

PENDING="$(realpath "$1")"
RAW="$(realpath "$2")"
OUT="$(realpath -m "$3")"
VK="$(cd "$(dirname "$0")" && pwd)"
export PATH="$VK/whisper.cpp/build/bin:$HOME/.local/bin:$PATH"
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

rm -rf "$OUT"
mkdir -p "$OUT"
cd "$VK"
run_py - "$PENDING" "$RAW" "$OUT" <<'PY'
import json, sys
from pathlib import Path
from explainer.words import transcribe_new
for i, n in transcribe_new(json.loads(Path(sys.argv[1]).read_text()), sys.argv[2], sys.argv[3]):
    print(f"PROGRESS transcribe {i} {n}", flush=True)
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
