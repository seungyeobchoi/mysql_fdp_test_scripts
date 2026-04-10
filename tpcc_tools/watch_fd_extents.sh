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

# 깔끔 종료 (Ctrl+C, kill)
trap 'log "watcher exit (signal)"; echo "== watcher exit (signal)"; exit 0' INT TERM

# DATADIR 정규화(끝에 / 보장)
DATADIR="${DATADIR%/}/"

parse_filefrag(){
  awk '
    # filefrag -v -e -b512 의 각 익스텐트 라인 파싱
    /^[[:space:]]*[0-9]+:/ {
      # 예시 라인: " 0: 0..127: 123456..123583 length:128 ..."
      # 1) 논리 구간
      match($0,/[0-9]+[[:space:]]*\.\.[[:space:]]*[0-9]+/); lg=substr($0,RSTART,RLENGTH)
      split(lg,a,/[^0-9]+/); l0=a[1]; l1=a[2]
      # 2) 물리 구간(두 번째 "..")
      rest=substr($0,RSTART+RLENGTH)
      match(rest,/[0-9]+[[:space:]]*\.\.[[:space:]]*[0-9]+/); ph=substr(rest,RSTART,RLENGTH)
      split(ph,b,/[^0-9]+/); p0=b[1]; p1=b[2]
      # 3) 길이(섹터 개수) - 없으면 (l1-l0+1)로 보정
      len_guess=(l1-l0+1)
      m=match($0,/length:[[:space:]]*([0-9]+)/,mm)
      if (m) { len=mm[1]; } else { len=len_guess; }

      if (l0!="" && p0!="" && len>0) {
        print l0, p0, len
      }
    }'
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

  if ! while read -r l0 p0 len; do
          [[ -n "$p0" && -n "$len" ]] || continue
          local key="${dev}|${inode}|${p0}|${len}"
          [[ -n "${SEEN[$key]:-}" ]] && continue
          SEEN[$key]=1
          # inode dev path ts l0 p0 len dev_mm devname
          printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" \
            "$inode" "${dev:-}" "$path" "$ts" "$l0" "$p0" "$len" "${dev_mm:-}" "${devname:-}" >> "$DB"
      done < <( "$FF" -e -b512 "$path" 2>>"$LOG" | parse_filefrag )
  then
    log "filefrag failed path=$path"
  fi
}

echo "== watcher start: PID=$PID DATADIR=$DATADIR (logging to $LOG)"
log  "watcher start(dir-scan mode): PID=$PID DATADIR=$DATADIR"

# === 메인 루프: PID 살아있는 동안 ===
while kill -0 "$PID" 2>/dev/null; do
  while IFS= read -r f; do
    real="$(readlink -f "$f" 2>/dev/null || echo "$f")"
    [[ "$real" == "$DATADIR"* ]] || continue
    dump_path_extents "$real"
  done < <(find "$DATADIR" -type f 2>/dev/null)
  sleep 0.5
done

# === PID 종료 후 20초간 추가 루프 ===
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
