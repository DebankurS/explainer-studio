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
if [[ -f "$REPO/config.env" ]]; then
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    [[ -n "${!key:-}" ]] || export "$key=$value"
  done < "$REPO/config.env"
fi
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
    [[ -n "${GPU_HOST:-}" ]] || { echo "voice engine '$ENGINE' needs a GPU host: set GPU_HOST in config.env (or use EXPLAINER_VOICE=kokoro:af_heart)" >&2; exit 1; }
    echo "$COUNT lines to generate on $GPU_HOST ($ENGINE)"
    rsync -a "$PENDING" "$GPU_HOST:$GPU_DIR/generated/${NAME}_pending.json"
    ssh "$GPU_HOST" "$GPU_DIR/run_pending.sh $GPU_DIR/generated/${NAME}_pending.json $GPU_DIR/generated/${NAME}_raw" 2>&1 | grep -aE "^\[|Error|error:" || true
    rsync -a "$GPU_HOST:$GPU_DIR/generated/${NAME}_raw/" "$RAW/"
  fi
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
