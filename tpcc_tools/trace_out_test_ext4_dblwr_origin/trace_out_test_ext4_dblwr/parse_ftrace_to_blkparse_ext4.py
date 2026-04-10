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

