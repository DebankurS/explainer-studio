REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -f "$REPO/config.env" ]]; then
  DQ='^"([^"]*)"[[:space:]]*(#.*)?$'
  SQ="^'([^']*)'[[:space:]]*(#.*)?\$"
  while IFS='=' read -r key value; do
    [[ -z "$key" || "$key" == \#* ]] && continue
    value="${value#"${value%%[![:space:]]*}"}"
    if [[ "$value" =~ $DQ || "$value" =~ $SQ ]]; then
      value="${BASH_REMATCH[1]}"
    else
      [[ "$value" == \#* ]] && value=""
      value="${value%%[[:space:]]#*}"
      value="${value%"${value##*[![:space:]]}"}"
    fi
    [[ -n "${!key:-}" ]] || export "$key=$value"
  done < "$REPO/config.env"
fi
GPU_DIR="${GPU_DIR:-voice_kit}"
if [[ -z "${COMPUTE:-}" && -n "${GPU_HOST:-}" ]]; then
  COMPUTE=ssh
fi
COMPUTE="${COMPUTE:-}"
