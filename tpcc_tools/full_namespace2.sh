#!/usr/bin/env bash
set -euo pipefail

DEV="${DEV:-/dev/nvme3n2}"
THRESH_PCT="${THRESH_PCT:-99.9}"
FIO_BIN="${FIO_BIN:-fio}"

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
DEVICE="/dev/nvme3"
ENDPOINT="1"
measure_once() {
  local RAW HBMW MBMW WAF T
  if ! RAW="$(LANG=C nvme fdp stats "$DEVICE" -e "$ENDPOINT" 2>/dev/null)"; then
    echo "[WARN] nvme fdp stats 실패 (${DEVICE}, e=${ENDPOINT})"
    return
  fi

  HBMW="$(printf "%s\n" "$RAW" | awk -F': ' '/HBMW/ {gsub(/[^0-9]/,"",$2); print $2; exit}')"
  MBMW="$(printf "%s\n" "$RAW" | awk -F': ' '/MBMW/ {gsub(/[^0-9]/,"",$2); print $2; exit}')"

  T="$(mono_time)"

  if [[ -z "$HBMW" || -z "$MBMW" || "$HBMW" == "0" ]]; then
    echo "[WARN] 값 누락 (HBMW=$HBMW, MBMW=$MBMW)"
    return
  fi

  WAF="$(printf "scale=10; %s/%s\n" "$MBMW" "$HBMW" | bc -l)"
  echo "[INFO] $T WAF=${WAF}, MBMW=$MBMW, HBMW=$HBMW"
}

measure_once
echo "[fill-ns2] START $(date -Iseconds) dev=${DEV}"

# fio 실행(출력 억제)
set +e
sudo "${FIO_BIN}" --name=fill_ns2 \
  --filename="${DEV}" \
  --ioengine=io_uring --direct=1 \
  --rw=write --bs=4M --iodepth=64 \
  --size=100% \
  --refill_buffers=1 --buffer_pattern=0xA5 \
  --end_fsync=1 \
  --eta=always --status-interval=10 \
  --group_reporting >/dev/null 2>&1
RC=$?
set -e

if (( RC != 0 )); then
  echo "[fill-ns2] DONE (NOT OK) fio exited with code ${RC}"
  exit "${RC}"
fi

# ---- 실제 매핑 확인: JSON만 사용 ----
NS_JSON=$(sudo nvme id-ns -o json "${DEV}")

NSZE=$(echo "$NS_JSON"   | jq -r '.nsze // 0')
NUSE=$(echo "$NS_JSON"   | jq -r '.nuse // 0')
NSFEAT=$(echo "$NS_JSON" | jq -r '.nsfeat // 0')

# nsfeat bit0 == thin_prov
if (( (NSFEAT & 1) == 1 )); then
  THIN=1
else
  THIN=0
fi

pct="0.000"
if (( NSZE > 0 )); then
  pct=$(awk -v a="${NSZE}" -v b="${NUSE}" 'BEGIN{ printf "%.3f", (a>0)?(b*100.0/a):0 }')
fi

ok=0
reason=""

if (( THIN == 1 )); then
  # Thin provisioning 지원: nuse/nsze 비율로 판정
  if awk -v p="$pct" -v t="$THRESH_PCT" 'BEGIN{exit !(p+0 >= t+0)}'; then
    ok=1
  else
    reason="mapped ${pct}% < ${THRESH_PCT}% (thin_prov=1)"
  fi
else
  # Thin provisioning 미지원: 많은 디바이스가 nuse==nsze이면 '가득 참'
  if (( NUSE >= NSZE )); then
    ok=1
    pct="100.000"
  else
    if awk -v p="$pct" -v t="$THRESH_PCT" 'BEGIN{exit !(p+0 >= t+0)}'; then
      ok=1
    else
      reason="mapped ${pct}% < ${THRESH_PCT}% (thin_prov=0)"
    fi
  fi
fi

if (( ok == 1 )); then
  echo "[fill-ns2] DONE (OK) mapped=${pct}% thin_prov=${THIN}"
  exit 0
else
  echo "[fill-ns2] DONE (NOT OK) ${reason}"
  exit 2
fi

measure_once
