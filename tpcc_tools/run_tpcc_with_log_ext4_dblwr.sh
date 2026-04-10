#!/bin/bash

# 경로/디바이스 설정
DEVICE_NS="/dev/nvme3n1"                 # TRIM 대상 NVMe namespace (예: /dev/nvme3n1)
DEVICE_FDP="/dev/nvme3"                  # FDP stats 대상 컨트롤러(예: /dev/nvme3)
dir_eventlog="/mnt/yeob/fdp_events_log.sh"
dir_waflog="/mnt/yeob/fdp_waf_log.sh"
dir_test="/mnt/yeob/tpcc_tools/run_tpcc_ext4_dblwr.sh"
dir_prepare="/mnt/yeob/tpcc_tools/prepare_tpcc_ext4_dblwr.sh"
dir_stop="/mnt/yeob/tpcc_tools/stop_tpcc_ext4_dblwr.sh"

# WAF 로깅 파라미터
WAF_OUT="/mnt/yeob/waf_stats_ext4_dblwr.csv"
WAF_INTERVAL="600"   # 초
WAF_ENDPOINT="1"

PID_EVENT=""
PID_WAF=""
TRACE_LOG="/mnt/yeob/trace_ext4_dblwr.log"
PREPARE_LOG="/mnt/yeob/prepare_ext4_dblwr.log"
STOP_LOG="/mnt/yeob/stop_ext4_dblwr.log"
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

log() { printf "[%s] %s\n" "$(date -Is)" "$*"; }

ensure_executable() {
  local f="$1"
  if [[ ! -x "$f" ]]; then chmod +x "$f" || true; fi
}

sleep 10

start_event_logger() {
  ensure_executable "$dir_eventlog"
  log "Starting event logger: $dir_eventlog"
  nohup sudo "$dir_eventlog" >/dev/null 2>&1 &
  PID_EVENT=$!
  log "Event logger PID=$PID_EVENT"
}

start_waf_logger() {
  ensure_executable "$dir_waflog"
  mkdir -p "$(dirname "$WAF_OUT")"
  # append 방식: 헤더가 없으면 추가
  if [[ ! -s "$WAF_OUT" ]]; then echo "time,waf,MBMW,HBMW" >> "$WAF_OUT"; fi
  log "Starting WAF logger: $dir_waflog (dev=$DEVICE_FDP, e=$WAF_ENDPOINT, out=$WAF_OUT, interval=${WAF_INTERVAL}s)"
  nohup sudo "$dir_waflog" -d "$DEVICE_FDP" -e "$WAF_ENDPOINT" -o "$WAF_OUT" -i "$WAF_INTERVAL" >/dev/null 2>&1 &
  PID_WAF=$!
  log "WAF logger PID=$PID_WAF"
}

stop_loggers() {
  log "Stopping loggers..."
  # 부드럽게 종료
  if [[ -n "${PID_EVENT:-}" ]] && kill -0 "$PID_EVENT" 2>/dev/null; then sudo kill "$PID_EVENT" || true; fi
  if [[ -n "${PID_WAF:-}" ]]   && kill -0 "$PID_WAF"   2>/dev/null; then sudo kill "$PID_WAF"   || true; fi

  # 최대 5초 대기 후 필요 시 강제 종료
  for _ in {1..5}; do
    sleep 1
    [[ -n "${PID_EVENT:-}" ]] && kill -0 "$PID_EVENT" 2>/dev/null || PID_EVENT=""
    [[ -n "${PID_WAF:-}"   ]] && kill -0 "$PID_WAF"   2>/dev/null || PID_WAF=""
    [[ -z "${PID_EVENT:-}" && -z "${PID_WAF:-}" ]] && break
  done

  [[ -n "${PID_EVENT:-}" ]] && sudo kill -9 "$PID_EVENT" || true
  [[ -n "${PID_WAF:-}"   ]] && sudo kill -9 "$PID_WAF"   || true
  log "Loggers stopped."
}

run_test() {
  ensure_executable "$dir_test"
  log "Starting test: $dir_test (output -> $TRACE_LOG)"
  # 테스트의 stdout + stderr을 모두 trace.log에 저장
  sudo "$dir_test" >"$TRACE_LOG" 2>&1
  log "Test finished. Output saved to $TRACE_LOG"
}

stop_test() {
  ensure_executable "$dir_stop"
  log "Stoping test: $dir_stop (output -> $STOP_LOG)"
  # 테스트의 stdout + stderr을 모두 stop.log에 저장
  sudo "$dir_stop" >"$STOP_LOG" 2>&1
  log "Test finished. Output saved to $STOP_LOG"
}

on_exit() {
  # 스크립트 종료 시 항상 로거 정리
  stop_loggers || true
}
trap on_exit EXIT INT TERM

# -------- 실행 플로우 --------
measure_once
log "=== PRE: (optional) fill data to namespace2 ==="
/mnt/yeob/tpcc_tools/full_namespace2.sh
sleep 900
measure_once

log "=== PRE: prepare DB ==="
ensure_executable "$dir_prepare"
log "Starting prepare: $dir_prepare (output -> $PREPARE_LOG)"
sudo "$dir_prepare" > "$PREPARE_LOG" 2>&1
log "Prepare finished. Output saved to $PREPARE_LOG"

log "=== PRE: start loggers ==="
start_event_logger
start_waf_logger

log "=== RUN TEST ==="
run_test

# 로거가 마지막 샘플을 남길 시간 약간 부여
sleep 10

log "=== POST: stop loggers ==="
stop_loggers

log "END"

stop_test