#!/usr/bin/env bash
set -uo pipefail

[[ $# -ge 1 ]] || { echo "usage: scripts/finish.sh <video>... (FORMAT=vertical, QUALITY=4k, WHERE=remote, FRESH=1, KEEP=1 from the environment)" >&2; exit 1; }
cd "$(dirname "$0")/.." || exit 1
uv run explainer format-args "$1" --format "${FORMAT:-landscape}" --quality "${QUALITY:-1080}" > /dev/null || exit 1
T0=$SECONDS
elapsed() { printf '%dm%02ds' $(((SECONDS - $1) / 60)) $(((SECONDS - $1) % 60)); }
failed=()
i=0
for n in "$@"; do
  i=$((i + 1))
  V0=$SECONDS
  work=".work/$n"
  log="$work/finish.log"
  tag="[$i/$#] $n"
  if [[ ! -d "$work" ]]; then
    if [[ -d "videos/$n" ]]; then
      echo "=== $tag: videos/$n is in the old layout; run make migrate first ==="
    else
      echo "=== $tag: no such video ($work/) ==="
    fi
    failed+=("$n")
    continue
  fi
  : > "$log"
  if [[ -f "$work/script.md" ]]; then step=voiceover; else step=narrate; fi
  if [[ -f "$work/package.json" ]]; then renders=1; else renders=""; fi
  echo
  echo "=== $tag: narration ==="
  warned=""
  [[ -f "$work/voice/delivery.json" ]] && warned=1
  if ! make "$step" video="$n" ${KEEP:+keep=1} ${FRESH:+fresh=1} 2>&1 | tee -a "$log"; then
    echo "=== $tag: NARRATION FAILED (log: $log) ==="
    failed+=("$n")
    continue
  fi
  if [[ "$step" == voiceover && -z "$renders" ]]; then
    echo "=== $tag: done in $(elapsed $V0), voice-over only (total $(elapsed $T0)) ==="
    continue
  fi
  keep="${KEEP:-}"
  if [[ -z "$keep" && ( -n "$warned" || -f "$work/voice/delivery.json" ) ]]; then
    keep=1
    echo "keeping $work/, because some lines may not sound right (listed when they were narrated); make render video=$n deletes it when you are happy"
  fi
  echo "=== $tag: narration done in $(elapsed $V0); rendering${WHERE:+ ($WHERE)} ==="
  if make render video="$n" ${FORMAT:+format=$FORMAT} ${QUALITY:+quality=$QUALITY} ${keep:+keep=1} ${WHERE:+where=$WHERE} 2>&1 | tee -a "$log"; then
    echo "=== $tag: done in $(elapsed $V0) (total $(elapsed $T0)) ==="
  else
    echo "=== $tag: RENDER FAILED (log: $log) ==="
    failed+=("$n")
  fi
done
echo
if [[ ${#failed[@]} -eq 0 ]]; then
  echo "all $# finished in $(elapsed $T0)"
else
  echo "${#failed[@]} of $# failed: ${failed[*]}"
  exit 1
fi
