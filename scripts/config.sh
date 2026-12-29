REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1
command -v uv > /dev/null || { echo "uv is required: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
if [[ -f "$REPO/config.env" ]]; then
  settings="$(uv run --project "$REPO" python -P -m explainer.config "$REPO/config.env")" || { echo "couldn't read config.env" >&2; exit 1; }
  eval "$settings"
fi
progress_bars() {
  awk '
    /^PROGRESS / {
      i = $3 + 0; n = $4 + 0; w = 30; f = n ? int(w * i / n) : w; bar = ""
      for (k = 0; k < w; k++) bar = bar (k < f ? "█" : "░")
      printf "\r  %-9s %s %d/%d", $2, bar, i, n; open = 1
      if (i >= n) { printf "\n"; open = 0 }
      fflush(); next
    }
    { if (open) { printf "\n"; open = 0 } print; fflush() }'
}
GPU_DIR="${GPU_DIR:-voice_kit}"
GPU_RUNTIME="${GPU_RUNTIME:-native}"
GPU_IMAGE="${GPU_IMAGE:-explainer-gpu:latest}"
if [[ -z "${COMPUTE:-}" && -n "${GPU_HOST:-}" ]]; then
  COMPUTE=ssh
fi
COMPUTE="${COMPUTE:-}"
