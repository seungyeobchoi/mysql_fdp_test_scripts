#!/usr/bin/env bash
#
# 사용법:
#   ./check_file_offset.sh <CSV_DIR> <OUT_DIR> [추가 파이썬 옵션...]
#
# 예:
#   ./check_file_offset.sh ./report_ext4 ./out_ext4 -bs 16KiB --style segments

set -euo pipefail

SCRIPT_NAME="$(basename "$0")"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ $# -lt 2 ]]; then
    echo "Usage: $SCRIPT_NAME <CSV_DIR> <OUT_DIR> [python options...]"
    exit 1
fi

CSV_DIR="$1"
OUT_BASE="$2"
shift 2   # 나머지는 전부 파이썬 옵션으로 전달

if [[ ! -d "$CSV_DIR" ]]; then
    echo "CSV directory not found: $CSV_DIR"
    exit 1
fi

mkdir -p "$OUT_BASE"

# offsets_*.csv 목록 가져오기 (없으면 조용히 종료)
shopt -s nullglob
csv_files=( "$CSV_DIR"/offsets_*.csv )

if (( ${#csv_files[@]} == 0 )); then
    echo "No offsets_*.csv files found in: $CSV_DIR"
    exit 0
fi

for csv in "${csv_files[@]}"; do
    base="$(basename "$csv" .csv)"
    outdir="$OUT_BASE/$base"

    echo "== Processing: $csv"
    echo "   Output dir: $outdir"

    mkdir -p "$outdir"

    python3 "$SCRIPT_DIR/plot_blocks_from_offsets_csv.py" \
        --csv "$csv" \
        --out-dir "$outdir" \
        "$@"

    echo "   Done."
    echo ""
done

echo "All CSV files processed."

