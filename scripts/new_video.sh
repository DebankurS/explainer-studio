#!/usr/bin/env bash
set -euo pipefail

NAME="${1:?usage: scripts/new_video.sh <name> [manim|voiceover]}"
STYLE="${2:-manim}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$REPO/videos/$NAME"

[[ "$NAME" =~ ^[a-z][a-z0-9_]*$ ]] || { echo "name must be lowercase letters, digits and underscores" >&2; exit 1; }
[[ -e "$DIR" ]] && { echo "videos/$NAME already exists" >&2; exit 1; }
mkdir -p "$DIR"

case "$STYLE" in
  manim)
    CLASS="$(python3 -c "import sys; print(''.join(w.capitalize() for w in sys.argv[1].split('_')))" "$NAME")Explained"
    sed -e "s/SceneName/$CLASS/" -e "s/TITLE/$NAME/" "$REPO/templates/manim/scene.py" > "$DIR/$NAME.py"
    echo "created videos/$NAME/$NAME.py ($CLASS)"
    echo "next:"
    echo "  make draft video=$NAME              # quick silent preview"
    echo "  make narrate video=$NAME            # generate + verify narration"
    echo "  make render video=$NAME             # final 1080p"
    ;;
  voiceover)
    sed -e "s/TITLE/$NAME/" "$REPO/templates/voiceover/script.md" > "$DIR/script.md"
    echo "created videos/$NAME/script.md"
    echo "next:"
    echo "  make voiceover video=$NAME          # voiceover.wav + timeline.json + subtitles.srt in videos/$NAME/out/"
    ;;
  *)
    rmdir "$DIR"; echo "style must be manim or voiceover" >&2; exit 1 ;;
esac
