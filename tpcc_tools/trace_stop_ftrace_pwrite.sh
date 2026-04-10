#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root."; exit 1; }

OUTDIR=""
usage(){ echo "Usage: sudo $0 -o OUTDIR"; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    -o|--out) OUTDIR="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown $1"; usage; exit 1;;
  esac
done
[[ -n "$OUTDIR" ]] || { usage; exit 1; }

STATE="$OUTDIR/trace_state.json"
[[ -f "$STATE" ]] || { echo "State not found: $STATE"; exit 1; }

command -v trace-cmd >/dev/null 2>&1 || { echo "Need trace-cmd"; exit 1; }

get_jq() { command -v jq >/dev/null 2>&1 && jq -r "$1" "$STATE" 2>/dev/null || echo ""; }
TRACEFS="/sys/kernel/debug/tracing"
mkdir -p "$OUTDIR"

PID="$(get_jq '.pids.tracecmd // empty')"
RAWDIR="$(get_jq '.rawdir // empty')"
[[ -z "$RAWDIR" || "$RAWDIR" == "null" ]] && RAWDIR="/mnt/mysql_8/raw"

# === 정지 & 완전 종료 대기 ===
trace-cmd stop || true
if [[ -n "$PID" && "$PID" != "null" ]]; then
  kill -TERM "$PID" 2>/dev/null || true
  for _ in {1..100}; do
    kill -0 "$PID" 2>/dev/null || break
    sleep 0.1
  done
fi
pkill -TERM -f 'trace-cmd record' || true
[[ -w "$TRACEFS/tracing_on" ]] && echo 0 > "$TRACEFS/tracing_on" || true

echo "====endpoint df===="
df -h

# === ftrace.dat / ftrace.txt 생성 ===
trace-cmd extract -o "$RAWDIR/ftrace.dat" || true
# pwrite64_p만 기록해놨으니 전체 report를 그대로 저장해도 됨
trace-cmd report -i "$RAWDIR/ftrace.dat" > "$OUTDIR/ftrace.txt" || true

# 종료 TS 기록
date -Is > "$OUTDIR/trace_end_ts.txt"
if command -v jq >/dev/null 2>&1; then
  tmp="$(mktemp)"
  jq --arg ts "$(date -Is)" '.end_ts=$ts' "$STATE" > "$tmp" 2>/dev/null || cp "$STATE" "$tmp"
  mv "$tmp" "$STATE"
fi

echo "Stopped. Wrote:"
echo "  - $RAWDIR/ftrace.dat (binary)"
echo "  - $OUTDIR/ftrace.txt (text; contains sys_enter_pwrite64_p only)"
