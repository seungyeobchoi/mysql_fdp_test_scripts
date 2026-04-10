#!/usr/bin/env bash
set -euo pipefail
HOST="127.0.0.1"; PORT=3306; USER="root"; DB="tpcc"
GO_TPC_BIN="${GO_TPC_BIN:-/home/dblab/go/bin/go-tpc}"
common=(tpcc --host "$HOST" --port "$PORT" --user "$USER" --db "$DB")

# sudo ./trace_stop_ftrace_pwrite.sh -o ./trace_out_test_ext4_1 >/dev/null || true
# if [[ -f ./trace_out_test_ext4_1/pids.watchers ]]; then
#   while read -r wp; do [[ -n "${wp:-}" ]] && kill "$wp" >/dev/null 2>&1 || true; done < ./trace_out_test_ext4_1/pids.watchers
# fi
# sudo ./trace_postprocess_ftrace_pwrite.sh -o ./trace_out_test_ext4_1 || true



echo "==[6/6] cleanup"
"$GO_TPC_BIN" "${common[@]}" cleanup || true
echo "Done."

if [[ -f ./trace_out_test_ext4_1/pids.watchers ]]; then
  while read -r wp; do
    [[ -n "${wp:-}" ]] && kill "$wp" >/dev/null 2>&1 || true
  done < ./trace_out_test_ext4_1/pids.watchers
fi

# if ! pgrep -f 'trace-cmd record' >/dev/null; then
#   rm -f /mnt/mysql_8/raw/ftrace_record.log
#   rm -f /mnt/mysql_8/raw/ftrace_stat.txt
#   rm -f /mnt/mysql_8/raw/ftrace.dat
# else
#   echo "WARNING: trace-cmd still running; not deleting raw files."
# fi

