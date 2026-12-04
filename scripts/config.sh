REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO/config.env" ]]; then
  DQ='^"(.*)"$'
  SQ="^'(.*)'\$"
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    if [[ "$value" =~ $DQ || "$value" =~ $SQ ]]; then
      value="${BASH_REMATCH[1]}"
    fi
    [[ -n "${!key:-}" ]] || export "$key=$value"
  done < "$REPO/config.env"
fi
GPU_DIR="${GPU_DIR:-voice_kit}"
if [[ -z "${COMPUTE:-}" && -n "${GPU_HOST:-}" ]]; then
  COMPUTE=ssh
fi
COMPUTE="${COMPUTE:-}"
