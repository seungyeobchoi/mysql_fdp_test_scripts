#!/usr/bin/env python3
import csv,sys,subprocess,math,os,re

# ① 디바이스/데이터디렉터리
dev = "/dev/nvme3n1"
datadir = "/mnt/fdp"

# ② 섹터/FS블록 크기 자동 감지 → spf(=fs블록 당 섹터 수)
try:
    sec_sz = int(open(f"/sys/class/block/{os.path.basename(dev)}/queue/logical_block_size").read().strip())
except Exception:
    sec_sz = 512
st = os.statvfs(datadir)
fsb = st.f_frsize or st.f_bsize or 4096
spf = max(1, fsb // sec_sz)

# ③ 저널 inode 자동 감지(없으면 8로 폴백)
try:
    out = subprocess.check_output(["tune2fs","-l",dev], text=True, stderr=subprocess.DEVNULL)
    m = re.search(r"Journal inode:\s*(\d+)", out)
    JINO = int(m.group(1)) if m else 8
except Exception:
    JINO = 8

inp = sys.argv[1]
outp = sys.argv[2]

r = csv.reader(open(inp, newline=""))
w = csv.writer(open(outp, "w", newline=""))

hdr = next(r)
w.writerow(hdr + ["tag"])

# 🔹 FS 블록 → 태그 결과 캐시
block_cache = {}

def icheck_tag(fsblk:int) -> str:
    """debugfs icheck 결과를 캐시하여 반복 호출 방지"""
    if fsblk in block_cache:
        return block_cache[fsblk]
    try:
        out = subprocess.check_output(
            ["debugfs","-R",f"icheck {fsblk}", dev],
            text=True, stderr=subprocess.DEVNULL
        )
    except Exception:
        block_cache[fsblk] = "UNKNOWN"
        return "UNKNOWN"

    tag = "FS_METADATA_OR_FREE"
    for ln in out.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("debugfs:"):
            continue
        parts = ln.split()
        if len(parts)>=2 and parts[0].isdigit() and parts[1].isdigit():
            ino = int(parts[1])
            tag = "EXT4_JOURNAL" if ino == JINO else f"UNEXPECTED_INODE_{ino}"
            break
    block_cache[fsblk] = tag
    return tag

rows = 0
unmapped = 0
for row in r:
    rows += 1
    # 진행상황 (5k 행마다)
    if rows % 5000 == 0:
        print(f"[annotate] processed={rows} unmapped={unmapped} cache={len(block_cache)}", file=sys.stderr)

    path = row[8] if len(row) > 8 else ""
    if path:
        w.writerow(row + ["FILE"])
        continue

    # unmapped 케이스만 debugfs 조회 (캐시 사용)
    try:
        lba = int(row[2]); nsec = int(row[3])
    except Exception:
        w.writerow(row + ["UNKNOWN"])
        continue

    fsblk = lba // spf
    tag = icheck_tag(fsblk)
    unmapped += 1
    w.writerow(row + [tag])

print(f"[annotate] done: rows={rows}, unmapped={unmapped}, unique_blocks={len(block_cache)}", file=sys.stderr)
