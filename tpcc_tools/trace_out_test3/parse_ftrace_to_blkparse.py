#!/usr/bin/env python3
import re, sys

# 사용: parse_ftrace_to_blkparse.py <dev_basename> < ftrace.txt > blkparse_data.txt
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

# --- sys_enter & NVMe (축소된 이벤트셋에 맞춤)
EVT_SYS_ENTER = re.compile(r'\bsys_enter_(?:pread64|pwrite64|read|write)\b')
EVT_NVME_SETUP = re.compile(r'\b(?:nvme:)?nvme_setup_cmd\b')

COMM_PID = re.compile(r'^\s*(?P<comm>.+?)-(?P<pid>\d+)\s+\[')

# --- ib_io allowlist ---
def extract_comm_pid(ln):
    m = COMM_PID.search(ln)
    if not m: return None, None
    return m.group("comm"), int(m.group("pid"))

def is_allowed_comm(ln) -> bool:
    comm, _ = extract_comm_pid(ln)
    return bool(comm and comm.startswith("ib_io"))

DISK       = re.compile(r'\bdisk=([A-Za-z0-9_/.-]+)')

OPCODE_KV  = re.compile(r'\bopcode=(0x[0-9a-fA-F]+|\d+)\b')
SLBA_KV    = re.compile(r'\bslba=(0x[0-9a-fA-F]+|\d+)\b')
NLB_KV     = re.compile(r'\bnlb=(0x[0-9a-fA-F]+|\d+)\b')

CDW10_ARR  = re.compile(r'\bcdw10=ARRAY\[\s*([0-9a-fA-FxX,\s]+?)\s*\]')
CDW10_HEX  = re.compile(r'\bcdw10=(0x[0-9a-fA-F]+)\b')
CDW11_HEX  = re.compile(r'\bcdw11=(0x[0-9a-fA-F]+)\b')
CDW12_HEX  = re.compile(r'\bcdw12=(0x[0-9a-fA-F]+)\b')
CDW13_HEX  = re.compile(r'\bcdw13=(0x[0-9a-fA-F]+)\b')
CDW_HEX    = re.compile(r'0x[0-9a-fA-F]+|[0-9a-fA-F]{2}')

# --- 중복 억제 ---
DEDUPE_NS = 1_000_000  # 1ms
last_printed = {}      # key=(maj,min,sector,nsectors,act,rw) -> last_ts_ns

# LBA size → 섹터 환산
LBA_SIZE = 512
try:
    with open(f"/sys/class/block/{devb}/queue/logical_block_size") as f:
        LBA_SIZE = int(f.read().strip() or "512")
except Exception:
    pass
