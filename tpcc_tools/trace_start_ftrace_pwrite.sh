#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root."; exit 1; }

DATADIR="/mnt/fdp"
OUTDIR="/mnt/yeob/tpcc_report/trace_out_$(date +%Y%m%d_%H%M%S)"
COMM="mysqld"   # 필요하면 상태 파일에 기록용
RAWDIR="/mnt/mysql_8/raw"

usage(){ echo "Usage: sudo $0 --datadir PATH [-o OUTDIR] [--comm COMM]"; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --datadir) DATADIR="$2"; shift 2;;
    -o|--out)  OUTDIR="$2"; shift 2;;
    --comm)    COMM="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown $1"; usage; exit 1;;
  esac
done

mkdir -p "$OUTDIR"
mkdir -p "$RAWDIR"

command -v trace-cmd >/dev/null 2>&1 || { echo "Need trace-cmd: sudo apt-get install -y trace-cmd"; exit 1; }
command -v findmnt  >/dev/null 2>&1 || { echo "Need findmnt"; exit 1; }
command -v stat     >/dev/null 2>&1 || { echo "Need stat"; exit 1; }
command -v jq       >/dev/null 2>&1 || { echo "Need jq"; exit 1; }

DEV="$(findmnt -no SOURCE --target "$DATADIR" || true)"
[[ -n "$DEV" ]] || { echo "Cannot resolve device for $DATADIR"; exit 1; }
FSB="$(stat -f -c %s "$DATADIR")"

# clock 호환 처리
CLOCK_ARGS=()
if trace-cmd record --help 2>&1 | grep -q -- '--clock'; then
  CLOCK_ARGS+=(--clock mono)
else
  # 구버전: tracefs의 trace_clock을 mono로 세팅 (가능할 때만)
  if [[ -w /sys/kernel/tracing/trace_clock ]]; then
    echo mono > /sys/kernel/tracing/trace_clock || true
  fi
fi

# ===== trace-cmd record: sys_enter_pwrite64_p 만 기록 =====
BUF_KB=524288

setsid trace-cmd record \
  "${CLOCK_ARGS[@]}" \
  -b "$BUF_KB" \
  -r 80 \
  -e syscalls:sys_enter_pwrite64 \
  -e syscalls:sys_enter_pwrite64_p \
  -o "$RAWDIR/ftrace.dat" &> "$RAWDIR/ftrace_record.log" &

PID=$!
disown

# 상태 기록
cat > "$OUTDIR/trace_state.json" <<JSON
{
  "datadir": "$(printf %q "$DATADIR")",
  "data_dev": "$(printf %q "$DEV")",
  "data_bsize": $FSB,
  "comm": "$COMM",
  "clock": "mono",
  "buf_kb": $BUF_KB,
  "pids": { "tracecmd": $PID },
  "start_ts": "$(date -Is)",
  "rawdir":  "$(printf %q "$RAWDIR")"
}
JSON

echo "ftrace started (PID=$PID). State: $OUTDIR/trace_state.json"
echo "To stop: sudo ./trace_stop_ftrace.sh -o \"$OUTDIR\""

# mysqld PID(있으면)도 상태에 기록
MYSQLD_PID="$(pgrep -xo "$COMM" || true)"
tmp_state="$(mktemp)"
jq . "$OUTDIR/trace_state.json" 2>/dev/null \
  | jq --argjson p "${MYSQLD_PID:-null}" '.pids.mysqld=$p'  \
  > "$tmp_state" || cat "$OUTDIR/trace_state.json" > "$tmp_state"
mv "$tmp_state" "$OUTDIR/trace_state.json"

# ===== FD extents 워쳐 스크립트 (기존 그대로 유지) =====
cat > "$OUTDIR/watch_fd_extents_pwrite.sh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail

OUTDIR="$1"; PID="$2"; DATADIR="$3"
mkdir -p "$OUTDIR"                 # ★ 로그/DB 경로 보장
DB="$OUTDIR/extent_db.tsv"
LOG="$OUTDIR/watch_fd_extents.log"
: > "$DB"                           # 기존처럼 DB 초기화

log(){ printf "[%s] %s\n" "$(date -Is)" "$*" >> "$LOG"; }

