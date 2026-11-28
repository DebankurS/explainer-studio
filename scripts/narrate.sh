#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<EOF
usage:
  scripts/narrate.sh <video>/<scene>.py <SceneClass>   Manim style: narration for a NarratedScene
  scripts/narrate.sh <video>/script.md [--publish]      any style: voiceover.wav + timeline.json + subtitles.srt
EOF
  exit 1
}

[[ $# -ge 1 ]] || usage
REPO="$(cd "$(dirname "$0")/.." && pwd)"
set -a; source "$REPO/config.env"; set +a
export PATH="/Library/TeX/texbin:$PATH"

TARGET="$1"
VIDEO_DIR="$(cd "$(dirname "$TARGET")" && pwd)"
NAME="$(basename "$VIDEO_DIR")"
PENDING="$VIDEO_DIR/voice/pending.json"
RAW="$REPO/voice_kit/generated/${NAME}_raw"
rm -f "$PENDING"

case "$TARGET" in
  *.py)
    SCENE_CLASS="${2:-}"; [[ -n "$SCENE_CLASS" ]] || usage
    (cd "$VIDEO_DIR" && uv run manim --dry_run --progress_bar none "$(basename "$TARGET")" "$SCENE_CLASS" > /dev/null)
    ;;
  *.md)
    PUBLISH=""; [[ "${2:-}" == "--publish" ]] && PUBLISH="--publish"
    uv run --project "$REPO" explainer collect "$TARGET" $PUBLISH
    ;;
  *) usage ;;
esac

if [[ -f "$PENDING" ]]; then
  echo "$(python3 -c "import json,sys; print(len(json.load(open(sys.argv[1]))))" "$PENDING") lines to generate on $GPU_HOST"
  rsync -a "$PENDING" "$GPU_HOST:$GPU_DIR/generated/${NAME}_pending.json"
  ssh "$GPU_HOST" "$GPU_DIR/run_pending.sh $GPU_DIR/generated/${NAME}_pending.json $GPU_DIR/generated/${NAME}_raw" | grep -aE "^\[|rror" || true
  mkdir -p "$RAW"
  rsync -a "$GPU_HOST:$GPU_DIR/generated/${NAME}_raw/" "$RAW/"
  (
    cd "$REPO/voice_kit"
    uv run python trim_leak.py "$PENDING" "$RAW" "$VIDEO_DIR/voice" > /dev/null
    FAILED="$(uv run python verify.py "$PENDING" "$VIDEO_DIR/voice" | tee /dev/stderr | tail -1)"
    if [[ "$FAILED" != "[]" ]]; then
      echo "verification failed for: $FAILED (reword those lines or regenerate them)" >&2
      exit 1
    fi
  )
  rm "$PENDING"
else
  echo "all narration already cached"
fi

case "$TARGET" in
  *.py)
    echo "render with:"
    echo "  cd $VIDEO_DIR && PATH=\"/Library/TeX/texbin:\$PATH\" uv run manim -r 1920,1080 --frame_rate 30 $(basename "$TARGET") $2"
    ;;
  *.md)
    uv run --project "$REPO" explainer assemble "$TARGET" $PUBLISH
    ;;
esac
