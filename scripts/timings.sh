now() {
  if [[ -n "${EPOCHREALTIME:-}" ]]; then
    echo "$EPOCHREALTIME"
  else
    perl -MTime::HiRes=time -e 'printf "%.3f\n", time'
  fi
}

timings_begin() {
  export EXPLAINER_TIMINGS EXPLAINER_TIMINGS_T0
  EXPLAINER_TIMINGS="$(mktemp)"
  EXPLAINER_TIMINGS_T0="$(now)"
}

stage_done() {
  [[ -n "${EXPLAINER_TIMINGS:-}" ]] || return 0
  printf '%s\t%s\t%s\t%s\n' "$1" "$(awk -v a="$2" -v b="$(now)" 'BEGIN { printf "%.2f", b - a }')" "${3:-}" "${TIMINGS_ATTEMPT:-0}" >> "$EXPLAINER_TIMINGS"
}

timings_end() {
  local video="$1" kind="$2" rc="$3" engine="${4:-}" compute="${5:-}"
  [[ -n "${EXPLAINER_TIMINGS:-}" && -f "$EXPLAINER_TIMINGS" ]] || return 0
  uv run --project "$REPO" explainer timings "$EXPLAINER_TIMINGS" --video "$video" --kind "$kind" --status "$rc" \
    --total "$(awk -v a="$EXPLAINER_TIMINGS_T0" -v b="$(now)" 'BEGIN { printf "%.2f", b - a }')" \
    --engine "$engine" --compute "$compute" || true
  rm -f "$EXPLAINER_TIMINGS"
  unset EXPLAINER_TIMINGS
}
