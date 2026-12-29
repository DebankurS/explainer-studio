now() {
  if [[ -n "${EPOCHREALTIME:-}" ]]; then
    echo "$EPOCHREALTIME"
  else
    perl -MTime::HiRes=time -e 'printf "%.3f\n", time'
  fi
}

stage_done() {
  [[ -n "${EXPLAINER_TIMINGS:-}" ]] || return 0
  printf '%s\t%s\t%s\t%s\n' "$1" "$(awk -v a="$2" -v b="$(now)" 'BEGIN { printf "%.2f", b - a }')" "${3:-}" "${TIMINGS_ATTEMPT:-0}" >> "$EXPLAINER_TIMINGS"
}
