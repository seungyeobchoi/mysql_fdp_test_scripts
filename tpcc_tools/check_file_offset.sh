#!/usr/bin/env bash

# 사용법:
#   ./run_all_offsets.sh <CSV_DIR> <OUT_DIR> [추가 파이썬 옵션...]
#
# 예:
#   ./run_all_offsets.sh /mnt/logs /mnt/out -bs 16KiB --style segments

set -e

CSV_DIR="$1"
OUT_BASE="$2"
shift 2   # 나머지는 파이썬 옵션으로 전달됨

if [[ -z "$CSV_DIR" || -z "$OUT_BASE" ]]; then
    echo "Usage: $0 <CSV_DIR> <OUT_DIR> [python options...]"
    exit 1
fi

if [[ ! -d "$CSV_DIR" ]]; then
    echo "CSV directory not found: $CSV_DIR"
    exit 1
fi

mkdir -p "$OUT_BASE"

# offsets_*.csv 대상 처리
for csv in "$CSV_DIR"/offsets_*.csv; do
    [[ -e "$csv" ]] || continue   # 파일 없으면 skip

    base=$(basename "$csv" .csv)
    outdir=$OUT_BASE

    echo "== Processing: $csv"
    echo "   Output dir: $outdir"

    python3 plot_blocks_from_offsets_csv.py \
        --csv "$csv" \
        --out-dir "$outdir" \
        "$@"

    echo "   Done."
    echo ""
done

echo "All CSV files processed."

