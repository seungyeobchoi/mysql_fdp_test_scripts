#!/usr/bin/env python3
import csv, collections, sys, os, re

csv_path = sys.argv[1]

# 파일별 호출 수, PLI별 호출 수
by_file = collections.Counter()
by_pli  = collections.Counter()

# path에서 우리가 기대하는 pli를 다시 계산해서 비교 (optional)
def calc_pli_py(path: str) -> int:
    base = -1
    if path and "0.dblwr" in path:
        base = 6
    elif path and "1.dblwr" in path:
        base = 1
    elif path and "undo" in path:
        base = 6
    elif path and "ibdata1" in path:
        base = 0
    elif path and "mysql.ibd" in path:
        base = 0
    elif path and "warehouse" in path:
        base = 0
    elif path and "district" in path:
        base = 0
    elif path and "customer" in path:
        base = 3
    elif path and "orders" in path:
        base = 4
    elif path and "new_order" in path:
        base = 0
    elif path and "order_line" in path:
        base = 5
    elif path and "history" in path:
        base = 0
    elif path and "stock" in path:
        base = 2
    elif path and "item" in path:
        base = 0
    if base >= 0:
        return base
    return 0

with open(csv_path, newline="") as f:
    r = csv.DictReader(f)
    for row in r:
        path = row.get("path") or row.get("file") or ""
        pli  = int(row.get("pli", "0"))

        by_file[path] += 1
        by_pli[pli]   += 1

        # 기대 PLI와 실제 PLI가 다른 row가 있는지 체크
        expect = calc_pli_py(path)
        if expect != pli:
            # 필요하면 이런 mismatch를 따로 세도 됨
            pass

print("=== calls per file ===")
for p, c in by_file.most_common():
    print(f"{c:10d}  {p}")

print("\n=== calls per PLI ===")
for pli, c in sorted(by_pli.items()):
    print(f"PLI {pli}: {c}")

