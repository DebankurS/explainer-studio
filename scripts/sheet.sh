#!/usr/bin/env bash
set -euo pipefail

usage() { echo "usage: scripts/sheet.sh <video> [file.mp4] [every_seconds]" >&2; exit 1; }
NAME="${1:-}"; [[ -n "$NAME" ]] || usage
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$REPO/.work/$NAME"
RENDERS=()
for f in "$REPO/output/$NAME.mp4" "$REPO/output/$NAME".*.mp4; do [[ -f "$f" ]] && RENDERS+=("$f"); done
[[ -d "$BUILD" || ${#RENDERS[@]} -gt 0 ]] || { echo "no such video: neither .work/$NAME/ nor output/$NAME.mp4 exists" >&2; exit 1; }
FILE="${2:-}"
EVERY="${3:-5}"

if [[ -z "$FILE" ]]; then
  FILE="$({ [[ ${#RENDERS[@]} -gt 0 ]] && printf '%s\0' "${RENDERS[@]}"; [[ -d "$BUILD" ]] && find "$BUILD" -name '*.mp4' -not -path '*/partial_movie_files/*' -print0; } \
    | xargs -r -0 ls -t 2>/dev/null | head -1 || true)"
fi
[[ -n "$FILE" && -f "$FILE" ]] || { echo "no rendered video found in output/$NAME.mp4 or .work/$NAME/ (run make draft or make render first)" >&2; exit 1; }

if [[ -d "$BUILD" ]]; then OUT="$BUILD/sheets"; else OUT="${TMPDIR:-/tmp}"; OUT="${OUT%/}/explainer-sheets/$NAME"; fi
mkdir -p "$OUT"
rm -f "$OUT"/sheet_*.png
ffmpeg -v error -y -i "$FILE" -vf "fps=1/$EVERY,scale=640:-1,tile=3x3" "$OUT/sheet_%02d.png"

DURATION="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$FILE")"
SIZE="$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=s=x:p=0 "$FILE")"
AUDIO="$(ffprobe -v error -select_streams a -show_entries stream=codec_name -of csv=p=0 "$FILE" | head -1)"
echo "video:    ${FILE#"$REPO"/}"
printf 'duration: %.1fs, %s, audio: %s\n' "$DURATION" "$SIZE" "${AUDIO:-none}"
echo "sheets (one frame every ${EVERY}s, 9 per sheet, left to right, top to bottom):"
i=0
for f in "$OUT"/sheet_*.png; do
  printf '  %s  %ss-%ss\n' "${f#"$REPO"/}" "$((i * 9 * EVERY))" "$(((i + 1) * 9 * EVERY))"
  i=$((i + 1))
done
