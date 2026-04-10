#!/usr/bin/env python3
# match_lba_to_ftrace_comm_select.py
# 규칙:
#  - 전역 제외: sys_enter_ioctl, sys_exit_ioctl, block_rq_issue, block_rq_complete, nvme_sq
#  - CSV row의 comm에 'blk' 포함 시: syscalls만 사용 (nvme 제외)
#  - CSV row의 comm에 'nvme' 포함 시: nvme만 사용 (syscall 제외)
#  - 그 외: syscalls + nvme 둘 다 고려하여 과거 최근 이벤트 선택
#  - 추가: ftrace 이벤트의 comm은 화이트리스트(ib_io*)만 허용
# 출력 컬럼:
#  time,action,lba_start,sectors,pid,comm,
#  extent_start_sector,inode,path,rw,command_type,pli

import re, csv, argparse
from math import inf

RE_ANYLINE = re.compile(r"""
^\s*
(?P<comm>.+?)-(?P<pid>\d+)\s+
\[(?P<cpu>\d+)\]\s+
(?P<ts>\d+\.\d+):
\s+
(?P<evt>\w+):\s+
(?P<body>.*)$
""", re.X)

# sys_enter_pwrite64_p 본문에서 pli: 0x00000000 파싱용
RE_PLI_SYSCALL = re.compile(r'\bpli:\s*0x([0-9a-fA-F]+)')

# nvme_setup_cmd 의 cdw10=ARRAY[...] 에서 PLI 파싱용
RE_CDW10 = re.compile(r'cdw10=ARRAY\[(.*?)\]')


# 전역 제외 이벤트
EXCLUDE_EVENTS = {
    'block_rq_issue'
}

# syscall 후보
SYSCALL_EVENTS = (
    'sys_enter_read','sys_enter_write',
    'sys_enter_pread64','sys_enter_pwrite64',
    'sys_enter_pwrite64_p', 'sys_enter_io_submit',
)

WRITE_SYSCALLS = {'sys_enter_write','sys_enter_pwrite64', 'sys_enter_pwrite64_p'}
READ_SYSCALLS  = {'sys_enter_read','sys_enter_pread64'}

# nvme 후보
NVME_EVENTS = ('nvme_setup_cmd',)

# ✅ 화이트리스트(지금은 비활성화 상태로 전체 허용)
ALLOW_COMM_PATTERNS = [r'^ib_io', r'^ib_pg_flush']
_ALLOW_COMM_REGEXES = [re.compile(p) for p in ALLOW_COMM_PATTERNS]

def _comm_allowed(comm: str) -> bool:
    # 필요하면 화이트리스트 쓰도록 다시 켜면 됨
    # c = (comm or '').strip()
    # for rx in _ALLOW_COMM_REGEXES:
    #     if rx.search(c):
    #         return True
    # return False
    return True

def parse_pli_from_nvme_body(body: str):
    """
    nvme_setup_cmd 한 줄에서 cdw10=ARRAY[...] 부분을 찾아
    cdw13 의 상위 16비트(b14,b15)를 PLI로 추출한다.
    (vals[12..15] → cdw13, PLI = vals[14] + (vals[15]<<8))
    """
    m = RE_CDW10.search(body)
    if not m:
        return None

    arr_str = m.group(1)
    # "00, 85, 3e, 00, ..." -> ["00","85","3e",...]
    parts = [x.strip() for x in arr_str.split(',') if x.strip()]
    # cdw10..cdw13 까지 최소 16바이트 필요
    if len(parts) < 16:
        return None

    try:
        # b12..b15 가 cdw13 (LE)
        b14 = int(parts[14], 16)
        b15 = int(parts[15], 16)
    except ValueError:
        return None

    pli = b14 | (b15 << 8)
    return pli

def parse_ftrace(ftrace_path):
    """
    ftrace 텍스트를 파싱해 네 개의 타임라인을 만든다.
      - tl_sys_all   : 모든 syscall
      - tl_sys_read  : 읽기 계열만
      - tl_sys_write : 쓰기 계열만
      - tl_nvme      : nvme_setup_cmd (PLI 포함)
    (모두 ts 오름차순 정렬)
    """
    tl_sys_all = []
    tl_sys_read = []
    tl_sys_write = []
    tl_nvme = []

    with open(ftrace_path, 'r', errors='ignore') as f:
        for line in f:
            m = RE_ANYLINE.match(line)
            if not m:
                continue
            ts   = float(m.group('ts'))
            evt  = m.group('evt')
            comm = m.group('comm').strip()
            body = m.group('body')

            # 전역 이벤트 제외
            if evt in EXCLUDE_EVENTS:
                continue

            # comm 필터
            if not _comm_allowed(comm):
                continue

            if evt in SYSCALL_EVENTS:
                rec = {'ts': ts, 'evt': evt, 'comm': comm}

                # sys_enter_pwrite64_p 인 경우 pli 파싱
                if evt == 'sys_enter_pwrite64_p':
                    mpli = RE_PLI_SYSCALL.search(body)
                    if mpli:
                        try:
                            pli_val = int(mpli.group(1), 16)
                            rec['pli'] = pli_val
                        except ValueError:
                            pass

                tl_sys_all.append(rec)
                if evt in READ_SYSCALLS:
                    tl_sys_read.append(rec)
                elif evt in WRITE_SYSCALLS:
                    tl_sys_write.append(rec)
                continue

            if evt in NVME_EVENTS:
                rec = {'ts': ts, 'evt': evt, 'comm': comm}
                pli_nv = parse_pli_from_nvme_body(body)
                if pli_nv is not None:
                    rec['pli'] = pli_nv
                tl_nvme.append(rec)
                continue

            # 기타 이벤트 무시
            continue

    tl_sys_all.sort(key=lambda e: e['ts'])
    tl_sys_read.sort(key=lambda e: e['ts'])
    tl_sys_write.sort(key=lambda e: e['ts'])
    tl_nvme.sort(key=lambda e: e['ts'])
    return tl_sys_all, tl_sys_read, tl_sys_write, tl_nvme

