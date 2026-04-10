#!/usr/bin/env python3
import argparse, os, re, subprocess, sys, csv, bisect
from pathlib import Path

# blkparse-like: "H+:MM:SS.nnnnnnnnn A maj,min sector + sectors pid [comm]"
BP_RE = re.compile(
    r'^(?P<time>\d+:\d{2}:\d{2}\.\d{9})\s+'
    r'(?P<act>\S+)\s+'
    r'(?P<maj>\d+),(?P<min>\d+)\s+'
    r'(?P<sector>\d+)\s+\+\s+(?P<sectors>\d+)\s+'
    r'(?P<pid>\d+)'
    r'(?:\s+(?P<rw>[A-Z]{1,3}))?\s+'
    r'\[(?P<comm>.*)\]\s*$'
)

# filefrag -e -v -b512 출력의 typical 라인:
# "  0: 0..255: 2048..2303: 256"
FF_RE = re.compile(r'^\s*\d+:\s+\d+\.\.\d+:\s+(?P<phys_start>\d+)\.\.(?P<phys_end>\d+):\s+(?P<len>\d+)')

def sh(cmd):
    return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL)

def list_files(root):
    for dp, dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            try:
                st = os.lstat(p)
                if not os.path.islink(p) and os.path.isfile(p):
                    yield p, st.st_ino
            except FileNotFoundError:
                continue

def extents_of(path):
    out = sh(["filefrag", "-e", "-v", "-b512", path])
    exts = []
    for ln in out.splitlines():
        s = ln.strip()
        # 라인 예: "0: 0..7: 524288..524295: 8 ..."  (콜론 3개 이상)
        if not s or ':' not in s: 
            continue
        parts = [p.strip() for p in s.split(':')]
        if len(parts) < 4:
            continue
        # parts[2] = "phys_start..phys_end", parts[3] = "len [flags...]"
        phys = parts[2]
        if '..' not in phys:
            continue
        try:
            ps, pe = phys.split('..', 1)
            ps = int(ps); pe = int(pe)
            # len은 parts[3]의 첫 토큰
            ln_tok = parts[3].split()[0]
            ln_sect = int(ln_tok)
        except ValueError:
            continue
        # filefrag는 보통 pe = ps + len - 1 이므로 end를 반열린구간으로 저장
        exts.append((ps, ps + ln_sect))
    return exts

def build_extent_index(datadir):
    idx_starts = []   # 정렬된 시작 섹터
    idx_entries = []  # (start, end, inode, path)
    total_files = 0
    for p, ino in list_files(datadir):
        total_files += 1
        try:
            exts = extents_of(p)
        except subprocess.CalledProcessError:
            continue
        for (s,e) in exts:
            idx_starts.append(s)
            idx_entries.append((s,e,ino,p))
    # 시작 섹터 기준 정렬
    order = sorted(range(len(idx_starts)), key=idx_starts.__getitem__)
    idx_starts = [idx_starts[i] for i in order]
    idx_entries = [idx_entries[i] for i in order]
    return idx_starts, idx_entries, total_files

def query_extents(idx_starts, idx_entries, lba, nsectors):
    # [lba, lba+nsectors) 와 겹치는 엔트리 반환
    L = lba
    R = lba + nsectors
    res = []
    i = bisect.bisect_left(idx_starts, L)
    # i-1부터도 겹칠 수 있으니 한 칸 뒤로
    if i>0: i -= 1
    N = len(idx_entries)
    while i < N:
        s,e,ino,p = idx_entries[i]
        if s >= R: break
        if e > L and s < R:
            res.append((s,e,ino,p))
        i += 1
    return res

def main():
    ap = argparse.ArgumentParser(description="Map LBA ranges to files using filefrag extents (fast).")
    ap.add_argument("--datadir", required=True, help="MySQL datadir (root of files to map)")
    ap.add_argument("--blkparse", required=True, help="blkparse-like text (from ftrace converter)")
    ap.add_argument("--out", required=True, help="CSV output")
    args = ap.parse_args()

    # 의존성 체크
    try:
        sh(["filefrag", "-V"])
    except Exception:
        print("Need filefrag (e2fsprogs). Try: sudo apt-get install -y e2fsprogs", file=sys.stderr)
        sys.exit(1)

    datadir = os.path.abspath(args.datadir)
    print(f"Building extent index from {datadir} ...", file=sys.stderr)
    idx_starts, idx_entries, total_files = build_extent_index(datadir)
    print(f"Indexed {len(idx_entries)} extents from {total_files} files.", file=sys.stderr)

    rows = []
    with open(args.blkparse) as f:
        for ln in f:
            m = BP_RE.match(ln.strip())
            if not m: continue
            g = m.groupdict()
            t=g["time"]; act=g["act"]; lba=int(g["sector"]); nsectors=int(g["sectors"])
            pid=int(g["pid"]); comm=g["comm"]
            # 겹치는 파일 extents 조회
            hits = query_extents(idx_starts, idx_entries, lba, nsectors)
            rw = g.get("rw","") or ""
            if not hits:
                rows.append([t,act,lba,nsectors,pid,comm,"","", "", rw])
                
            else:
                for s,e,ino,p in hits:
                    rows.append([t,act,lba,nsectors,pid,comm,s,ino,p, rw])

    with open(args.out,"w",newline="") as out:
        w=csv.writer(out)
        w.writerow(["time","action","lba_start","sectors","pid","comm","extent_start_sector","inode","path","rw"])
        w.writerows(rows)
    print(f"Wrote {len(rows)} rows to {args.out}", file=sys.stderr)

if __name__ == "__main__":
    main()