SECT_PER_LBA = max(1, LBA_SIZE // 512)

# --- 필터 상수 ---
U64_MAX_SECTOR = 18446744073709551615

# --- util ---
def parse_int(val):
    try:
        return int(val, 16) if isinstance(val, str) and val.lower().startswith("0x") else int(val)
    except Exception:
        return None

def le_dword_from_bytes(b0,b1,b2,b3):
    return (b0 & 0xff) | ((b1 & 0xff)<<8) | ((b2 & 0xff)<<16) | ((b3 & 0xff)<<24)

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

def build_nvme_tag(opc: int, pli_val):
    op = "WRITE" if opc == 1 else ("READ" if opc == 2 else f"OP{opc if opc is not None else '?'}")
    return f"[nvme:{op} pli={pli_val if pli_val is not None else '?'}]"

# ---------- 패턴 FSM (PID별) ----------
# 상태: IDLE → ENTER → SETUP → ISSUE → IDLE
# 추가: SETUP_NOENTER (enter 없이 setup 후 바로 뒤 issue 억제)
fsm = {}  # pid -> {'state': str, 'buf': {...} }
SUPPRESS_NOENTER_NS = 5_000_000  # 5ms

def fsm_reset(pid):
    fsm.pop(pid, None)

def fsm_set(pid, state):
    ent = fsm.get(pid, {})
    ent['state'] = state
    fsm[pid] = ent

def fsm_get_state(pid):
    return fsm.get(pid, {}).get('state', 'IDLE')

def fsm_set_buf(pid, buf):
    ent = fsm.get(pid, {})
    ent['buf'] = buf
    fsm[pid] = ent

def fsm_get_buf(pid):
    return fsm.get(pid, {}).get('buf')

def flush_nvme_buf_if_any(pid):
    """ENTER→SETUP 경로에서 패턴이 끊길 때, 버퍼된 NVMe setup을 즉시 출력."""
    buf = fsm_get_buf(pid)
    if not buf:
        return
    emit_once('I', buf['maj'], buf['min'], buf['sector'], buf['nsectors'],
              buf['rw'], buf['t_str'], buf['t_ns'], buf['tag'])
    fsm_reset(pid)

# --- main loop ---
for ln in sys.stdin:
    # ib_io* 만 허용
    if not is_allowed_comm(ln):
        continue

    comm, pid = extract_comm_pid(ln)
    if pid is None:
        continue

    # 1) sys_enter 로 FSM 갱신 (exit 이벤트는 더 이상 없음)
    if EVT_SYS_ENTER.search(ln):
        # 이전에 SETUP까지 갔다면 패턴 실패 → NVMe setup을 즉시 출력
        if fsm_get_state(pid) == 'SETUP':
            flush_nvme_buf_if_any(pid)
        if fsm_get_state(pid) == 'SETUP_NOENTER':
            # noenter 상태는 이미 setup 출력된 상태이므로 그냥 리셋
            fsm_reset(pid)
        fsm_set(pid, 'ENTER')
        continue  # sys_enter_* 자체는 출력 안 함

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

        # 비데이터 / 섹터없음 차단
        if nsectors == 0 or sector == U64_MAX_SECTOR:
            if fsm_get_state(pid) == 'SETUP_NOENTER':
                fsm_reset(pid)
            continue

        rw = ""
        post = ln[mmm.end():]
        mrw = RW_BLK.search(post)
        if mrw:
            rw = mrw.group(1)
        # metadata I/O 제외
        if 'M' in rw:
            continue

        st = fsm_get_state(pid)
        if st == 'SETUP':
            # ENTER→SETUP→ISSUE → issue 출력 (기존 정책 유지)
            fsm_set(pid, 'ISSUE')
            emit_once(act, maj, minr, sector, nsectors, rw or "", t_str, t_ns, build_blk_tag(rw))
            # ISSUE까지 왔으면 트랜잭션 종료
            fsm_reset(pid)
            continue
        elif st == 'SETUP_NOENTER':
            # NOENTER: 바로 앞에 setup을 이미 출력했음 → issue는 억제(윈도우 내)
            buf = fsm_get_buf(pid) or {}
            t_setup = buf.get('t_ns', None)
            if (t_setup is None) or (abs(t_ns - t_setup) <= SUPPRESS_NOENTER_NS):
                fsm_reset(pid)
                continue
            # 너무 멀면 다른 I/O로 보고 정상 출력
            fsm_reset(pid)

        # 일반 출력
        emit_once(act, maj, minr, sector, nsectors, rw or "", t_str, t_ns, build_blk_tag(rw))
        continue

    # 3) NVMe setup_cmd
    if EVT_NVME_SETUP.search(ln):
        # ENTER 경로: setup 버퍼링 → 뒤 issue만 출력
        is_in_enter = (fsm_get_state(pid) == 'ENTER')

        t_str, t_ns, _ = parse_ts_fields(ln)
        if not t_str:
            continue

        md = DISK.search(ln)
        if not md:
            continue
        disk_name = md.group(1).split('/')[-1]
        if devb and disk_name != devb:
            continue

        # 기본 RW 추정(opcode 기반)
        rw = 'WS'
        opc_val = None
        mo = OPCODE_KV.search(ln)
        if mo:
            opc_val = parse_int(mo.group(1))
            if opc_val == 2: rw = 'RS'
            elif opc_val == 1: rw = 'WS'

        # slba / blocks 추출
        slba = None
        blocks = None

        # (A) slba/nlb
        msl = SLBA_KV.search(ln)
        mnl = NLB_KV.search(ln)
        if msl and mnl:
            slba = parse_int(msl.group(1))
            nlb  = parse_int(mnl.group(1))
            if slba is not None and nlb is not None:
                blocks = (nlb + 1)

        # (B) cdw10/11/12 = 0x...
        if slba is None or blocks is None:
            h10 = CDW10_HEX.search(ln); h11 = CDW11_HEX.search(ln); h12 = CDW12_HEX.search(ln); h13 = CDW13_HEX.search(ln)
            if h10 and h11 and h12:
                v10 = parse_int(h10.group(1))
                v11 = parse_int(h11.group(1))
                v12 = parse_int(h12.group(1))
                v13 = parse_int(h13.group(1)) if h13 else None
                if v10 is not None and v11 is not None and v12 is not None:
                    slba = (v11 << 32) | (v10 & 0xffffffff)
                    blocks = ((v12 & 0xffff) + 1)
                    # pli 추출은 있으면 사용
                    pli_val = (v13 >> 16) & 0xffff if v13 is not None else None
                else:
                    pli_val = None
            else:
                pli_val = None
        else:
            pli_val = None

        # (C) cdw10=ARRAY[...]
        if (slba is None or blocks is None):
            ma = CDW10_ARR.search(ln)
            if ma:
                bytes_hex = [x for x in CDW_HEX.findall(ma.group(1))]
                vals = []
                for tok in bytes_hex:
                    v = int(tok, 16)
                    if v > 0xFF:
                        vals.extend([v & 0xFF, (v>>8)&0xFF, (v>>16)&0xFF, (v>>24)&0xFF])
                    else:
                        vals.append(v)
                if len(vals) >= 12:
                    cdw10 = le_dword_from_bytes(vals[0],vals[1],vals[2],vals[3])
                    cdw11 = le_dword_from_bytes(vals[4],vals[5],vals[6],vals[7])
                    cdw12 = le_dword_from_bytes(vals[8],vals[9],vals[10],vals[11])
                    slba  = (cdw11 << 32) | (cdw10 & 0xffffffff)
                    blocks= ((cdw12 & 0xffff) + 1)
                    if len(vals) >= 16:
                        cdw13 = le_dword_from_bytes(vals[12],vals[13],vals[14],vals[15])
                        pli_val = (cdw13 >> 16) & 0xffff
                    else:
                        pli_val = None

        if slba is None or blocks is None:
            continue
        if MAJ is None or MIN is None:
            continue

        sector   = slba * SECT_PER_LBA
        nsectors = blocks * SECT_PER_LBA

        tag = build_nvme_tag(opc_val, pli_val)

        if is_in_enter:
            # setup 억제(버퍼), 뒤 issue에서 출력
            fsm_set(pid, 'SETUP')
            fsm_set_buf(pid, {
                'maj': MAJ, 'min': MIN,
                'sector': sector, 'nsectors': nsectors,
                'rw': rw, 't_str': t_str, 't_ns': t_ns, 'tag': tag
            })
        else:
            # ENTER 없이 setup만 보인 케이스: 지금 I로 출력하고, 직후 issue 억제
            emit_once('I', MAJ, MIN, sector, nsectors, rw, t_str, t_ns, tag)
            fsm_set(pid, 'SETUP_NOENTER')
            fsm_set_buf(pid, {'t_ns': t_ns})  # 억제 윈도우 기준
        continue

    # 그 외 라인은 무시

