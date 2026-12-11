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
source "$(dirname "$0")/timings.sh"
export PATH="/Library/TeX/texbin:$PATH"

TARGET="$1"
VIDEO_DIR="$(cd "$(dirname "$TARGET")" && pwd)"
NAME="$(basename "$VIDEO_DIR")"
BUILD="$REPO/.work/$NAME"
VOICE="$BUILD/voice"
PENDING="$VOICE/pending.json"
RAW="$REPO/voice_kit/generated/${NAME}_raw"
RETRIES="${NARRATE_RETRIES:-2}"
PUBLISH=""
[[ "$TARGET" == *.md && "${2:-}" == "--publish" ]] && PUBLISH="--publish"
finish() {
  local rc=$?
  rm -rf "$RAW"
  local compute=""
  [[ -z "${ENGINE:-}" || "$ENGINE" == kokoro ]] || compute="${COMPUTE:-none}"
  [[ -n "${NAMES_ONLY:-}" ]] || timings_end "$NAME" narrate "$rc" "${ENGINE:-}" "$compute"
}
trap finish EXIT
timings_begin
json() { uv run --project "$REPO" python -c "import json,sys; d=json.load(open(sys.argv[1])); print($1)" "$PENDING"; }

attempt=0
while :; do
  export TIMINGS_ATTEMPT=$attempt
  rm -f "$PENDING"
  t=$(now)
  case "$TARGET" in
    *.py)
      SCENE_CLASS="${2:-}"; [[ -n "$SCENE_CLASS" ]] || usage
      (cd "$VIDEO_DIR" && uv run manim --dry_run --progress_bar none --media_dir "$BUILD/media" "$(basename "$TARGET")" "$SCENE_CLASS" > /dev/null)
      ;;
    *.md) uv run --project "$REPO" explainer collect "$TARGET" $PUBLISH ;;
    *) usage ;;
  esac
  stage_done collect "$t"
  if [[ $attempt -eq 0 ]] && ! uv run --project "$REPO" explainer terms "$VOICE"; then
    rm -f "$PENDING"
    exit 1
  fi
  if [[ -n "${NAMES_ONLY:-}" ]]; then
    rm -f "$PENDING"
    echo "every name has a pronunciation entry; nothing was narrated"
    exit 0
  fi
  if [[ ! -f "$PENDING" ]]; then
    [[ $attempt -eq 0 ]] && echo "all narration already cached"
    break
  fi
  ENGINE="$(json "d[0]['engine']")"
  COUNT="$(json "len(d)")"
  export TIMINGS_LINES=$COUNT
  rm -rf "$RAW"
  mkdir -p "$RAW"
  if [[ "$ENGINE" == "kokoro" ]]; then
    echo "$COUNT lines to generate locally with Kokoro"
    t=$(now)
    uv run --project "$REPO" python -u "$REPO/voice_kit/engines/kokoro_gen.py" "$PENDING" "$RAW" | progress_bars
    stage_done generate "$t" "$COUNT"
    t=$(now)
    (cd "$REPO/voice_kit" && uv run --project "$REPO" python -u transcribe.py "$PENDING" "$RAW" "$VOICE" | progress_bars)
    stage_done transcribe "$t" "$COUNT"
    t=$(now)
    (cd "$REPO/voice_kit" && uv run --project "$REPO" python -u trim_leak.py "$PENDING" "$VOICE" | progress_bars)
    stage_done trim "$t" "$COUNT"
    t=$(now)
    FAILED="$(cd "$REPO/voice_kit" && uv run --project "$REPO" python -u verify.py "$PENDING" "$VOICE" | progress_bars | tee /dev/stderr | tail -1)"
    stage_done verify "$t" "$COUNT"
  else
    echo "$COUNT lines to generate with $ENGINE"
    "$REPO/scripts/compute.sh" run-pending "$PENDING" "$RAW"
    FAILED="$("$REPO/scripts/compute.sh" check "$PENDING" "$RAW" "$VOICE" | tee /dev/stderr | tail -1)"
  fi
  if [[ "$FAILED" == "[]" ]]; then
    rm "$PENDING"
    break
  fi
  if [[ "$ENGINE" == "kokoro" || $attempt -ge $RETRIES ]]; then
    reason="reword those lines"
    [[ "$ENGINE" == "kokoro" ]] || reason="still failing after $RETRIES new takes; reword those lines"
    uv run --project "$REPO" python -c "import json, sys, pathlib; [pathlib.Path(sys.argv[1], k + '.wav').unlink(missing_ok=True) for k in json.loads(sys.argv[2])]" "$VOICE" "$FAILED"
    echo "verification failed for: $FAILED ($reason); their audio was removed so the next run generates them again" >&2
    exit 1
  fi
  attempt=$((attempt + 1))
  echo "retrying the lines that failed with a new take (retry $attempt of $RETRIES)"
  uv run --project "$REPO" explainer retake-failed "$VOICE" "$PENDING" "$FAILED"
done
t=$(now)
uv run --project "$REPO" explainer level "$VOICE"
stage_done level "$t"
t=$(now)
uv run --project "$REPO" explainer words "$VOICE"
stage_done words "$t"

case "$TARGET" in
  *.py)
    echo "render with: make render video=$NAME (add where=remote to render on the GPU host)"
    ;;
  *.md)
    t=$(now)
    uv run --project "$REPO" explainer assemble "$TARGET" $PUBLISH
    stage_done assemble "$t"
    if [[ -f "$VIDEO_DIR/package.json" ]]; then
      mkdir -p "$BUILD/public/fonts"
      cp "$REPO"/explainer/fonts/*.{otf,ttf} "$BUILD/public/fonts/"
      echo "copied the bundled fonts into .work/$NAME/public/; next: make draft video=$NAME or make render video=$NAME"
    fi
    ;;
esac
