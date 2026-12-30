#!/usr/bin/env bash
set -euo pipefail

PENDING="$(realpath "$1")"
OUT="$(realpath -m "$2")"
ATTEMPT="${3:-0}"
VK="$(cd "${VOICE_KIT:-$(dirname "$0")}" && pwd)"
export PATH="$HOME/.local/bin:$PATH"

run_py() {
  local env_dir="$1"
  shift
  if [[ -x "/opt/vk/venv/bin/python" ]]; then
    local py="/opt/vk/venv/bin/python"
    [[ "$env_dir" != "$VK" ]] && py="/opt/vk/engines/$(basename "$env_dir")/venv/bin/python"
    (cd "$env_dir" && "$py" "$@")
  else
    command -v uv > /dev/null || { echo "uv is not installed on the GPU host: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
    (cd "$env_dir" && uv run python "$@")
  fi
}

ENGINE="$(run_py "$VK" -c "import json,sys; print(json.load(open(sys.argv[1]))[0].get('engine', 'f5'))" "$PENDING")"

case "$ENGINE" in
  f5)         run_py "$VK" narrate.py "$PENDING" "$OUT" ;;
  kokoro)     run_py "$VK" engines/kokoro_gen.py "$PENDING" "$OUT" "$ATTEMPT" ;;
  chatterbox) run_py "$VK/engines/chatterbox" chatterbox_gen.py "$PENDING" "$OUT" ;;
  *)          echo "unknown engine: $ENGINE" >&2; exit 1 ;;
esac
