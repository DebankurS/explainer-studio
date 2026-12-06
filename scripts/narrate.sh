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
source "$(dirname "$0")/config.sh"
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
  ENGINE="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))[0]['engine'])" "$PENDING")"
  COUNT="$(python3 -c "import json,sys; print(len(json.load(open(sys.argv[1]))))" "$PENDING")"
  mkdir -p "$RAW"
  if [[ "$ENGINE" == "kokoro" ]]; then
    echo "$COUNT lines to generate locally with Kokoro"
    uv run --project "$REPO" python "$REPO/voice_kit/engines/kokoro_gen.py" "$PENDING" "$RAW"
  else
    echo "$COUNT lines to generate with $ENGINE"
    "$REPO/scripts/compute.sh" run-pending "$PENDING" "$RAW"
  fi
  if [[ "$ENGINE" == "kokoro" ]]; then
    FAILED="$(cd "$REPO/voice_kit" && { uv run python -u trim_leak.py "$PENDING" "$RAW" "$VIDEO_DIR/voice" | progress_bars >&2; } && uv run python -u verify.py "$PENDING" "$VIDEO_DIR/voice" | progress_bars | tee /dev/stderr | tail -1)"
  else
    FAILED="$("$REPO/scripts/compute.sh" check "$PENDING" "$RAW" "$VIDEO_DIR/voice" | tee /dev/stderr | tail -1)"
  fi
  if [[ "$FAILED" != "[]" ]]; then
    echo "verification failed for: $FAILED (reword those lines or regenerate them)" >&2
    exit 1
  fi
  rm "$PENDING"
else
  echo "all narration already cached"
fi
uv run --project "$REPO" explainer words "$VIDEO_DIR/voice"

case "$TARGET" in
  *.py)
    echo "render with:"
    echo "  cd $VIDEO_DIR && PATH=\"/Library/TeX/texbin:\$PATH\" uv run manim -r 1920,1080 --frame_rate 30 $(basename "$TARGET") $2"
    ;;
  *.md)
    uv run --project "$REPO" explainer assemble "$TARGET" $PUBLISH
    if [[ -f "$VIDEO_DIR/package.json" ]]; then
      mkdir -p "$VIDEO_DIR/public"
      cp "$VIDEO_DIR/out/voiceover.wav" "$VIDEO_DIR/out/timeline.json" "$VIDEO_DIR/out/captions.json" "$VIDEO_DIR/public/"
      echo "copied voiceover.wav, timeline.json, captions.json into public/"
    fi
    ;;
esac
