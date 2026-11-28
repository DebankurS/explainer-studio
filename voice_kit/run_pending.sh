#!/usr/bin/env bash
set -euo pipefail

PENDING="$(realpath "$1")"
OUT="$(realpath -m "$2")"
VK="$(cd "$(dirname "$0")" && pwd)"
export PATH="$HOME/.local/bin:$PATH"

ENGINE="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[0].get('engine', 'f5'))" "$PENDING")"

case "$ENGINE" in
  f5)         cd "$VK" && uv run python narrate.py "$PENDING" "$OUT" ;;
  chatterbox) cd "$VK/engines/chatterbox" && uv run python chatterbox_gen.py "$PENDING" "$OUT" ;;
  *)          echo "unknown engine: $ENGINE" >&2; exit 1 ;;
esac
