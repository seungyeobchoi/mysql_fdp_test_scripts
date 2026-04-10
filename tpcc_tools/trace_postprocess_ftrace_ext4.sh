#!/usr/bin/env bash
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root."; exit 1; }

OUTDIR=""
usage(){ echo "Usage: sudo $0 -o OUTDIR"; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o|--out) OUTDIR="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) echo "Unknown $1"; usage; exit 1;;
  esac
done
[[ -n "$OUTDIR" ]] || { usage; exit 1; }

STATE="$OUTDIR/trace_state.json"
[[ -f "$STATE" ]] || { echo "State not found: $STATE"; exit 1; }

readf(){ grep -o "\"$1\":\s*[^,}]*" "$STATE" | sed -E "s/\"$1\":\s*\"?//; s/\"?$//"; }
DEV="$(readf data_dev)"; FSB="$(readf data_bsize)"
DEV_BASENAME="$(basename "$DEV")"

command -v python3  >/dev/null 2>&1 || { echo "Need python3"; exit 1; }
command -v debugfs  >/dev/null 2>&1 || { echo "Need debugfs (e2fsprogs)"; exit 1; }
command -v trace-cmd >/dev/null 2>&1 || { echo "Need trace-cmd"; exit 1; }

# 1) ftrace 텍스트 -> blkparse풍 텍스트로 변환
#    (LBA=sector, sectors=nbytes/512, time=hh:mm:ss.nnnnnnnnn, action I/C)
cat > "$OUTDIR/parse_ftrace_to_blkparse_ext4.py" <<'PY'
#!/usr/bin/env python3
import re, sys

# 사용: parse_ftrace_to_blkparse_ext4.py <dev_basename> < ftrace.txt > blkparse_data.txt
devb = sys.argv[1] if len(sys.argv) > 1 else ""
MAJ = MIN = None
try:
    with open(f"/sys/class/block/{devb}/dev") as f:
        mm = f.read().strip().split(":")
        MAJ, MIN = int(mm[0]), int(mm[1])
except Exception:
    pass

# --- block 계층 ---
EVT_BLOCK_ISSUE  = re.compile(r'(?:block:)?block_rq_issue:')
TS         = re.compile(r'(?P<sec>\d+)\.(?P<frac>\d+):')
MM         = re.compile(r'\b(\d+),(\d+)\b')
PLUS       = re.compile(r'(\d+)\s*\+\s*(\d+)')
RW_BLK     = re.compile(r'\b([A-Z]{1,3})\b')

# --- sys_enter ---
EVT_SYS_ENTER = re.compile(r'\bsys_enter_(?:pread64|pwrite64|pwrite64_p|read|write)\b')

COMM_PID = re.compile(r'^\s*(?P<comm>.+?)-(?P<pid>\d+)\s+\[')

# --- ib_io allowlist (현재는 모두 허용) ---
def extract_comm_pid(ln):
    m = COMM_PID.search(ln)
    if not m: return None, None
    return m.group("comm"), int(m.group("pid"))

def is_allowed_comm(ln) -> bool:
    return True

# --- 중복 억제 ---
DEDUPE_NS = 1_000_000  # 1ms
last_printed = {}      # key=(maj,min,sector,nsectors,act,rw) -> last_ts_ns
U64_MAX_SECTOR = 18446744073709551615

# --- util ---
def parse_ts_fields(ln):
    m = TS.search(ln)
    if not m: return None, None, None
    sec = int(m.group('sec')); frac = m.group('frac')
    frac_ns = int((frac + '0'*9)[:9])
    total_ns = sec*1_000_000_000 + frac_ns
    hh = total_ns // (3600*1_000_000_000)
    rem = total_ns %  (3600*1_000_000_000)
    mm  = rem // (60*1_000_000_000)
    rem = rem %  (60*1_000_000_000)
    ss  = rem // 1_000_000_000
    ns  = rem %  1_000_000_000
    t_str = f"{hh:02d}:{mm:02d}:{ss:02d}.{ns:09d}"
    return t_str, total_ns, m

def emit_once(act, maj, minr, sector, nsectors, rw, t_str, t_ns, tag):
    if nsectors == 0 or sector == U64_MAX_SECTOR:
        return
    key = (maj, minr, sector, nsectors, act, rw)
    prev = last_printed.get(key)
    if prev is not None and abs(t_ns - prev) <= DEDUPE_NS:
        return
    print(f"{t_str} {act} {maj},{minr} {sector} + {nsectors} 0 {rw} {tag}")
    last_printed[key] = t_ns

