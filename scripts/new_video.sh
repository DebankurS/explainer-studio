#!/usr/bin/env bash
set -euo pipefail

NAME="${1:?usage: scripts/new_video.sh <name> [manim|voiceover|remotion]}"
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
  remotion)
    command -v npm > /dev/null || { rmdir "$DIR"; echo "the remotion style needs Node.js 20.19+ (npm)" >&2; exit 1; }
    cp -R "$REPO/templates/remotion/." "$DIR/"
    sed -i.bak "s/NAME/$NAME/g" "$DIR/package.json" && rm "$DIR/package.json.bak"
    sed -e "s/TITLE/$NAME/" "$REPO/templates/voiceover/script.md" > "$DIR/script.md"
    mkdir -p "$DIR/public"
    (cd "$DIR" && npm install --no-fund --no-audit --loglevel=error)
    echo "created videos/$NAME (Remotion project + script.md)"
    echo "next:"
    echo "  make voiceover video=$NAME          # narration + timeline, copied into public/"
    echo "  make studio video=$NAME             # live preview"
    echo "  make draft video=$NAME              # quick low-res render"
    echo "  make render video=$NAME             # final 1080p in videos/$NAME/out/$NAME.mp4"
    ;;
  *)
    rmdir "$DIR"; echo "style must be manim, voiceover or remotion" >&2; exit 1 ;;
esac
