#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
TRASH="${TRASH:-$HOME/.Trash}"

names=("$@")
if [[ ${#names[@]} -eq 0 ]]; then
  for d in videos/*/; do
    [[ -d "$d" ]] && names+=("$(basename "$d")")
  done
fi
[[ ${#names[@]} -gt 0 ]] || { echo "no videos in videos/; nothing to migrate"; exit 0; }

moved=0
skipped=0
remotion=()

move() {
  local src="$1" dest="$2"
  [[ -e "$src" ]] || return 0
  if [[ -e "$dest" ]]; then
    echo "  skipped $src: $dest already exists (merge them by hand)"
    skipped=$((skipped + 1))
    return 0
  fi
  mkdir -p "$(dirname "$dest")"
  mv "$src" "$dest"
  echo "  moved $src -> $dest"
  moved=$((moved + 1))
}

discard() {
  local path="$1"
  if [[ -d "$TRASH" ]]; then
    mv "$path" "$TRASH/$(echo "$path" | tr / _)-$(date +%Y%m%d-%H%M%S)"
    echo "  moved $path to the Trash"
  else
    rm -rf "$path"
    echo "  removed $path"
  fi
}

for n in "${names[@]}"; do
  d="videos/$n"
  b="build/$n"
  if [[ ! -d "$d" ]]; then
    echo "$n: no such video ($d)" >&2
    continue
  fi
  echo "$n:"
  before=$((moved + skipped))
  move "$d/voice" "$b/voice"
  move "$d/media" "$b/media"
  if [[ -f "$d/package.json" ]]; then
    remotion+=("$n")
    move "$d/out/$n.mp4" "output/$n.mp4"
    if [[ -d "$d/public" ]]; then
      extra="$(find "$d/public" -mindepth 1 -maxdepth 1 -not -name fonts -not -name voiceover.wav -not -name timeline.json -not -name captions.json -not -name subtitles.srt -not -name .DS_Store -exec basename {} \; | paste -sd ' ' -)"
      [[ -n "$extra" ]] && echo "  note: public/ also holds $extra; it now lives in $b/public/. To keep your own assets with the source, move them into src/ and import them"
    fi
    move "$d/public" "$b/public"
    move "$d/out" "$b/out"
    move "$d/package-lock.json" "$b/package-lock.json"
  elif [[ -f "$d/script.md" ]]; then
    move "$d/out" "output/$n"
  else
    scene="$(sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' "$d/$n.py" 2> /dev/null | head -1)"
    [[ -n "$scene" ]] && move "$b/media/videos/$n/1080p30/$scene.mp4" "output/$n.mp4"
    move "$d/out" "$b/out"
  fi
  for log in "$d"/*.log; do
    [[ -f "$log" ]] && move "$log" "$b/$(basename "$log")"
  done
  if [[ -d "$d/__pycache__" ]]; then
    rm -rf "$d/__pycache__"
    echo "  removed $d/__pycache__ (Python bytecode)"
    before=-1
  fi
  [[ $before -ne $((moved + skipped)) ]] || echo "  already in the new layout"
done

with_modules=()
for n in ${remotion[@]+"${remotion[@]}"}; do
  [[ -d "videos/$n/node_modules" ]] && with_modules+=("$n")
done
if [[ ${#remotion[@]} -gt 0 ]]; then
  for n in ${with_modules[@]+"${with_modules[@]}"}; do discard "videos/$n/node_modules"; done
  if [[ -f package-lock.json ]] && grep -q '"videos/[^"]*/node_modules/' package-lock.json; then
    discard package-lock.json
  fi
  echo "installing the shared node_modules/ for ${#remotion[@]} Remotion video(s)"
  npm install --no-fund --no-audit --loglevel=error
  if [[ ! -x node_modules/.bin/remotion ]]; then
    echo "the shared node_modules/ has no Remotion; run npm install in the repo root and check its output" >&2
    exit 1
  fi
fi

echo "migrated ${#names[@]} video(s): $moved moved, $skipped skipped; no narration was regenerated"
[[ $skipped -eq 0 ]] || echo "skipped items are still in videos/<name>/; nothing was overwritten"
echo "check one: make narrate video=<name> (or make voiceover) should say all narration is already cached"