def build_blk_tag(rw_token: str) -> str:
    return f"[blk:{rw_token or 'UNK'}]"

# ---------- 패턴 FSM (PID별) ----------
# 상태: IDLE → ENTER → ISSUE → IDLE
fsm = {}  # pid -> {'state': str }

def fsm_reset(pid):
    fsm.pop(pid, None)

def fsm_set(pid, state):
    ent = fsm.get(pid, {})
    ent['state'] = state
    fsm[pid] = ent

def fsm_get_state(pid):
    return fsm.get(pid, {}).get('state', 'IDLE')

# --- main loop ---
for ln in sys.stdin:
    if not is_allowed_comm(ln):
        continue

    comm, pid = extract_comm_pid(ln)
    if pid is None:
        continue

    # 1) sys_enter 로 FSM 갱신
    if EVT_SYS_ENTER.search(ln):
        fsm_set(pid, 'ENTER')
        continue

    # 2) block_rq_issue
    if EVT_BLOCK_ISSUE.search(ln):
        t_str, t_ns, _ = parse_ts_fields(ln)
        if not t_str:
            continue
        act = 'I'
        mmm = MM.search(ln)
        if not mmm:
            continue
        maj, minr = int(mmm.group(1)), int(mmm.group(2))
        if MAJ is not None and (maj != MAJ or minr != MIN):
            continue
        last = None
        for p in PLUS.finditer(ln):
            last = p
        if not last:
            continue
        sector, nsectors = int(last.group(1)), int(last.group(2))
        if nsectors == 0 or sector == U64_MAX_SECTOR:
            continue

        rw = ""
        post = ln[mmm.end():]
        mrw = RW_BLK.search(post)
        if mrw:
            rw = mrw.group(1)
        if 'M' in rw:
            continue

        st = fsm_get_state(pid)
        if st == 'ENTER':
            fsm_reset(pid)
            emit_once(act, maj, minr, sector, nsectors, rw or "", t_str, t_ns, build_blk_tag(rw))
            continue

        emit_once(act, maj, minr, sector, nsectors, rw or "", t_str, t_ns, build_blk_tag(rw))
        continue

PY
chmod +x "$OUTDIR/parse_ftrace_to_blkparse_ext4.py"


python3 "$OUTDIR/parse_ftrace_to_blkparse_ext4.py" "$DEV_BASENAME" \
  < "$OUTDIR/ftrace.txt" > "$OUTDIR/blkparse_data.txt"


# 매핑 (filefrag + ext4 journal)
MAP_PY="$(dirname "$0")/map_with_filefrag.py"
[[ -x "$MAP_PY" ]] || { echo "Missing $MAP_PY"; exit 1; }
command -v filefrag >/dev/null 2>&1 || { echo "Need filefrag (e2fsprogs)"; exit 1; }

# state에서 datadir/device 읽기
if command -v jq >/dev/null 2>&1; then
  DATADIR="$(jq -r .datadir "$STATE")"
  DEV="$(jq -r .data_dev "$STATE")"
else
  DATADIR="$(grep -o '"datadir":\s*"[^"]*' "$STATE" | sed 's/.*"datadir":\s*"//')"
  DEV="$(grep -o '"data_dev":\s*"[^"]*' "$STATE" | sed 's/.*"data_dev":\s*"//')"
fi

echo "Mapping LBAs -> files under $DATADIR (incl. ext4 journal)"
python3 "$MAP_PY" \
  --datadir "$DATADIR" \
  --blkparse "$OUTDIR/blkparse_data.txt" \
  --out "$OUTDIR/lba_to_file_data.csv" || true

echo "Wrote: $OUTDIR/lba_to_file_data.csv"


# 3) FD extents DB 기반 보강 (optional but helpful)
cat > "$OUTDIR/fill_from_extent_db.py" <<'PY'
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
PY
chmod +x "$OUTDIR/fill_from_extent_db.py"

# extent_db.tsv가 있을 때만 보강 수행(없어도 파이프라인 계속 진행)
echo "$OUTDIR/extent_db.tsv"
if [[ -f "$OUTDIR/extent_db.tsv" ]]; then
  python3 "$OUTDIR/fill_from_extent_db.py" \
    "$OUTDIR/lba_to_file_data.csv" \
    "$OUTDIR/extent_db.tsv" \
    "$OUTDIR/lba_to_file_data.enriched.csv" || true
  echo "Wrote: $OUTDIR/lba_to_file_data.enriched.csv (fallback from FD extent DB)"
else
  echo "INFO: $OUTDIR/extent_db.tsv not found; skipping extent-based enrichment."
fi