declare -A SEEN

FF="$(command -v filefrag || true)"
if [[ -z "$FF" ]]; then
  log "ERROR: filefrag not found"
  echo "ERROR: filefrag not found (see $LOG)" >&2
  exit 1
fi

trap 'log "watcher exit (signal)"; echo "== watcher exit (signal)"; exit 0' INT TERM

DATADIR="${DATADIR%/}/"

parse_filefrag(){
  awk -F':' '
    /^[[:space:]]*[0-9]+:/ {
      phys=$3
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", phys)
      split(phys, p, /\.\.[[:space:]]*/)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", p[1])
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", p[2])
      if (p[1] ~ /^[0-9]+$/ && p[2] ~ /^[0-9]+$/) {
        print 0, p[1], p[2]
      }
    }
  '
}

dump_path_extents(){
  local path="$1"
  local ts inode dev dev_mm devname src blkname maj min
  [[ -f "$path" ]] || return

  ts="$(date -Is)"
  inode="$(stat -Lc '%i' "$path" 2>/dev/null || true)"
  [[ -n "$inode" ]] || { log "stat failed path=$path"; return; }

  src="$(findmnt -no SOURCE --target "$path" 2>/dev/null || true)"
  if [[ "$src" =~ ^/dev/ ]]; then
    blkname="$(basename "$src")"
  else
    src="$(df --output=source "$path" 2>/dev/null | tail -n1)"
    if [[ "$src" =~ ^/dev/ ]]; then
      blkname="$(basename "$src")"
    else
      blkname=""
      mp="$(findmnt -no TARGET --target "$path" 2>/dev/null || echo "/")"
      src="$(findmnt -no SOURCE "$mp" 2>/dev/null || true)"
      [[ "$src" =~ ^/dev/ ]] && blkname="$(basename "$src")"
    fi
  fi

  if [[ -n "$blkname" && -r "/sys/class/block/$blkname/dev" ]]; then
    read maj min < <(tr ':' ' ' < "/sys/class/block/$blkname/dev")
    dev_mm="${maj}:${min}"
    devname="$blkname"
    dev="${maj}:${min}"
  else
    dev=""; dev_mm=""; devname=""
    log "warn: cannot resolve block device for path=$path (src=$src)"
  fi

  if ! while read -r _ phy0 phy1; do
          local len=$((phy1 - phy0 + 1))
          local key="${dev}|${inode}|${phy0}|${len}"
          if [[ -n "${SEEN[$key]:-}" ]]; then
            continue
          fi
          SEEN[$key]=1
          printf "%s\t%s\t-\t%s\t%s\t%s\t%s\t%s\t%s\n" \
            "$inode" "${dev:-}" "$path" "$ts" "$phy0" "$len" "${dev_mm:-}" "${devname:-}" >> "$DB"
      done < <( "$FF" -e -b512 "$path" 2>>"$LOG" | parse_filefrag )
  then
    log "filefrag failed path=$path"
  fi
}

echo "== watcher start: PID=$PID DATADIR=$DATADIR (logging to $LOG)"
log  "watcher start(dir-scan mode): PID=$PID DATADIR=$DATADIR"

while kill -0 "$PID" 2>/dev/null; do
  while IFS= read -r f; do
    real="$(readlink -f "$f" 2>/dev/null || echo "$f")"
    [[ "$real" == "$DATADIR"* ]] || continue
    dump_path_extents "$real"
  done < <(find "$DATADIR" -type f 2>/dev/null)
  sleep 0.5
done

log "PID $PID exited — continuing for 20s grace period"
echo "== PID $PID exited — continuing 20s more =="

end_time=$((SECONDS + 20))
while (( SECONDS < end_time )); do
  while IFS= read -r f; do
    real="$(readlink -f "$f" 2>/dev/null || echo "$f")"
    [[ "$real" == "$DATADIR"* ]] || continue
    dump_path_extents "$real"
  done < <(find "$DATADIR" -type f 2>/dev/null)
  sleep 0.5
done

echo "== watcher exit (PID $PID dead + 20s grace elapsed)"
log  "watcher exit (PID dead + 20s grace elapsed)"
SH
chmod +x "$OUTDIR"/watch_fd_extents_pwrite.sh
