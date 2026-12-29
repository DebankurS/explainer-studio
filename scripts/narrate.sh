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
STAGED="$RAW/checked"
DELIVERY="$VOICE/delivery.json"
UNFINISHED="$VOICE/delivery.unfinished.json"
RETRIES="${NARRATE_RETRIES:-2}"
PUBLISH=""
[[ "$TARGET" == *.md && "${2:-}" == "--publish" ]] && PUBLISH="--publish"
finish() {
  local rc=$?
  if [[ -z "${NAMES_ONLY:-}" && -f "$DELIVERY" ]]; then
    uv run --project "$REPO" explainer keep-right-words "$VOICE" > /dev/null || true
    uv run --project "$REPO" explainer delivery-report "$VOICE" $PUBLISH || true
    [[ $rc -eq 0 ]] || mv "$DELIVERY" "$UNFINISHED"
  fi
  rm -rf "$RAW" "$VOICE/made_by.json"
  local compute=""
  [[ -z "${ENGINE:-}" || "$ENGINE" == kokoro ]] || compute="${COMPUTE:-none}"
  [[ -n "${NAMES_ONLY:-}" ]] || timings_end "$NAME" narrate "$rc" "${ENGINE:-}" "$compute"
}
trap finish EXIT
timings_begin
json() { uv run --project "$REPO" python -c "import json,sys; d=json.load(open(sys.argv[1])); print($1)" "$PENDING"; }

if [[ -z "${NAMES_ONLY:-}" ]]; then
  rm -f "$DELIVERY"
  [[ ! -f "$UNFINISHED" ]] || mv "$UNFINISHED" "$DELIVERY"
fi
takes_from_gpu() {
  "$REPO/scripts/compute.sh" run-pending "$PENDING" "$RAW" &&
    FAILED="$("$REPO/scripts/compute.sh" check "$PENDING" "$RAW" "$STAGED" | tee /dev/stderr | tail -1)"
}
FAILED=""
attempt=0
while :; do
  export TIMINGS_ATTEMPT=$attempt
  rm -f "$PENDING"
  [[ $attempt -gt 0 ]] || export EXPLAINER_QUEUE_ALL=1
  t=$(now)
  case "$TARGET" in
    *.py)
      SCENE_CLASS="${2:-}"; [[ -n "$SCENE_CLASS" ]] || usage
      (cd "$VIDEO_DIR" && uv run manim --dry_run --progress_bar none --media_dir "$BUILD/media" "$(basename "$TARGET")" "$SCENE_CLASS" > /dev/null)
      ;;
    *.md) uv run --project "$REPO" explainer collect "$TARGET" $PUBLISH ;;
    *) usage ;;
  esac
  unset EXPLAINER_QUEUE_ALL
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
  if [[ $attempt -eq 0 && -f "$PENDING" && -f "$DELIVERY" ]]; then
    uv run --project "$REPO" explainer keep-current-notes "$VOICE" "$PENDING"
  fi
  if [[ $attempt -eq 0 && -f "$PENDING" ]]; then
    t=$(now)
    (cd "$REPO/voice_kit" && uv run --project "$REPO" python changed.py "$PENDING" "$VOICE" "$COMPUTE") || { rm -f "$PENDING"; exit 1; }
    stage_done compare "$t"
  fi
  if [[ ! -f "$PENDING" ]]; then
    [[ $attempt -eq 0 ]] && echo "all narration already cached"
    break
  fi
  ENGINE="$(json "d[0]['engine']")"
  COUNT="$(json "len(d)")"
  export TIMINGS_LINES=$COUNT
  rm -rf "$RAW"
  mkdir -p "$STAGED"
  if [[ "$ENGINE" == "kokoro" ]]; then
    echo "$COUNT lines to generate locally with Kokoro"
    t=$(now)
    uv run --project "$REPO" python -u "$REPO/voice_kit/engines/kokoro_gen.py" "$PENDING" "$RAW" "$attempt" | progress_bars
    stage_done generate "$t" "$COUNT"
    t=$(now)
    (cd "$REPO/voice_kit" && uv run --project "$REPO" python -u transcribe.py "$PENDING" "$RAW" "$STAGED" | progress_bars)
    stage_done transcribe "$t" "$COUNT"
    t=$(now)
    (cd "$REPO/voice_kit" && uv run --project "$REPO" python -u trim_leak.py "$PENDING" "$STAGED" | progress_bars)
    stage_done trim "$t" "$COUNT"
    t=$(now)
    FAILED="$(cd "$REPO/voice_kit" && uv run --project "$REPO" python -u verify.py "$PENDING" "$STAGED" | progress_bars | tee /dev/stderr | tail -1)"
    stage_done verify "$t" "$COUNT"
  else
    echo "$COUNT lines to generate with $ENGINE"
    still_wrong="$FAILED"
    if ! takes_from_gpu; then
      [[ "$still_wrong" == "[]" ]] || exit 1
      echo "couldn't make the new takes, so the ones with the right words are kept" >&2
      uv run --project "$REPO" explainer keep-right-words "$VOICE" > /dev/null
      rm -f "$PENDING"
      break
    fi
  fi
  RETAKE="$(cd "$REPO/voice_kit" && uv run --project "$REPO" python accept.py "$PENDING" "$STAGED" "$VOICE" "$FAILED")"
  if [[ $attempt -ge $RETRIES ]]; then
    RETAKE="[]"
    FAILED="$(uv run --project "$REPO" explainer keep-right-words "$VOICE" "$PENDING" "$FAILED")"
  fi
  if [[ "$FAILED" == "[]" && "$RETAKE" == "[]" ]]; then
    rm "$PENDING"
    break
  fi
  if [[ $attempt -ge $RETRIES ]]; then
    tried=""
    [[ $attempt -gt 0 ]] && tried=" after $((attempt + 1)) tries"
    echo "some lines still don't match the script$tried. Each one is shown above with the words that differ." >&2
    echo "What to do: reword those lines and narrate again. If only a name differs and you are sure the voice says it right, you can add it to explainer/pronunciations.json instead; names listed there are checked less strictly in every video." >&2
    echo "The audio of those lines was not saved. The other lines are done and will be reused." >&2
    exit 1
  fi
  attempt=$((attempt + 1))
  if [[ "$ENGINE" == "kokoro" ]]; then
    echo "trying the lines that failed again at a slightly different speed (try $attempt of $RETRIES)"
  else
    echo "trying the lines that failed or may not sound right again with a new take (try $attempt of $RETRIES)"
    uv run --project "$REPO" explainer retake-failed "$VOICE" "$PENDING" "$FAILED" "$RETAKE"
  fi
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
