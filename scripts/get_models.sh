#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
FILES=(whisper kokoro kokoro-voices)
[[ "${1:-}" == "--voice-training" ]] && FILES+=(deep-filter)
uv run --project "$REPO" python "$REPO/voice_kit/downloads.py" "${FILES[@]}"
echo "models ready in voice_kit/models/"
