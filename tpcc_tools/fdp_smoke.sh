#!/bin/bash
# ===== 설정 =====
ERRDIR="${ERRDIR:-/mnt/mysql_8/mysql_ext4_log}"      # ← cnf의 로그/바이너리 위치 베이스
DATADIR="${DATADIR:-/mnt/fdp/mysql}"               # ← cnf: datadir
SOCKET="${SOCKET:-/tmp/mysql_ext4.sock}"      # ← cnf: socket
#SOCKET="${SOCKET:-/tmp/mysql.sock}"
PIDFILE="${PIDFILE:-/tmp/mysqld.pid}"        # ← cnf: pid-file

BUILD_DIR="${BUILD_DIR:-/home/dblab/mysql_fdp_build/fdp-ext4}"
#BUILD_DIR="${BUILD_DIR:-/home/dblab/mysql_build}"
MYSQLD_BIN="${MYSQLD_BIN:-$BUILD_DIR/bin/mysqld}"
MYSQLADMIN_BIN="${MYSQLADMIN_BIN:-$BUILD_DIR/bin/mysqladmin}"
MYSQL_BIN="${MYSQL_BIN:-$BUILD_DIR/bin/mysql}"

MYSQL_CNF="${MYSQL_CNF:-/mnt/yeob/tpcc_tools/ext4.cnf}"
#MYSQL_CNF="${MYSQL_CNF:-/mnt/yeob/tpcc_tools/ext4_origin.cnf}"
BASEDIR="${BASEDIR:-/home/dblab/mysql_fdp_build/fdp-ext4}"   # ← cnf: basedir
#BASEDIR="${BUILD_DIR:-/home/dblab/mysql_build}"
PLUGIN_DIR="${PLUGIN_DIR:-$BASEDIR/lib/plugin}"
RUN_USER="${RUN_USER:-dblab}"
CLEAN_SOCKET="${CLEAN_SOCKET:-false}"
USE_DEFAULTS_FILE="${USE_DEFAULTS_FILE:-true}"

SQL_FILE="${1:-./fdp_smoke.sql}"

# 에러로그 파일명은 cnf와 동일 경로/이름로
ERRLOG="${ERRLOG:-$ERRDIR/mysqld.err}"       # ← cnf: log-error
INITLOG="${INITLOG:-$ERRDIR/init.err}"

mkdir -p "$ERRDIR" "$ERRDIR/innodb_log"

# 기존 파일/심볼릭 제거
rm -f "$ERRDIR/mysqld.err" "$ERRDIR/init.err"

# 빈 파일 새로 생성 (RUN_USER 소유로)
sudo -u "$RUN_USER" bash -c ": > '$ERRLOG'; : > '$INITLOG'"

# 권한 정리
chown "$RUN_USER:$RUN_USER" "$ERRLOG" "$INITLOG"
chmod 0644 "$ERRLOG" "$INITLOG"

echo "== Target datadir: $DATADIR"
echo "== mysqld:        $MYSQLD_BIN"
echo "== mysqladmin:    $MYSQLADMIN_BIN"
echo "== mysql(client): $MYSQL_BIN"
echo "== my.cnf:        $MYSQL_CNF (USE_DEFAULTS_FILE=$USE_DEFAULTS_FILE)"
echo "== run user:      $RUN_USER"
echo

# 0) 가드
command -v "$MYSQLD_BIN" >/dev/null || { echo "mysqld not found: $MYSQLD_BIN"; exit 1; }
command -v "$MYSQLADMIN_BIN" >/dev/null || { echo "mysqladmin not found: $MYSQLADMIN_BIN"; exit 1; }
command -v "$MYSQL_BIN" >/dev/null || { echo "mysql client not found: $MYSQL_BIN"; exit 1; }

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
  fi
else
  echo "INFO: 소켓 없음 → 강제 종료만 시도"
  pkill -9 mysqld || true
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
# 안전하게 과거 파일/디렉터리 제거 (없어도 OK)
sudo rm -rf \
  "$ERRDIR/innodb_log/#innodb_redo" \
  "$ERRDIR/innodb_log/#innodb_temp" \
  "$ERRDIR/innodb_log/#ib_lru_dump" \
  "$ERRDIR/innodb_log/ib_logfile0" \
  "$ERRDIR/innodb_log/ib_logfile1" \
  "$ERRDIR/innodb_log/ib_logfile2" \
  "$ERRDIR/innodb_log/ib_logfile3" 2>/dev/null || true
sudo chown -R "$RUN_USER:$RUN_USER" "$ERRDIR/innodb_log"

# 4) 권한 정리
echo "== Fix ownership to $RUN_USER"
sudo chown -R "$RUN_USER:$RUN_USER" "$DATADIR"

# 5) Initialize (insecure)  -- 초기화 로그도 타임스탬프 파일에 남김
echo "== Initializing datadir (--initialize-insecure) as $RUN_USER"
set +e
sudo -u "$RUN_USER" "$MYSQLD_BIN" \
  --defaults-file="$MYSQL_CNF" \
  --initialize-insecure \
  --socket="$SOCKET" \
  --log-error="$INITLOG"
rc_init=$?
set -e

# # 5) Initialize (insecure)  -- 초기화 로그도 타임스탬프 파일에 남김
# echo "== Initializing datadir (--initialize-insecure) as $RUN_USER"

