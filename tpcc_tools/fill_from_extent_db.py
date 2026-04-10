#!/usr/bin/env python3
import csv, sys
from bisect import bisect_right

blkmap = sys.argv[1]   # lba_to_file_data.csv
extdb  = sys.argv[2]   # extent_db.tsv
outcsv = sys.argv[3]   # lba_to_file_data.enriched.csv

# extent_db.tsv columns:
# inode, dev, -, path, ts, start, length, dev_mm, devname
extents = []
with open(extdb, newline='') as f:
    r = csv.reader(f, delimiter='\t')
    for row in r:
        if not row or row[0].startswith('#'):
            continue
        try:
            inode  = row[0]
            dev    = row[1].strip()                 # "259:8"
            path   = row[3]
            ts     = row[4]
            start  = int(row[5])                    # sectors (filefrag -b512)
            length = int(row[6])                    # sectors
            end    = start + length - 1
        except Exception:
            continue
        extents.append((start, end, inode, dev, path, ts))

extents.sort(key=lambda x: x[0])
starts = [e[0] for e in extents]

def lookup(sector):
    i = bisect_right(starts, sector) - 1
    if i >= 0:
        s,e,ino,dev,path,ts = extents[i]
        if s <= sector <= e:
            return (ino, dev, path, ts)
    return None

def get_lba_sector(row):
    # 우리 CSV는 lba_start 컬럼을 사용
    v = (row.get("lba_start") or "").strip()
    if v.isdigit():
        return int(v)
    # 안전망: 혹시 다른 이름이 들어온 경우 대비
    for c in ("lba", "sector", "start_sector", "slba", "start_lba", "start"):
        if c in row and row[c].strip().isdigit():
            return int(row[c].strip())
    # byte 단위 후보가 온 경우(거의 없겠지만)
    for c in ("offset", "start_byte", "byte_offset"):
        if c in row and row[c].strip().isdigit():
            return int(row[c].strip()) // 512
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
        if lba is not None:
            hit = lookup(lba)
            if hit:
                ino, dev, pth, ts = hit
                # 항상 보강: 현재 path와 달라도 fallback_*에 기록
                row["fallback_inode"] = ino
                row["fallback_dev"]   = dev
                row["fallback_path"]  = pth
                row["fallback_ts"]    = ts
        w.writerow(row)
