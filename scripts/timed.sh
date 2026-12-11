#!/usr/bin/env bash
set -uo pipefail

[[ $# -ge 4 && "$3" == -- ]] || { echo "usage: scripts/timed.sh <video> <kind> -- <command>..." >&2; exit 1; }
source "$(dirname "$0")/config.sh"
source "$(dirname "$0")/timings.sh"
VIDEO="$1" KIND="$2"
shift 3
timings_begin
t=$(now)
"$@"
rc=$?
compute="${COMPUTE:-none}"
[[ -s "$EXPLAINER_TIMINGS" ]] || { stage_done "$KIND" "$t"; compute=""; }
timings_end "$VIDEO" "$KIND" "$rc" "" "$compute"
exit "$rc"