# # 초기화 한정 튜닝 (끝나고 기동할 땐 cnf의 원래 값 사용)
# INIT_TUNE_OPTS=(
#   --innodb-buffer-pool-size=1G
#   --innodb-buffer-pool-instances=1
#   --innodb-log-file-size=256M
#   --innodb-undo-tablespaces=1
#   --innodb-flush-log-at-trx-commit=2
#   --innodb-flush-method=O_DIRECT_NO_FSYNC
# )

# # 2시간 타임아웃: 2h 지나면 TERM 보내고, 30초 뒤에도 끝나지 않으면 KILL
# set +e
# timeout --signal=TERM --kill-after=30s 30m \
#   sudo -u "$RUN_USER" "$MYSQLD_BIN" \
#     --defaults-file="$MYSQL_CNF" \
#     --initialize-insecure \
#     --socket="$SOCKET" \
#     --loose-innodb_fdp_enable=OFF \
#     --log-error="$INITLOG" \
#     "${INIT_TUNE_OPTS[@]}"
# rc_init=$?
# set -e

# # 결과 처리
# if [[ $rc_init -eq 124 ]]; then
#   echo "ERROR: initialize 타임아웃(2h). mysqld를 종료합니다."
#   pkill -TERM mysqld 2>/dev/null || true
#   sleep 3
#   pkill -KILL mysqld 2>/dev/null || true
#   echo "----- init.err (tail) -----"; tail -n 200 "$INITLOG" || true
#   exit 1
# elif [[ $rc_init -ne 0 ]]; then
#   echo "ERROR: initialize 실패(rc=$rc_init). init 로그 확인: $INITLOG"
#   echo "----- init.err (tail) -----"; tail -n 200 "$INITLOG" || true
#   exit 1
# fi



if [[ $rc_init -ne 0 ]]; then
  echo "ERROR: initialize 실패. init 로그 확인: $INITLOG"
  echo "----- init.err (tail) -----"; tail -n 120 "$INITLOG" || true
  exit 1
fi

# 6) 기동 (이번 런의 메인 에러로그를 명시적으로 지정)
echo "== Starting mysqld as $RUN_USER"
nohup sudo -u "$RUN_USER" "$MYSQLD_BIN" \
  --defaults-file="$MYSQL_CNF" \
  --log_error_verbosity=3 \
  --log-error="$ERRLOG" \
  >/dev/null 2>&1 &

# nohup sudo -u "$RUN_USER" "$MYSQLD_BIN" \
#   --defaults-file="$MYSQL_CNF" \
#   --loose-innodb_fdp_enable=OFF \
#   --log_error_verbosity=3 \
#   --log-error="$ERRLOG" >/dev/null 2>&1 &

# 6.5) 헬스체크(최대 30초 대기)
echo "== Waiting mysqld to be alive"
for i in {1..30}; do
  if "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping 2>/dev/null | grep -q "mysqld is alive"; then
    echo "OK: mysqld is alive"
    break
  fi
  sleep 1
done
if ! "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot ping 2>/dev/null | grep -q "mysqld is alive"; then
  echo "ERROR: mysqld ping 실패. 로그 확인: $INITLOG, $ERRLOG"
  echo "----- init.err (tail) -----"; tail -n 80 "$INITLOG" || true
  echo "----- mysqld.err (tail) -----"; tail -n 120 "$ERRLOG" || true
  exit 1
fi

echo "== Raising log_error_verbosity to 3"
"$MYSQL_BIN" -S "$SOCKET" -uroot -e "SET GLOBAL log_error_verbosity=3;"

echo "== Done. 새로 초기화된 datadir: $DATADIR"
echo "   root@localhost (비번 없음)으로 접속 가능합니다:"
echo "     $BUILD_DIR/bin/mysql -S $SOCKET -uroot -e 'SELECT VERSION();'"

# ====== FDP smoke ======

# 워크로드 실행 (외부 SQL 파일)
echo "== Running workload from $SQL_FILE =="
"$MYSQL_BIN" -S "$SOCKET" -uroot < "$SQL_FILE"

# 읽기 검증 (정상적으로 읽히는지 체크)
expected_nrows=128
nrows="$("$MYSQL_BIN" -S "$SOCKET" -uroot -N -B -e "SELECT COUNT(*) FROM fdp_smoke.t;")" || nrows=""
echo "READ CHECK: nrows=$nrows (expected $expected_nrows)"
if [[ "$nrows" = "$expected_nrows" ]]; then
  echo "READ CHECK RESULT: PASS"
else
  echo "READ CHECK RESULT: FAIL"
  echo "----- 에러 로그 tail -----"; tail -n 120 "$ERRLOG" || true
fi

# ==== FDP runtime log snapshot ====
LOG="${LOG:-$ERRLOG}"

echo
echo "==== FDP runtime log snapshot ===="

echo
echo "== FDP boot/device (latest) =="
grep -F "FDP boot"    "$LOG" | tail -n 10 || true
grep -F "FDP backend" "$LOG" | tail -n 10 || true

echo
echo "== FDP registration (latest 10) =="
grep -F "FDP register" "$LOG" | tail -n 5 || true

echo
echo "==== /FDP runtime log snapshot ===="
