#!/usr/bin/env bash
set -euo pipefail
HOST="127.0.0.1"; PORT=3306; USER="root"; DB="tpcc"
GO_TPC_BIN="${GO_TPC_BIN:-/home/dblab/go/bin/go-tpc}"
common=(tpcc --host "$HOST" --port "$PORT" --user "$USER" --db "$DB")

# sudo ./trace_stop_ftrace.sh -o ./trace_out_test_ext4_dblwr >/dev/null || true
# if [[ -f ./trace_out_test_ext4_dblwr/pids.watchers ]]; then
#   while read -r wp; do [[ -n "${wp:-}" ]] && kill "$wp" >/dev/null 2>&1 || true; done < ./trace_out_test_ext4_dblwr/pids.watchers
# fi
# sudo ./trace_postprocess_ftrace_ext4.sh -o ./trace_out_test_ext4_dblwr || true

# python3 ./match_lba_to_ftrace_minimal.py \
#   --csv ./trace_out_test_ext4_dblwr/lba_to_file_data.enriched.csv \
#   --ftrace ./trace_out_test_ext4_dblwr/ftrace.txt \
#   --out ./trace_out_test_ext4_dblwr/lba_to_file_with_cmd.csv || true


# python3 ./rw_counts.py \
#   --csv ./trace_out_test_ext4_dblwr/lba_to_file_with_cmd.csv \
#   --out ./report_ext4_dblwr/rw_counts_by_file_with_unmapped.csv \
#   --include-unmapped || true

# sleep 2

# python3 ./pie_writes_by_basename.py \
#   --counts-csv /mnt/yeob/tpcc_tools/report_ext4_dblwr/rw_counts_by_file_with_unmapped.csv \
#   --out /mnt/yeob/tpcc_tools/report_ext4_dblwr/writes_by_filename_pie.png \
#   --top 20 --include-unmapped || true

# sleep 2

# python3 ./write_bytes_by_file.py \
#   --csv ./trace_out_test_ext4_dblwr/lba_to_file_with_cmd.csv \
#   --out ./report_ext4_dblwr/write_bytes_by_file_issue_mib.png \
#   --action I || true

# sleep 2

# COUNTS=/mnt/yeob/tpcc_tools/report_ext4_dblwr/rw_counts_by_file_with_unmapped.csv
# LBA=/mnt/yeob/tpcc_tools/trace_out_test_ext4_dblwr/lba_to_file_with_cmd.csv
# OUT=/mnt/yeob/tpcc_tools/report_ext4_dblwr

# # CSV를 안전하게 파싱해 NUL로 구분된 경로 리스트 생성 → while 루프로 plot 실행
# while IFS= read -r -d '' p; do
#   if [[ -e "$p" ]]; then
#     echo "Plotting: $p"
#     python3 ./plot_file_write_offsets.py \
#       --csv "$LBA" \
#       --file "$p" \
#       --out-dir "$OUT" || true
#   else
#     echo "Skip (not found): $p" >&2
#   fi
# done < <(python3 - "$COUNTS" <<'PY'
# import csv, sys
# with open(sys.argv[1], newline="") as f:
#     r = csv.DictReader(f)
#     seen = set()
#     for row in r:
#         p = (row.get("path") or "").strip()
#         if not p or p == "[UNMAPPED]": 
#             continue
#         if p in seen: 
#             continue
#         seen.add(p)
#         print(p, end="\0")
# PY )

# ./run_all_offsets.sh "$OUT" "$OUT" -bs 16KiB

echo "==[6/6] cleanup"
"$GO_TPC_BIN" "${common[@]}" cleanup || true
echo "Done."

if [[ -f ./trace_out_test_ext4_dblwr/pids.watchers ]]; then
  while read -r wp; do
    [[ -n "${wp:-}" ]] && kill "$wp" >/dev/null 2>&1 || true
  done < ./trace_out_test_ext4_dblwr/pids.watchers
fi

# if ! pgrep -f 'trace-cmd record' >/dev/null; then
#   rm -f /mnt/mysql_8/raw/ftrace_record.log
#   rm -f /mnt/mysql_8/raw/ftrace_stat.txt
#   rm -f /mnt/mysql_8/raw/ftrace.dat
# else
#   echo "WARNING: trace-cmd still running; not deleting raw files."
# fi