def nearest_past(events, ts_target):
    """이벤트 리스트(시간 정렬)에서 ts_target 이전(미래 금지) 중 가장 가까운 이벤트"""
    if not events:
        return None
    best = None
    lo, hi = 0, len(events)-1
    while lo <= hi:
        mid = (lo+hi)//2
        if events[mid]['ts'] <= ts_target:
            best = events[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best

def nearest_future(events, ts_target):
    """이벤트 리스트(시간 정렬)에서 ts_target 이후(과거 금지) 중 가장 가까운 이벤트"""
    if not events:
        return None
    best = None
    lo, hi = 0, len(events)-1
    while lo <= hi:
        mid = (lo+hi)//2
        if events[mid]['ts'] >= ts_target:
            best = events[mid]
            hi = mid - 1
            best = events[mid]
        else:
            lo = mid + 1
    return best

def pick_best(ts_target, *candidates):
    """여러 후보 이벤트 중 ts_target 이전이며 가장 가까운 것을 선택"""
    best_ev, best_dt = None, inf
    for ev in candidates:
        if not ev:
            continue
        dt = ts_target - ev['ts']
        if 0 <= dt < best_dt:
            best_ev, best_dt = ev, dt
    return best_ev

def parse_csv_ts(ts_str):
    # 예: "986:34:50.562185000" -> 초(float)
    h, m, s = ts_str.split(':')
    return int(h)*3600 + int(m)*60 + float(s)

def _row_is_write(row_rw: str) -> bool:
    rw = (row_rw or '').strip().upper()
    # W, WS 등을 모두 쓰기 취급
    return rw.startswith('W')

def _row_is_read(row_rw: str) -> bool:
    rw = (row_rw or '').strip().upper()
    return rw.startswith('R')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv', required=True, help='lab_to_file_data.enriched.csv')
    ap.add_argument('--ftrace', required=True, help='trace-cmd report 텍스트')
    ap.add_argument('--out', default='matched.csv')
    args = ap.parse_args()

    tl_sys_all, tl_sys_read, tl_sys_write, tl_nvme = parse_ftrace(args.ftrace)

    out_fields = [
        'time','action','lba_start','sectors','pid','comm',
        'extent_start_sector','inode','path','rw','command_type','pli'
    ]
    out_rows = []

    with open(args.csv, newline='') as f:
        rdr = csv.DictReader(f)
        for row in rdr:
            # 입력 CSV에는 pli가 없으니 기본 ''로 채움
            out = {k: row.get(k, '') for k in out_fields}
            out['command_type'] = ''
            out['pli'] = ''

            try:
                ts_s = parse_csv_ts(row.get('time',''))
            except Exception:
                out_rows.append(out)
                continue

            comm_csv = (row.get('comm','') or '')
            row_rw   = row.get('rw','')

            # 선택 로직
            if 'blk' in comm_csv:
                # blk 케이스: CSV의 rw에 맞춰 읽기/쓰기 일치시키기
                ev = None
                if _row_is_write(row_rw):
                    ev = nearest_past(tl_sys_write, ts_s) or nearest_past(tl_sys_all, ts_s)
                elif _row_is_read(row_rw):
                    ev = nearest_past(tl_sys_read, ts_s) or nearest_past(tl_sys_all, ts_s)
                else:
                    ev = nearest_past(tl_sys_all, ts_s)

            elif 'nvme' in comm_csv:
                # syscalls 제외, nvme만
                ev = nearest_past(tl_nvme, ts_s)
            else:
                # 둘 다 고려 → 각각에서 최근 과거 하나씩 뽑아 더 가까운 쪽을 선택
                ev_sys  = nearest_past(tl_sys_all, ts_s)
                ev_nvme = nearest_past(tl_nvme, ts_s)
                ev = pick_best(ts_s, ev_sys, ev_nvme)

            if ev:
                out['command_type'] = ev['evt']

                # 1) sys_enter_pwrite64_p 에서 직접 파싱한 pli
                if 'pli' in ev:
                    out['pli'] = str(ev['pli'])

                # 2) sys_enter_io_submit 인 경우 → 바로 아래 nvme_setup_cmd 의 pli 사용
                elif ev['evt'] == 'sys_enter_io_submit':
                    nv = nearest_future(tl_nvme, ev['ts'])
                    if nv and 'pli' in nv:
                        out['pli'] = str(nv['pli'])

            out_rows.append(out)

    with open(args.out, 'w', newline='') as g:
        w = csv.DictWriter(g, fieldnames=out_fields)
        w.writeheader()
        w.writerows(out_rows)

    print(f"[OK] wrote {args.out} (rows={len(out_rows)})")

if __name__ == '__main__':
    main()
