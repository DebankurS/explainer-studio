#!/usr/bin/env bash
set -euo pipefail

NAME="${1:?usage: scripts/new_video.sh <name> <manim|remotion|voiceover>}"
STYLE="${2:-}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$REPO/.work/$NAME"

[[ "$NAME" =~ ^[a-z][a-z0-9_]*$ ]] || { echo "name must be lowercase letters, digits and underscores" >&2; exit 1; }
[[ -e "$DIR" ]] && { echo ".work/$NAME already exists" >&2; exit 1; }
[[ -e "$REPO/videos/$NAME" ]] && { echo "videos/$NAME already exists in the old layout: run make migrate" >&2; exit 1; }
if [[ -z "$STYLE" ]]; then
  if [[ ! -t 0 ]]; then
    echo "choose a style: make new name=$NAME style=manim|remotion|voiceover" >&2
    exit 1
  fi
  echo "Which style?"
  echo "  1) manim      animations timed to narration (math, ML, algorithms, anything you can draw)"
  echo "  2) remotion   React scenes timed to narration (kinetic text, UI and product demos, charts)"
  echo "  3) voiceover  narration track + timeline + subtitles for visuals made elsewhere"
  read -r -p "Choose 1-3: " n
  case "$n" in
    1 | manim) STYLE=manim ;;
    2 | remotion) STYLE=remotion ;;
    3 | voiceover) STYLE=voiceover ;;
    *) echo "invalid choice" >&2; exit 1 ;;
  esac
fi
mkdir -p "$DIR"

case "$STYLE" in
  manim)
    CLASS="$(uv run --project "$REPO" python -c "import sys; print(''.join(w.capitalize() for w in sys.argv[1].split('_')))" "$NAME")Explained"
    sed -e "s/SceneName/$CLASS/" -e "s/TITLE/$NAME/" "$REPO/templates/manim/scene.py" > "$DIR/$NAME.py"
    echo "created .work/$NAME/$NAME.py ($CLASS)"
    echo "next:"
    echo "  make draft video=$NAME              # quick silent preview"
    echo "  make narrate video=$NAME            # generate + verify narration"
    echo "  make render video=$NAME             # final 1080p in output/$NAME.mp4, then .work/$NAME/ is deleted (keep=1 keeps it)"
    ;;
  voiceover)
    sed -e "s/TITLE/$NAME/" "$REPO/templates/voiceover/script.md" > "$DIR/script.md"
    echo "created .work/$NAME/script.md"
    echo "next:"
    echo "  make voiceover video=$NAME          # voiceover.wav + timeline.json + subtitles.srt in output/$NAME/, then .work/$NAME/ is deleted (keep=1 keeps it)"
    ;;
  remotion)
    command -v npm > /dev/null || { rmdir "$DIR"; rmdir "$REPO/.work" 2> /dev/null || true; echo "the remotion style needs Node.js 20.19+ (npm)" >&2; exit 1; }
    cp -R "$REPO/templates/remotion/." "$DIR/"
    sed -i.bak "s/NAME/$NAME/g" "$DIR/package.json" && rm "$DIR/package.json.bak"
    sed -e "s/TITLE/$NAME/" "$REPO/templates/voiceover/script.md" > "$DIR/script.md"
    mkdir -p "$DIR/public/fonts"
    cp "$REPO"/explainer/fonts/*.{otf,ttf} "$DIR/public/fonts/"
    (cd "$REPO" && npm install --no-fund --no-audit --loglevel=error)
    echo "created .work/$NAME (Remotion project + script.md; packages in the shared node_modules/)"
    echo "next:"
    echo "  make voiceover video=$NAME          # narration + timeline in .work/$NAME/public/"
    echo "  make studio video=$NAME             # live preview"
    echo "  make draft video=$NAME              # quick low-res render"
    echo "  make render video=$NAME             # final 1080p in output/$NAME.mp4, then .work/$NAME/ is deleted (keep=1 keeps it)"
    ;;
  *)
    rmdir "$DIR"; rmdir "$REPO/.work" 2> /dev/null || true; echo "style must be manim, voiceover or remotion" >&2; exit 1 ;;
esac
