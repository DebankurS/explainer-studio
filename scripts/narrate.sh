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
RETRIES="${NARRATE_RETRIES:-2}"
PUBLISH=""
[[ "$TARGET" == *.md && "${2:-}" == "--publish" ]] && PUBLISH="--publish"
json() { uv run --project "$REPO" python -c "import json,sys; d=json.load(open(sys.argv[1])); print($1)" "$PENDING"; }

attempt=0
while :; do
  rm -f "$PENDING"
  case "$TARGET" in
    *.py)
      SCENE_CLASS="${2:-}"; [[ -n "$SCENE_CLASS" ]] || usage
      (cd "$VIDEO_DIR" && uv run manim --dry_run --progress_bar none "$(basename "$TARGET")" "$SCENE_CLASS" > /dev/null)
      ;;
    *.md) uv run --project "$REPO" explainer collect "$TARGET" $PUBLISH ;;
    *) usage ;;
  esac
  if [[ ! -f "$PENDING" ]]; then
    [[ $attempt -eq 0 ]] && echo "all narration already cached"
    break
  fi
  ENGINE="$(json "d[0]['engine']")"
  COUNT="$(json "len(d)")"
  mkdir -p "$RAW"
  if [[ "$ENGINE" == "kokoro" ]]; then
    echo "$COUNT lines to generate locally with Kokoro"
    uv run --project "$REPO" python "$REPO/voice_kit/engines/kokoro_gen.py" "$PENDING" "$RAW"
    FAILED="$(cd "$REPO/voice_kit" && { uv run python -u trim_leak.py "$PENDING" "$RAW" "$VIDEO_DIR/voice" | progress_bars >&2; } && uv run python -u verify.py "$PENDING" "$VIDEO_DIR/voice" | progress_bars | tee /dev/stderr | tail -1)"
  else
    echo "$COUNT lines to generate with $ENGINE"
    "$REPO/scripts/compute.sh" run-pending "$PENDING" "$RAW"
    FAILED="$("$REPO/scripts/compute.sh" check "$PENDING" "$RAW" "$VIDEO_DIR/voice" | tee /dev/stderr | tail -1)"
  fi
  if [[ "$FAILED" == "[]" ]]; then
    rm "$PENDING"
    break
  fi
  if [[ "$ENGINE" == "kokoro" || $attempt -ge $RETRIES ]]; then
    reason="reword those lines"
    [[ "$ENGINE" == "kokoro" ]] || reason="still failing after $RETRIES new takes; reword those lines"
    uv run --project "$REPO" python -c "import json, sys, pathlib; [pathlib.Path(sys.argv[1], k + '.wav').unlink(missing_ok=True) for k in json.loads(sys.argv[2])]" "$VIDEO_DIR/voice" "$FAILED"
    echo "verification failed for: $FAILED ($reason); their audio was removed so the next run generates them again" >&2
    exit 1
  fi
  attempt=$((attempt + 1))
  echo "retrying the lines that failed with a new take (retry $attempt of $RETRIES)"
  uv run --project "$REPO" explainer retake-failed "$VIDEO_DIR/voice" "$PENDING" "$FAILED"
done
uv run --project "$REPO" explainer terms "$VIDEO_DIR/voice"
uv run --project "$REPO" explainer level "$VIDEO_DIR/voice"
uv run --project "$REPO" explainer words "$VIDEO_DIR/voice"

case "$TARGET" in
  *.py)
    echo "render with: make render video=$NAME (add where=remote to render on the GPU host)"
    ;;
  *.md)
    uv run --project "$REPO" explainer assemble "$TARGET" $PUBLISH
    if [[ -f "$VIDEO_DIR/package.json" ]]; then
      mkdir -p "$VIDEO_DIR/public/fonts"
      cp "$REPO"/explainer/fonts/*.{otf,ttf} "$VIDEO_DIR/public/fonts/"
      cp "$VIDEO_DIR/out/voiceover.wav" "$VIDEO_DIR/out/timeline.json" "$VIDEO_DIR/out/captions.json" "$VIDEO_DIR/public/"
      echo "copied voiceover.wav, timeline.json, captions.json and the bundled fonts into public/"
    fi
    ;;
esac
