#!/usr/bin/env bash
set -euo pipefail

NAME="${1:-}"
[[ "$NAME" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "usage: scripts/cleanup.sh <video> [result] (a plain folder name under .work/, and its render, output/<video>.mp4 by default)" >&2; exit 1; }
REPO="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$REPO/.work"
DIR="$WORK/$NAME"
[[ -d "$DIR" && ! -L "$DIR" && ! -L "$WORK" ]] || { echo "no working folder .work/$NAME/ to remove" >&2; exit 1; }

if [[ -f "$DIR/script.md" && ! -f "$DIR/package.json" ]]; then
  RESULT="output/$NAME/voiceover.wav"
  SHOWN="output/$NAME/"
else
  RESULT="${2:-output/$NAME.mp4}"
  SHOWN="$RESULT"
fi
[[ -s "$REPO/$RESULT" ]] || { echo "kept .work/$NAME/: $RESULT is missing or empty" >&2; exit 1; }

rm -rf -- "$DIR" "$REPO/voice_kit/generated/${NAME}_raw"
rmdir "$WORK" 2> /dev/null || true
echo "removed .work/$NAME/ (sources, narration, drafts); the result is $SHOWN"
echo "add keep=1 to keep the working files for further changes"
