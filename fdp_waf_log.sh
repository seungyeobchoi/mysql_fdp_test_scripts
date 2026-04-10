#!/usr/bin/env bash
# fdp_waf_log.sh
# NVMe FDP WAF logger (simple version)
# 일정 주기마다 nvme fdp stats로부터 WAF(MBMW/HBMW)를 계산하여 파일에 append
# time 형식: DDD:HH:MM:SS.NNNNNNNNN (ftrace-style monotonic)
#
# 사용법:
#   sudo ./fdp_waf_log.sh -d /dev/nvme3 -e 1 -o ./waf_stats.csv [-i 600]

set -euo pipefail

# 기본값 설정
DEVICE="/dev/nvme3"
ENDPOINT="1"
INTERVAL="600"
OUT="./waf_stats.csv"

# 옵션 파싱
while getopts ":d:e:i:o:" opt; do
  case "$opt" in
    d) DEVICE="$OPTARG" ;;
    e) ENDPOINT="$OPTARG" ;;
    i) INTERVAL="$OPTARG" ;;
    o) OUT="$OPTARG" ;;
    *)
      echo "Usage: $0 [-d /dev/nvmeX] [-e endpoint] [-i interval_sec] [-o out_file]"
      exit 1
      ;;
  esac
done

mkdir -p "$(dirname "$OUT")"

# ---- 기존 출력 파일 백업 (재실행 시 충돌 방지) ----
if [[ -f "$OUT" ]]; then
  TS_NOW="$(date +"%Y%m%d_%H%M%S")"
  dir="$(dirname "$OUT")"
  base="$(basename "$OUT")"
  ext="${base##*.}"
  if [[ "$ext" != "$base" ]]; then
    name="${base%.*}"
    BACKUP_FILE="${dir}/${name}_${TS_NOW}.${ext}"
  else
    BACKUP_FILE="${OUT}_${TS_NOW}"
  fi
  mv "$OUT" "$BACKUP_FILE"
  echo "[INFO] Existing output renamed to $BACKUP_FILE"
fi

# 파일이 비어 있으면 헤더 추가
if [[ ! -s "$OUT" ]]; then
  echo "time,waf,mbmw,hbmw" >> "$OUT"
fi

# ftrace-style monotonic timestamp
mono_time() {
  python3 - <<'PY'
from time import monotonic_ns
ns = monotonic_ns()
sec, nsec = divmod(ns, 1_000_000_000)
days, rem = divmod(sec, 86400)
hours, rem = divmod(rem, 3600)
mins, secs = divmod(rem, 60)
print(f"{days:03d}:{hours:02d}:{mins:02d}:{secs:02d}.{nsec:09d}")
PY
}

# 측정 1회 수행
measure_once() {
  local RAW HBMW MBMW WAF T
  if ! RAW="$(LANG=C nvme fdp stats "$DEVICE" -e "$ENDPOINT" 2>/dev/null)"; then
    T="$(mono_time)"
    echo "$T," >> "$OUT"
    echo "[WARN] nvme fdp stats 실패 (${DEVICE}, e=${ENDPOINT})"
    return
  fi

  HBMW="$(printf "%s\n" "$RAW" | awk -F': ' '/HBMW/ {gsub(/[^0-9]/,"",$2); print $2; exit}')"
  MBMW="$(printf "%s\n" "$RAW" | awk -F': ' '/MBMW/ {gsub(/[^0-9]/,"",$2); print $2; exit}')"

  T="$(mono_time)"

  if [[ -z "$HBMW" || -z "$MBMW" || "$HBMW" == "0" ]]; then
    echo "$T," >> "$OUT"
    echo "[WARN] 값 누락 (HBMW=$HBMW, MBMW=$MBMW)"
    return
  fi

  WAF="$(printf "scale=10; %s/%s\n" "$MBMW" "$HBMW" | bc -l)"
  echo "$T,${WAF},$MBMW, $HBMW" >> "$OUT"
  echo "[INFO] $T WAF=${WAF}"
}

# 메인 루프
echo "[INFO] 시작: DEVICE=$DEVICE, ENDPOINT=$ENDPOINT, INTERVAL=${INTERVAL}s, OUT=$OUT"

while true; do
  measure_once
  sleep "$INTERVAL"
done
