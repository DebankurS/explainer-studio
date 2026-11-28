#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
MODELS="$REPO/voice_kit/models"
mkdir -p "$MODELS/kokoro"

fetch() {
  local url="$1" dest="$2"
  if [[ -s "$dest" ]]; then
    echo "have $(basename "$dest")"
  else
    echo "downloading $(basename "$dest")"
    curl -fL --progress-bar -o "$dest.part" "$url" && mv "$dest.part" "$dest"
  fi
}

fetch https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin "$MODELS/ggml-large-v3-turbo.bin"
fetch https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx "$MODELS/kokoro/kokoro-v1.0.onnx"
fetch https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin "$MODELS/kokoro/voices-v1.0.bin"

if [[ "${1:-}" == "--voice-training" ]]; then
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)  ASSET=deep-filter-0.5.6-aarch64-apple-darwin ;;
    Darwin-x86_64) ASSET=deep-filter-0.5.6-x86_64-apple-darwin ;;
    Linux-x86_64)  ASSET=deep-filter-0.5.6-x86_64-unknown-linux-musl ;;
    Linux-aarch64) ASSET=deep-filter-0.5.6-aarch64-unknown-linux-gnu ;;
    *) echo "no deep-filter build for $(uname -s)-$(uname -m)" >&2; exit 1 ;;
  esac
  mkdir -p "$REPO/voice_kit/tools"
  fetch "https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/$ASSET" "$REPO/voice_kit/tools/deep-filter"
  chmod +x "$REPO/voice_kit/tools/deep-filter"
fi
echo "models ready in voice_kit/models/"
