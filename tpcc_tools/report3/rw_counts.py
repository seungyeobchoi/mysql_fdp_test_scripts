#!/usr/bin/env python3
import csv, argparse, sys
from collections import defaultdict

ap = argparse.ArgumentParser(
    description="Per-file read/write request count (ISSUE only) with write command breakdown"
)
ap.add_argument("--csv", required=True, help="matched.csv")
ap.add_argument("--out", required=True, help="output csv (e.g., report/rw_counts_by_file.csv)")
ap.add_argument("--include-unmapped", action="store_true", help="include empty path (UNMAPPED)")
args = ap.parse_args()

with open(args.csv, newline="") as f:
    r = csv.reader(f)
    hdr = next(r)
    idx = {h: i for i, h in enumerate(hdr)}

    def gi(name, default=None):
        return idx.get(name, default)

    i_path = gi("path")
    i_rw = gi("rw")
    i_act = gi("action")
    i_cmd = gi("command_type")

    counts = {}
    for row in r:
        # ISSUE만 집계
        act = row[i_act].strip().upper() if i_act is not None and row[i_act] else ""
        if act != "I":
            continue

        path = row[i_path].strip() if i_path is not None else ""
        if not path:
            if not args.include_unmapped:
                continue
            path = "[UNMAPPED]"

        rw = row[i_rw].strip().upper() if i_rw is not None and row[i_rw] else ""
        cmd = (row[i_cmd].strip().lower() if i_cmd is not None and row[i_cmd] else "")

        if path not in counts:
            counts[path] = defaultdict(int)

        # RW 종류별 카운트
        if rw.startswith("R"):
            counts[path]["reads"] += 1
            counts[path]["total"] += 1
        elif rw.startswith("W"):
            counts[path]["writes"] += 1
            counts[path]["total"] += 1
            # 커맨드 타입별 카운트 (WRITE만)
            if "pwrite" in cmd:
                print("DEBUG writes_pwrite:", row, file=sys.stderr)  # <- 이 줄 추가
                counts[path]["writes_pwrite"] += 1
            elif "io_submit" in cmd or "libaio" in cmd:
                counts[path]["writes_libaio"] += 1
            elif "io_uring" in cmd:
                counts[path]["writes_io_uring"] += 1
            elif "nvme_setup_cmd" in cmd:
                counts[path]["writes_ioctl_nvme"] += 1
            else:
                print("other command:", row)
                counts[path]["writes_other"] += 1

# 기본 필드 순서
fieldnames = [
    "path",
    "read_count",
    "write_count",
    "total_count",
    "write_pwrite",
    "write_libaio",
    "write_io_uring",
    "write_ioctl_nvme",
    "write_other",
]

rows = []
for p, v in counts.items():
    rows.append(
        [
            p,
            v.get("reads", 0),
            v.get("writes", 0),
            v.get("total", 0),
            v.get("writes_pwrite", 0),
            v.get("writes_libaio", 0),
            v.get("writes_io_uring", 0),
            v.get("writes_ioctl_nvme", 0),
            v.get("writes_other", 0),
        ]
    )

rows.sort(key=lambda x: x[3], reverse=True)

with open(args.out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(fieldnames)
    w.writerows(rows)

print(f"Wrote: {args.out}", file=sys.stderr)
