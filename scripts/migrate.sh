#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
TRASH="${TRASH:-$HOME/.Trash}"
shopt -s nullglob dotglob

names=("$@")
if [[ ${#names[@]} -eq 0 ]]; then
  for d in videos/*/ build/*/; do
    n="$(basename "$d")"
    [[ " ${names[*]-} " == *" $n "* ]] || names+=("$n")
  done
fi
[[ ${#names[@]} -gt 0 ]] || { echo "no videos in videos/ or build/; nothing to migrate"; exit 0; }

moved=0
skipped=0
remotion=0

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

tidy() {
  local dir="$1"
  [[ -d "$dir" ]] || return 0
  rm -f "$dir/.DS_Store"
  rmdir "$dir" 2> /dev/null && echo "  removed the empty $dir/" || true
}

for n in "${names[@]}"; do
  d="videos/$n"
  b="build/$n"
  w=".work/$n"
  if [[ ! "$n" =~ ^[A-Za-z0-9_-]+$ ]]; then
    echo "$n: not a plain video name; move it by hand" >&2
    continue
  fi
  if [[ ! -d "$d" && ! -d "$b" ]]; then
    echo "$n: no such video ($d or $b)" >&2
    continue
  fi
  echo "$n:"
  before=$((moved + skipped))
  if [[ -f "$d/package.json" ]]; then
    remotion=$((remotion + 1))
    move "$d/out/$n.mp4" "output/$n.mp4"
    [[ -d "$d/node_modules" ]] && discard "$d/node_modules"
  elif [[ -f "$d/script.md" ]]; then
    move "$d/out" "output/$n"
  else
    scene="$(sed -n 's/^class \([A-Za-z0-9_]*\)(NarratedScene).*/\1/p' "$d/$n.py" 2> /dev/null | head -1)"
    if [[ -n "$scene" ]]; then
      for media in "$d/media" "$b/media"; do
        move "$media/videos/$n/1080p30/$scene.mp4" "output/$n.mp4"
      done
    fi
  fi
  if [[ -d "$d/__pycache__" ]]; then
    rm -rf "$d/__pycache__"
    echo "  removed $d/__pycache__ (Python bytecode)"
  fi
  for src in "$d" "$b"; do
    [[ -d "$src" ]] || continue
    for entry in "$src"/*; do
      [[ "$(basename "$entry")" == .DS_Store ]] && continue
      move "$entry" "$w/$(basename "$entry")"
    done
  done
  tidy "$d"
  tidy "$b"
  [[ $before -ne $((moved + skipped)) ]] || echo "  nothing to move"
done
tidy videos
tidy build

stale_lock=""
[[ -f package-lock.json ]] && grep -q '"videos/' package-lock.json && stale_lock=1
if [[ $remotion -gt 0 || -n "$stale_lock" ]]; then
  [[ -z "$stale_lock" ]] || discard package-lock.json
  echo "installing the shared node_modules/ for the Remotion videos in .work/"
  npm install --no-fund --no-audit --loglevel=error
  if [[ ! -x node_modules/.bin/remotion ]]; then
    echo "the shared node_modules/ has no Remotion; run npm install in the repo root and check its output" >&2
    exit 1
  fi
fi

echo "migrated ${#names[@]} video(s) into .work/: $moved moved, $skipped skipped; no narration was regenerated"
[[ $skipped -eq 0 ]] || echo "skipped items are still in videos/<name>/ or build/<name>/; nothing was overwritten"
echo "check one: make narrate video=<name> (or make voiceover video=<name> keep=1) should say all narration is already cached"
