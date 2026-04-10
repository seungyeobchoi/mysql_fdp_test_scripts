#!/usr/bin/env bash
# eg_waf_log_diff.sh
# Endurance Group 기반 diff WAF logger
# 시작 시 HBMW/MBMW를 읽어 초기값 저장 → 이후 Δ 값만 기록
# 기존 fdp_waf_log.sh 형식(time,waf,mbmw,hbmw) 유지하되
# mbmw/hbmw는 "delta bytes"로 기록됨.

set -euo pipefail

DEVICE="/dev/nvme3"
ENDGID="1"
INTERVAL="600"
OUT="./waf_stats.csv"

while getopts ":d:e:i:o:" opt; do
  case "$opt" in
    d) DEVICE="$OPTARG" ;;
    e) ENDGID="$OPTARG" ;;
    i) INTERVAL="$OPTARG" ;;
    o) OUT="$OPTARG" ;;
    *)
      echo "Usage: $0 [-d /dev/nvmeX] [-e endurance_group_id] [-i interval_sec] [-o out_file]"
      exit 1 ;;
  esac
done

mkdir -p "$(dirname "$OUT")"

# --- 기존 파일 백업 ---
if [[ -f "$OUT" ]]; then
  TS_NOW="$(date +"%Y%m%d_%H%M%S")"
  mv "$OUT" "${OUT%.csv}_${TS_NOW}.csv"
fi

# CSV 헤더
echo "time,waf,mbmw,hbmw" >> "$OUT"


# --- monotonic timestamp ---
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


# --- HBMW/MBMW 읽기 함수 ---
get_hbmw_mbmw_bytes() {
  local dev="$1" egid="$2"
  python3 - "$dev" "$egid" <<'PY'
import sys, subprocess

dev = sys.argv[1]
egid = sys.argv[2]

cmd = [
    "nvme", "get-log", dev,
    "--log-id=0x09",
    f"--lsi={egid}",
    "--log-len=512",
    "--raw-binary"
]
res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
if res.returncode != 0:
    sys.stderr.write(res.stderr.decode())
    sys.exit(res.returncode)

d = res.stdout
duw = int.from_bytes(d[64:80], "little")
muw = int.from_bytes(d[80:96], "little")

HB = duw * 10**9
MB = muw * 10**9

print(f"{HB} {MB}")
PY
}


# --- 초기값 읽기 ---
echo "[INFO] Reading initial Endurance Group counters..."

read -r INIT_HBMW INIT_MBMW < <(get_hbmw_mbmw_bytes "$DEVICE" "$ENDGID")

echo "[INFO] INIT_HBMW=${INIT_HBMW}"
echo "[INFO] INIT_MBMW=${INIT_MBMW}"


# --- 측정 1회 ---
measure_once() {
  local HB_NOW MB_NOW HB_DIFF MB_DIFF WAF_NOW T

  if ! read -r HB_NOW MB_NOW < <(get_hbmw_mbmw_bytes "$DEVICE" "$ENDGID" 2>/dev/null); then
    T="$(mono_time)"
    echo "$T," >> "$OUT"
    return
  fi

  HB_DIFF=$((HB_NOW - INIT_HBMW))
  MB_DIFF=$((MB_NOW - INIT_MBMW))

  T="$(mono_time)"

  # 카운터가 줄어들면 진짜 이상한 상황 → 경고 찍고 빈 줄
  if [[ "$HB_DIFF" -lt 0 ]]; then
    echo "$T,," >> "$OUT"
    echo "[WARN] HB_DIFF < 0 (HB_NOW=${HB_NOW}, INIT_HBMW=${INIT_HBMW})" >&2
    return
  fi

  # HB_DIFF == 0 인 첫 기록은 "Δ=0"으로 찍되 WAF만 비워두자 (divide-by-zero 방지)
  if [[ "$HB_DIFF" -eq 0 ]]; then
    echo "$T,,${MB_DIFF},${HB_DIFF}" >> "$OUT"
    echo "[INFO] $T no host writes yet (ΔHBMW=0)" >&2
    return
  fi

  # 정상 케이스: ΔHBMW > 0
  WAF_NOW="$(printf "scale=10; %s/%s\n" "$MB_DIFF" "$HB_DIFF" | bc -l)"
  echo "$T,${WAF_NOW},${MB_DIFF},${HB_DIFF}" >> "$OUT"
  echo "[INFO] $T ΔWAF=${WAF_NOW}" >&2

}


echo "[INFO] 시작: DEVICE=$DEVICE, ENDGID=$ENDGID, INTERVAL=${INTERVAL}s"
echo "[INFO] 초기값 저장 완료. diff 기반 모니터링 시작."

while true; do
  measure_once
  sleep "$INTERVAL"
done
