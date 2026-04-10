#!/usr/bin/env bash
set -euo pipefail
HOST="127.0.0.1"; PORT=3306; USER="root"; DB="tpcc"
WAREHOUSES=1000; 
# WAREHOUSES=10; 
THREADS=896; RUNTIME="25200s"; SOCKET="/tmp/mysql_ext4_3.sock"; SKIP_CHECK=1
BUILD_DIR="${BUILD_DIR:-/home/dblab/mysql_fdp_build/fdp-ext4_3}"
DATADIR="${DATADIR:-/mnt/fdp}"
MYSQLD_BIN="${MYSQLD_BIN:-$BUILD_DIR/bin/mysqld}"
MYSQL_BIN="${MYSQL_BIN:-$BUILD_DIR/bin/mysql}"
MYSQLADMIN_BIN="${MYSQLADMIN_BIN:-$BUILD_DIR/bin/mysqladmin}"
GO_TPC_BIN="${GO_TPC_BIN:-/home/dblab/go/bin/go-tpc}"
MYSQL_CNF_PRE="${MYSQL_CNF_PRE:-/mnt/yeob/tpcc_tools/ext4_3_pre.cnf}"
MYSQL_CNF="${MYSQL_CNF:-/mnt/yeob/tpcc_tools/ext4_3.cnf}"
ERRDIR="${ERRDIR:-/mnt/mysql_8/mysql_ext4_3_log}" 
ERRLOG="${ERRLOG:-$ERRDIR/mysqld.err}"       # ← cnf: log-error
INITLOG="${INITLOG:-$ERRDIR/init.err}"
RUN_USER="${RUN_USER:-dblab}"
CLEAN_SOCKET="${CLEAN_SOCKET:-false}"
PIDFILE="${PIDFILE:-/tmp/mysqld_ext4_3.pid}"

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

# 0) 가드
command -v "$MYSQLD_BIN" >/dev/null || { echo "mysqld not found: $MYSQLD_BIN"; exit 1; }
command -v "$MYSQLADMIN_BIN" >/dev/null || { echo "mysqladmin not found: $MYSQLADMIN_BIN"; exit 1; }
command -v "$MYSQL_BIN" >/dev/null || { echo "mysql client not found: $MYSQL_BIN"; exit 1; }
command -v python3 >/dev/null || { echo "python3 not found"; exit 1; }

# 1) mysqld 정리 종료
if [[ -S "$SOCKET" ]]; then
  echo "== Stopping mysqld via mysqladmin …"
  set +e
  "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot shutdown
  rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "WARN: mysqladmin shutdown 실패 → 강제 종료 시도"
    pkill -9 mysqld || true
    rm -f "$PIDFILE" || true
  fi
else
  echo "INFO: 소켓 없음 → 강제 종료만 시도"
  pkill -9 mysqld || true
  rm -f "$PIDFILE" || true
fi


# 2) 소켓/임시파일 정리(옵션)
if [[ "$CLEAN_SOCKET" == "true" ]]; then
  echo "== Cleaning socket/tmp"
  rm -f "$SOCKET" "$SOCKET.lock" || true
  rm -rf /tmp/mysql_* /tmp/#sql* 2>/dev/null || true
fi

# 3) 데이터디렉토리 wipe (lost+found 보존)
echo "== Wiping datadir contents (preserve lost+found)"
sudo mkdir -p "$DATADIR"
sudo find "$DATADIR" -mindepth 1 -maxdepth 1 ! -name 'lost+found' -exec sudo rm -rf {} +

echo "== Cleaning InnoDB redo/log directory (required for --initialize)"
sudo mkdir -p "$ERRDIR/innodb_log"
sudo rm -rf \
  "$ERRDIR/init.err" \
  "$ERRDIR/mysqld.err" \
  "$ERRDIR/innodb_log/#innodb_redo" \
  "$ERRDIR/innodb_log/#innodb_temp" \
  "$ERRDIR/innodb_log/#ib_lru_dump" \
  "$ERRDIR/innodb_log/ib_logfile0" \
  "$ERRDIR/innodb_log/ib_logfile1" \
  "$ERRDIR/innodb_log/ib_logfile2" \
  "$ERRDIR/innodb_log/ib_logfile3" 2>/dev/null || true
sudo chown -R "$RUN_USER:$RUN_USER" "$ERRDIR"

# 4) 권한 정리
echo "== Fix ownership to $RUN_USER"
sudo chown -R "$RUN_USER:$RUN_USER" "$DATADIR"

