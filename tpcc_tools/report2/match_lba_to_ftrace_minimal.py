#!/usr/bin/env python3
# match_lba_to_ftrace_comm_select.py
# 규칙:
#  - 전역 제외: sys_enter_ioctl, sys_exit_ioctl, block_rq_issue, block_rq_complete, nvme_sq
#  - CSV row의 comm에 'blk' 포함 시: syscalls만 사용 (nvme 제외)
#  - CSV row의 comm에 'nvme' 포함 시: nvme만 사용 (syscall 제외)
#  - 그 외: syscalls + nvme 둘 다 고려하여 과거 최근 이벤트 선택
#  - 추가: ftrace 이벤트의 comm이 DENY_COMM_PATTERNS 중 하나라도 매치되면 제외
# 출력 컬럼:
#  time,action,lba_start,sectors,pid,comm,extent_start_sector,inode,path,rw,command_type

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

# 전역 제외 이벤트
EXCLUDE_EVENTS = {
    'sys_enter_ioctl', 'sys_exit_ioctl',
    'block_rq_issue', 'block_rq_complete',
    'nvme_sq',
}

# syscall 후보
SYSCALL_EVENTS = (
    'sys_enter_read','sys_enter_write',
    'sys_enter_pread64','sys_enter_pwrite64',
    'sys_enter_preadv2','sys_enter_pwritev2',
    'sys_enter_io_submit','sys_enter_io_uring_enter',
)

# nvme 후보
NVME_EVENTS = ('nvme_setup_cmd','nvme_complete_rq')

# 추가 제외: ftrace 라인의 comm(스레드명) 패턴 필터
DENY_COMM_PATTERNS = [
    r'^<idle>$',
    r'^<\.\.\.>$',
    r'^kworker',
    r'^ksoftirqd/',
    r'^rcu_preempt$',
    r'^jbd2/',
    r'^irq/',
    r'^cpuhp/',
    r'^mm_percpu_wq$',
    r'^ata', r'^scsi',
    r'^bioset', r'^cryptd',
    r'^netns',
    r'^loop\d*',
    r'^dm-',
    r'^md\d+',
    r'^raid\d',
    r'^go-tpc',
    r'^ib_log',
]
_DENY_COMM_REGEXES = [re.compile(p) for p in DENY_COMM_PATTERNS]

def _comm_denied(comm: str) -> bool:
    c = (comm or '').strip()
    for rx in _DENY_COMM_REGEXES:
        if rx.search(c):
            return True
    return False

def parse_ftrace(ftrace_path):
    """
    ftrace 텍스트를 파싱해 두 개의 타임라인을 만든다.
      - tl_sys: syscalls만 (DENY_COMM_PATTERNS 통과한 것만)
      - tl_nvme: nvme만    (DENY_COMM_PATTERNS 통과한 것만)
    (둘 다 ts 오름차순 정렬)
    """
    tl_sys = []
    tl_nvme = []

    with open(ftrace_path, 'r', errors='ignore') as f:
        for line in f:
            m = RE_ANYLINE.match(line)
            if not m:
                continue
            ts   = float(m.group('ts'))
            evt  = m.group('evt')
            comm = m.group('comm').strip()

            # 전역 이벤트 제외
            if evt in EXCLUDE_EVENTS:
                continue

            # comm 블랙리스트 제외
            if _comm_denied(comm):
                continue

            if evt in SYSCALL_EVENTS:
                tl_sys.append({'ts': ts, 'evt': evt, 'comm': comm})
                continue

            if evt in NVME_EVENTS:
                tl_nvme.append({'ts': ts, 'evt': evt, 'comm': comm})
                continue

            # 기타 이벤트 무시
            continue

    tl_sys.sort(key=lambda e: e['ts'])
    tl_nvme.sort(key=lambda e: e['ts'])
    return tl_sys, tl_nvme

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

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv', required=True, help='lab_to_file_data.enriched.csv')
    ap.add_argument('--ftrace', required=True, help='trace-cmd report 텍스트')
    ap.add_argument('--out', default='matched.csv')
    args = ap.parse_args()

    tl_sys, tl_nvme = parse_ftrace(args.ftrace)

    out_fields = [
        'time','action','lba_start','sectors','pid','comm',
        'extent_start_sector','inode','path','rw','command_type'
    ]
    out_rows = []

    with open(args.csv, newline='') as f:
        rdr = csv.DictReader(f)
        for row in rdr:
            out = {k: row.get(k, '') for k in out_fields}
            out['command_type'] = ''

            try:
                ts_s = parse_csv_ts(row.get('time',''))
            except Exception:
                out_rows.append(out)
                continue

            comm_csv = (row.get('comm','') or '')

            # 선택 로직
            if 'blk' in comm_csv:
                # nvme 제외, syscalls만
                ev = nearest_past(tl_sys, ts_s)
            elif 'nvme' in comm_csv:
                # syscalls 제외, nvme만
                ev = nearest_past(tl_nvme, ts_s)
            else:
                # 둘 다 고려 → 각각에서 최근 과거 하나씩 뽑아 더 가까운 쪽을 선택
                ev_sys  = nearest_past(tl_sys, ts_s)
                ev_nvme = nearest_past(tl_nvme, ts_s)
                ev = pick_best(ts_s, ev_sys, ev_nvme)

            if ev:
                out['command_type'] = ev['evt']

            out_rows.append(out)

    with open(args.out, 'w', newline='') as g:
        w = csv.DictWriter(g, fieldnames=out_fields)
        w.writeheader()
        w.writerows(out_rows)

    print(f"[OK] wrote {args.out} (rows={len(out_rows)})")

if __name__ == '__main__':
    main()
