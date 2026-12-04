REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO/config.env" ]]; then
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    [[ -n "${!key:-}" ]] || export "$key=$value"
  done < "$REPO/config.env"
fi
GPU_DIR="${GPU_DIR:-voice_kit}"
if [[ -z "${COMPUTE:-}" && -n "${GPU_HOST:-}" ]]; then
  COMPUTE=ssh
fi
COMPUTE="${COMPUTE:-}"
