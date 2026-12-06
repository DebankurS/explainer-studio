#!/usr/bin/env bash
set -uo pipefail

[[ $# -ge 1 ]] || { echo "usage: scripts/finish.sh <video>... (WHERE=remote, FRESH=1 from the environment)" >&2; exit 1; }
cd "$(dirname "$0")/.."
T0=$SECONDS
elapsed() { printf '%dm%02ds' $(((SECONDS - $1) / 60)) $(((SECONDS - $1) % 60)); }
failed=()
i=0
for n in "$@"; do
  i=$((i + 1))
  V0=$SECONDS
  log="build/$n/finish.log"
  tag="[$i/$#] $n"
  if [[ ! -d "videos/$n" ]]; then
    echo "=== $tag: no such video ==="
    failed+=("$n")
    continue
  fi
  mkdir -p "build/$n"
  : > "$log"
  if [[ -f "videos/$n/script.md" ]]; then step=voiceover; else step=narrate; fi
  echo
  echo "=== $tag: narration ==="
  if ! make "$step" video="$n" ${FRESH:+fresh=1} 2>&1 | tee -a "$log"; then
    echo "=== $tag: NARRATION FAILED (log: $log) ==="
    failed+=("$n")
    continue
  fi
  if [[ "$step" == voiceover && ! -f "videos/$n/package.json" ]]; then
    echo "=== $tag: done in $(elapsed $V0), voice-over only (total $(elapsed $T0)) ==="
    continue
  fi
  echo "=== $tag: narration done in $(elapsed $V0); rendering${WHERE:+ ($WHERE)} ==="
  if make render video="$n" ${WHERE:+where=$WHERE} 2>&1 | tee -a "$log"; then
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
