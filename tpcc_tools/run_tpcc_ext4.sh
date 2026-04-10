#!/usr/bin/env bash
set -euo pipefail
HOST="127.0.0.1"; PORT=3306; USER="root"; DB="tpcc"
WAREHOUSES=1000; 
# WAREHOUSES=10; 
THREADS=640; 
RUNTIME="252000s"; 
# RUNTIME="60s"; 
SOCKET="/tmp/mysql_ext4.sock";
SKIP_CHECK=1
BUILD_DIR="${BUILD_DIR:-/home/dblab/mysql_fdp_build/fdp-ext4}"
DATADIR="${DATADIR:-/mnt/fdp}"
MYSQLD_BIN="${MYSQLD_BIN:-$BUILD_DIR/bin/mysqld}"
MYSQL_BIN="${MYSQL_BIN:-$BUILD_DIR/bin/mysql}"
MYSQLADMIN_BIN="${MYSQLADMIN_BIN:-$BUILD_DIR/bin/mysqladmin}"
GO_TPC_BIN="${GO_TPC_BIN:-/home/dblab/go/bin/go-tpc}"
MYSQL_CNF="${MYSQL_CNF:-/mnt/yeob/tpcc_tools/ext4.cnf}"
ERRDIR="${ERRDIR:-/mnt/mysql_8/mysql_ext4_log}" 
ERRLOG="${ERRLOG:-$ERRDIR/mysqld.err}"       # ← cnf: log-error
INITLOG="${INITLOG:-$ERRDIR/init.err}"
RUN_USER="${RUN_USER:-dblab}"
CLEAN_SOCKET="${CLEAN_SOCKET:-false}"
PIDFILE="${PIDFILE:-/tmp/mysqld_ext4.pid}"

usage(){ cat <<USG
Usage: $0 [options]
  -H/--host HOST  -P/--port PORT  -S/--socket PATH  -u/--user USER
  -d/--db DB  -w/--warehouses N  -c/--threads N  -T/--time DUR  --check
USG
}
while [[ $# -gt 0 ]]; do case "$1" in
  -H|--host) HOST="$2"; shift 2;; -P|--port) PORT="$2"; shift 2;;
  -S|--socket) SOCKET="$2"; shift 2;; -u|--user) USER="$2"; shift 2;;
  -w|--warehouses) WAREHOUSES="$2"; shift 2;; -c|--threads) THREADS="$2"; shift 2;;
  -T|--time) RUNTIME="$2"; shift 2;; --check) SKIP_CHECK=0; shift;;
  -h|--help) usage; exit 0;; *) echo "Unknown $1"; usage; exit 1;;
esac; done
[[ -x "$MYSQL_BIN" ]] || { echo "MYSQL_BIN not exec: $MYSQL_BIN"; exit 1; }
[[ -x "$GO_TPC_BIN" ]] || { echo "GO_TPC_BIN not exec: $GO_TPC_BIN"; exit 1; }

mysql_exec(){ "$MYSQL_BIN" -S "$SOCKET" -u"$USER" -e "$1"; }
common=(tpcc --host "$HOST" --port "$PORT" --user "$USER" --db "$DB")

# sudo ./trace_start_ftrace_ext4.sh --datadir "$DATADIR" -o ./trace_out_test_ext4
# === FD extents watcher 실행 (mysqld PID가 잡힌 뒤) ===
# PID=$(pgrep -xo mysqld)
# if [[ -n "$PID" ]]; then
#   echo "== Starting watch_fd_extents.sh (PID=$PID)"
#   sudo bash ./trace_out_test_ext4/watch_fd_extents.sh ./trace_out_test_ext4 "$PID" "$DATADIR" \
#     > ./trace_out_test_ext4/watch_fd_extents.stdout \
#     2> ./trace_out_test_ext4/watch_fd_extents.stderr & echo $! >> ./trace_out_test_ext4/pids.watchers
# else
#   echo "WARN: mysqld PID not found after startup; watch_fd_extents.sh not started."
# fi
sleep 5
GO_TPC_LOG=/mnt/yeob/trace_ext4.log

# 1) go-tpc(+timeout)를 백그라운드로 실행
set +e
(
  timeout --kill-after=600s "$RUNTIME" \
    "$GO_TPC_BIN" "${common[@]}" run \
    --warehouses "$WAREHOUSES" --threads "$THREADS" --time "$RUNTIME"
) &
TPC_PID=$!


# 2) Error 1114 watcher
MAX_ERR=3
SLEEP_SEC=20   # ← 20초마다 체크

echo "== watcher: waiting for Error 1114 to appear $MAX_ERR times..."

while kill -0 "$TPC_PID" 2>/dev/null; do
  # Error 1114 전체 카운트 (orders, order_line 전부 포함)
  COUNT_1114=$(grep -c "Error 1114" "$GO_TPC_LOG" 2>/dev/null || echo 0)

  if (( COUNT_1114 >= MAX_ERR )); then
    echo "== watcher: Detected Error 1114 $COUNT_1114 times → sending SIGINT to go-tpc (pid=$TPC_PID)"
    # Ctrl+C와 같은 신호(SIGINT)로 종료 요청
    kill -s INT "$TPC_PID" 2>/dev/null || true
    # timeout/go-tpc 종료 대기
    wait "$TPC_PID" 2>/dev/null || true
    echo "== watcher: exiting with 1114"
    exit 1114
  fi

  sleep "$SLEEP_SEC"
done

# 3) go-tpc가 자연 종료된 경우 exit code 그대로 반환
wait "$TPC_PID"
RC=$?
set -e
echo "go-tpc run exit code: $RC"
exit "$RC"