# 5) Initialize (insecure)
echo "== Initializing datadir (--initialize-insecure) as $RUN_USER"
set +e
sudo -u "$RUN_USER" "$MYSQLD_BIN" \
  --defaults-file="$MYSQL_CNF_PRE" \
  --initialize-insecure \
  --socket="$SOCKET" \
  --loose-innodb_fdp_enable=OFF \
  --log-error="$INITLOG"
rc_init=$?
set -e

# 6) Start mysqld with CNF and wait until ready
echo "== Starting mysqld with $MYSQL_CNF_PRE (daemonize)"
set +e
sudo -u "$RUN_USER" "$MYSQLD_BIN" \
  --defaults-file="$MYSQL_CNF_PRE" \
  --daemonize \
  --pid-file="$PIDFILE"
rc_start=$?
set -e
if [[ $rc_start -ne 0 ]]; then
  echo "ERROR: mysqld start failed (rc=$rc_start)"
  echo "== tail init log =="
  tail -n 200 "$INITLOG" 2>/dev/null || true
  exit 1
fi

echo "== Waiting for mysqld to accept connections on $SOCKET"
for i in {1..60}; do
  if "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping >/dev/null 2>&1; then
    echo "mysqld is alive"
    break
  fi
  sleep 1
done

# 최종 확인 (실패 시 에러 로그 보여주고 종료)
if ! "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping >/dev/null 2>&1; then
  echo "ERROR: mysqld did not become ready in time"
  echo "== tail mysqld.err =="
  # CNF의 log-error 경로와 맞춰주세요 (예: /mnt/yeob/mysql_fdp/mysqld.err)
  tail -n 200 "$ERRDIR/mysqld.err" 2>/dev/null || true
  echo "== tail init log =="
  tail -n 200 "$INITLOG" 2>/dev/null || true
  exit 1
fi


mysql_exec(){ "$MYSQL_BIN" -S "$SOCKET" -u"$USER" -e "$1"; }
common=(tpcc --host "$HOST" --port "$PORT" --user "$USER" --db "$DB")

echo "==[1/6] DROP & CREATE $DB"
mysql_exec "DROP DATABASE IF EXISTS \`$DB\`; CREATE DATABASE \`$DB\`;"

echo "==[2/6] cleanup"
"$GO_TPC_BIN" "${common[@]}" cleanup || true

echo "==[3/6] prepare (w=$WAREHOUSES)"
"$GO_TPC_BIN" "${common[@]}" prepare --warehouses "$WAREHOUSES" --no-check

# if [[ $SKIP_CHECK -eq 1 ]]; then
#   echo "==[4/6] check"
#   "$GO_TPC_BIN" "${common[@]}" check --warehouses "$WAREHOUSES"
# else
#   echo "==[4/6] (skip check)"
# fi

echo "==[4/6] prepare 완료 → mysqld를 내렸다가 CNF 변경 후 재시작"

echo "== Stopping mysqld before switching CNF …"
set +e
"$MYSQLADMIN_BIN" -S "$SOCKET" -uroot shutdown
rc_shutdown=$?
set -e

if [[ $rc_shutdown -ne 0 ]]; then
  echo "WARN: mysqladmin shutdown 실패 → 강제 종료 시도"
  pkill -9 mysqld || true
  rm -f "$PIDFILE" || true
fi

echo "==[5/6] Starting mysqld with $MYSQL_CNF (for test run)"
set +e
sudo -u "$RUN_USER" "$MYSQLD_BIN" \
  --defaults-file="$MYSQL_CNF" \
  --daemonize \
  --pid-file="$PIDFILE"
rc_start2=$?
set -e

if [[ $rc_start2 -ne 0 ]]; then
  echo "ERROR: mysqld restart (with $MYSQL_CNF) failed (rc=$rc_start2)"
  echo "== tail mysqld.err from ERRDIR =="
  tail -n 200 "$ERRDIR/mysqld.err" 2>/dev/null || true
  exit 1
fi

echo "== Waiting for mysqld (CNF=$MYSQL_CNF) to accept connections on $SOCKET"
for i in {1..60}; do
  if "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping >/dev/null 2>&1; then
    echo "mysqld (CNF=$MYSQL_CNF) is alive"
    break
  fi
  sleep 1
done

if ! "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping >/dev/null 2>&1; then
  echo "ERROR: mysqld (CNF=$MYSQL_CNF) did not become ready in time"
  echo "== tail mysqld.err (after restart) =="
  tail -n 200 "$ERRDIR/mysqld.err" 2>/dev/null || true
  exit 1
fi

echo "==[6/6] df -h (after CNF switch)"
df -h