#!/usr/bin/env bash
set -euo pipefail

SESSION="${1:?usage: scripts/record.sh <session> <take>   e.g. scripts/record.sh 02_general freetalk_story}"
TAKE="${2:?usage: scripts/record.sh <session> <take>}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -f "$REPO/config.env" ]]; then
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    [[ -n "${!key:-}" ]] || export "$key=$value"
  done < "$REPO/config.env"
fi

DIR="$REPO/voice_kit/sessions/$SESSION"
OUT="$DIR/$TAKE.wav"
mkdir -p "$DIR"

save_mic() {
  local cfg="$REPO/config.env"
  [[ -f "$cfg" ]] || cp "$REPO/config.example.env" "$cfg"
  python3 - "$cfg" "$1" <<'PY'
import sys
from pathlib import Path
path, name = Path(sys.argv[1]), sys.argv[2]
lines = [l for l in path.read_text().splitlines() if not l.startswith("REC_DEVICE=")]
path.write_text("\n".join(lines + [f"REC_DEVICE={name}"]) + "\n")
PY
  echo "saved REC_DEVICE=$1 to config.env (change later with: make record ... mic=change)"
}

pick_from() {
  local default="$1"; shift
  local names=("$@")
  if [[ -n "$default" && -z "${REC_CHOOSE:-}" ]]; then
    read -r -p "Record from '$default'? [Y/n] " answer
    if [[ -z "$answer" || "$answer" =~ ^[Yy] ]]; then PICKED="$default"; return; fi
  fi
  echo "Available microphones:"
  for i in "${!names[@]}"; do echo "  $((i + 1))) ${names[$i]}"; done
  read -r -p "Choose a number: " n
  [[ "$n" =~ ^[0-9]+$ && "$n" -ge 1 && "$n" -le "${#names[@]}" ]] || { echo "invalid choice" >&2; exit 1; }
  PICKED="${names[$((n - 1))]}"
}

case "$(uname -s)" in
  Darwin)
    DEVICES="$(ffmpeg -hide_banner -f avfoundation -list_devices true -i "" 2>&1 | sed -n '/audio devices/,$p' | grep -E '^\[AVFoundation.*\] \[[0-9]+\]' || true)"
    NAMES=()
    while IFS= read -r line; do NAMES+=("$line"); done < <(echo "$DEVICES" | sed -E 's/^\[AVFoundation[^]]*\] \[[0-9]+\] //; s/  \[uid.*$//')
    if [[ -z "${REC_DEVICE:-}" || -n "${REC_CHOOSE:-}" ]]; then
      DEFAULT="$(system_profiler SPAudioDataType 2>/dev/null | awk '/^ {8}[^ ].*:$/ {name=$0; sub(/^ +/, "", name); sub(/:$/, "", name)} /Default Input Device: Yes/ {print name; exit}')"
      pick_from "$DEFAULT" "${NAMES[@]}"
      REC_DEVICE="$PICKED"
      save_mic "$REC_DEVICE"
    fi
    INDEX="$(echo "$DEVICES" | grep -F "] $REC_DEVICE  [" | sed -E 's/^\[AVFoundation[^]]*\] \[([0-9]+)\].*/\1/' | head -1)"
    [[ -n "$INDEX" ]] || { echo "microphone '$REC_DEVICE' not found; is it plugged in? (pick another with: make record ... mic=change)" >&2; exit 1; }
    INPUT=(-f avfoundation -i ":$INDEX")
    ;;
  Linux)
    if [[ -z "${REC_DEVICE:-}" || -n "${REC_CHOOSE:-}" ]]; then
      NAMES=()
      while IFS= read -r line; do NAMES+=("$line"); done < <(pactl list short sources 2>/dev/null | awk '$2 !~ /\.monitor$/ {print $2}')
      pick_from "$(pactl get-default-source 2>/dev/null || true)" "${NAMES[@]}"
      REC_DEVICE="$PICKED"
      save_mic "$REC_DEVICE"
    fi
    INPUT=(-f pulse -i "$REC_DEVICE")
    ;;
  *) echo "unsupported OS; record a WAV (mono, 48 kHz, 24-bit) with any app into $OUT" >&2; exit 1 ;;
esac

if [[ -f "$OUT" ]]; then
  mv "$OUT" "$DIR/$TAKE.prev.wav"
  echo "(previous take kept as $TAKE.prev.wav)"
fi

echo "Recording $SESSION/$TAKE.wav from '${REC_DEVICE:-default}'."
echo "Stay silent for 2 seconds, then speak. Press Enter to stop."
ffmpeg -hide_banner -loglevel error -nostdin "${INPUT[@]}" -ac 1 -ar 48000 -c:a pcm_s24le "$OUT" &
PID=$!
read -r
kill -INT "$PID" 2>/dev/null || true
wait "$PID" 2>/dev/null || true

uv run --project "$REPO" python - "$OUT" <<'EOF'
import sys
import numpy as np
import soundfile as sf

audio, sr = sf.read(sys.argv[1])
seconds = len(audio) / sr
peak = 20 * np.log10(np.max(np.abs(audio)) + 1e-9)
hop = sr // 2
rms = np.array([np.sqrt(np.mean(audio[i:i + hop] ** 2)) + 1e-9 for i in range(0, len(audio) - hop, hop)])
db = 20 * np.log10(rms) if len(rms) else np.array([-120.0])
floor, loud = np.percentile(db, 5), np.percentile(db, 95)
print(f"saved {seconds:.1f}s | peak {peak:.1f} dB | background {floor:.1f} dB | voice {loud:.1f} dB | voice above background {loud - floor:.0f} dB")
issues = []
if seconds < 5:
    issues.append("very short; did it record?")
if peak > -1:
    issues.append("clipping: lower the input volume and redo")
elif peak < -24:
    issues.append("quiet: raise the input volume or move closer")
if loud - floor < 15:
    issues.append("noisy room: reduce background noise if you can (denoising helps, but less noise is better)")
print("OK" if not issues else "check: " + "; ".join(issues))
EOF
