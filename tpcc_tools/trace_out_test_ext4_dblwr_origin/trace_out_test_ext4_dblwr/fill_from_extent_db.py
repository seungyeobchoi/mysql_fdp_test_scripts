#!/usr/bin/env python3
# extent_db.tsv schema: inode  dev  path  ts  l0  p0  len  dev_mm  devname
import csv, sys
from bisect import bisect_right
from collections import defaultdict

blkmap = sys.argv[1]
extdb  = sys.argv[2]
outcsv = sys.argv[3]

# 디바이스별 물리 LBA 구간 인덱스 (p0..p0+len-1)
ext_by_dev = defaultdict(list)
starts_by_dev = {}

with open(extdb, newline='') as f:
    for row in csv.reader(f, delimiter='\t'):
        if not row or row[0].startswith('#'):
            continue
        # 인덱스: 0 inode, 1 dev, 2 path, 3 ts, 4 l0, 5 p0, 6 len, 7 dev_mm, 8 devname
        try:
            inode, dev, path, ts = row[0], row[1], row[2], row[3], row[4]
            p0, ln = int(row[5]), int(row[6])
        except Exception:
            continue
        ext_by_dev[dev].append((p0, p0 + ln - 1, inode, dev, path, ts))

# 정렬 + starts 테이블
for d, lst in ext_by_dev.items():
    lst.sort(key=lambda x: x[0])
    starts_by_dev[d] = [e[0] for e in lst]

def lookup(sector, dev_hint=None):
    # dev 힌트가 있으면 해당 디바이스 우선
    if dev_hint and dev_hint in ext_by_dev:
        lst = ext_by_dev[dev_hint]
        starts = starts_by_dev[dev_hint]
        i = bisect_right(starts, sector) - 1
        if i >= 0:
            s, e, ino, dev, path, ts = lst[i]
            if s <= sector <= e:
                return (ino, dev, path, ts)

    # 힌트 실패/없음: 전체 디바이스 순회(최초 일치 1건)
    for d, lst in ext_by_dev.items():
        starts = starts_by_dev[d]
        i = bisect_right(starts, sector) - 1
        if i >= 0:
            s, e, ino, dev, path, ts = lst[i]
            if s <= sector <= e:
                return (ino, dev, path, ts)
    return None

def get_lba_sector(row):
    v = (row.get("lba_start") or "").strip()
    if v.isdigit():
        return int(v)
    for c in ("lba","sector","start_sector","slba","start_lba","start"):
        x = (row.get(c) or "").strip()
        if x.isdigit():
            return int(x)
    for c in ("offset","start_byte","byte_offset"):
        x = (row.get(c) or "").strip()
        if x.isdigit():
            return int(x) // 512
    return None

def get_dev_hint(row):
    for c in ("dev","device","dev_mm","maj_min","maj:min"):
        v = (row.get(c) or "").strip()
        if v:
            return v
    return None

with open(blkmap, newline='') as fin, open(outcsv, 'w', newline='') as fout:
    r = csv.DictReader(fin)
    fields = list(r.fieldnames)
    for extra in ("fallback_inode","fallback_dev","fallback_path","fallback_ts"):
        if extra not in fields:
            fields.append(extra)
    w = csv.DictWriter(fout, fieldnames=fields)
    w.writeheader()

    for row in r:
        lba = get_lba_sector(row)
        dev_hint = get_dev_hint(row)
        if lba is not None:
            hit = lookup(lba, dev_hint)
            if hit:
                row["fallback_inode"], row["fallback_dev"], row["fallback_path"], row["fallback_ts"] = hit
        w.writerow(row)
