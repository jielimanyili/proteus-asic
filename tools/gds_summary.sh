#!/usr/bin/env bash
# gds_summary.sh - one-line closure summary from a Tiny Tapeout (LibreFlow) gds log.
#
# Usage:
#   tools/gds_summary.sh            # newest harden*.log in cwd
#   tools/gds_summary.sh <logfile>  # any log (local harden*.log or CI 'gh run view --log')
#
# Extracts: effective utilization, pass/fail + reason, DRC/LVS/Antenna/timing status.
# Works on both local logs and CI logs (which prefix each line with job/step/timestamp).

set -u
log="${1:-}"
if [ -z "$log" ]; then
  log=$(ls -t harden*.log 2>/dev/null | head -1)
  [ -z "$log" ] && { echo "usage: $0 <logfile>"; exit 1; }
fi
[ -f "$log" ] || { echo "gds_summary: no such file: $log" >&2; exit 1; }

# --- effective utilization (last occurrence = the floorplan estimate) ---
util=$(grep -oE 'Effective utilization:[[:space:]]*[0-9.]+' "$log" | tail -1 | grep -oE '[0-9.]+$')
if [ -n "${util:-}" ]; then
  util_pct=$(awk -v u="$util" 'BEGIN{printf "%.1f%%", u*100}')
else
  util_pct="n/a"
fi

# --- status + reason ---
if grep -q 'Flow complete' "$log"; then
  status="CLOSES"; reason=""
elif grep -qE 'GPL-0301|Utilization [0-9.]+ ?% exceeds' "$log"; then
  status="OVER-UTIL"
  reason=$(grep -oE '\[GPL-0301\] Utilization [0-9.]+ ?%' "$log" | tail -1 | sed 's/^\[GPL-0301\] //')
elif grep -qE 'PSM-0069|check_power_grid failed|SRAM PDN check FAILED|CheckSRAMPDN' "$log"; then
  status="SRAM-PDN"
  reason=$(grep -oE 'check_power_grid failed for [A-Za-z0-9]+: PSM-0069' "$log" | tail -1 | sed 's/: PSM-0069//')
elif grep -qE 'ERROR[[:space:]]+The following error|(OpenROAD|Project)\.[A-Za-z]+ failed' "$log"; then
  status="FAIL"
  reason=$(grep -oE '(OpenROAD|Project)\.[A-Za-z]+ failed' "$log" | tail -1)
else
  status="IN-PROGRESS/?"; reason=""
fi

# --- DRC / LVS (clear vs violations vs n/a) ---
chk() { # $1 = checker label regex, $2 = human name
  if grep -qE "Check for $1 clear" "$log"; then echo "clear"
  elif grep -qE "Check for $1" "$log"; then echo "violations"
  else echo "n/a"; fi
}
drc=$(chk 'KLayout DRC errors' DRC)
lvs=$(chk 'LVS errors' LVS)
if grep -qE 'Setup Timing Violations Checker|Hold Timing Violations Checker' "$log"; then timing="ran"; else timing="n/a"; fi

printf 'util=%s  status=%s  drc=%s  lvs=%s  timing=%s\n' "$util_pct" "$status" "$drc" "$lvs" "$timing"
[ -n "$reason" ] && printf '  reason: %s\n' "$reason"
exit 0
