#!/usr/bin/env python3
import re, sys, csv, os

if not (3 <= len(sys.argv) <= 5):
    print(f"Usage: {sys.argv[0]} ftrace.txt out.csv [datadir] [mysqld_pid]", file=sys.stderr)
    sys.exit(1)

src = sys.argv[1]
dst = sys.argv[2]
datadir = sys.argv[3] if len(sys.argv) >= 4 and sys.argv[3] else None
mysqld_pid_arg = sys.argv[4] if len(sys.argv) >= 5 and sys.argv[4] else None

if datadir:
    datadir = datadir.rstrip("/") + "/"

# ----- 1) /proc/<pid>/fd 기반 fd -> path 매핑 (메인 mysqld pid 하나만 사용) -----
main_fd_map = {}  # fd:int -> path:str

def build_fd_map_for_pid(pid_str: str):
    global main_fd_map
    try:
        pid = int(pid_str)
    except (TypeError, ValueError):
        return
    proc_fd_dir = f"/proc/{pid}/fd"
    if not os.path.isdir(proc_fd_dir):
        print(f"WARN: {proc_fd_dir} not found; path mapping may be empty.", file=sys.stderr)
        return
    m = {}
    for name in os.listdir(proc_fd_dir):
        if not name.isdigit():
            continue
        fd = int(name)
        try:
            target = os.readlink(os.path.join(proc_fd_dir, name))
        except OSError:
            continue
        # 소켓, anon_inode 등은 스킵
        if target.startswith("socket:[") or target.startswith("anon_inode:"):
            continue
        # "/mnt/fdp/mysql/ib_logfile0 (deleted)" 형태 처리
        if " (deleted)" in target:
            target = target.split(" (deleted)", 1)[0]
        m[fd] = target
    main_fd_map = m
    print(f"INFO: built fd map for mysqld pid {pid}: {len(m)} entries", file=sys.stderr)

if mysqld_pid_arg:
    build_fd_map_for_pid(mysqld_pid_arg)

# ----- 2) ftrace 라인 파서 -----
COMM_PID = re.compile(r'^\s*(?P<comm>.+?)-(?P<pid>\d+)\s+\[')

TS = re.compile(
    r'\s(?P<sec>\d+)\.(?P<frac>\d+):\s+sys_enter_(?P<ev>pwrite64_p|pwrite64)\b'
)

HEX_OR_DEC = r'(0x[0-9a-fA-F]+|\d+)'

RE_FD   = re.compile(r'\bfd:\s*'    + HEX_OR_DEC)
RE_CNT  = re.compile(r'\bcount:\s*' + HEX_OR_DEC)
RE_OFF  = re.compile(r'\bpos:\s*'   + HEX_OR_DEC)
RE_PLI  = re.compile(r'\bpli:\s*'   + HEX_OR_DEC)

def parse_int(s: str) -> int:
    if s.lower().startswith("0x"):
        return int(s, 16)
    return int(s, 10)

def lookup_path(pid: int, fd: int) -> str:
    """스레드 pid는 무시하고, 메인 mysqld pid의 fd 테이블만 사용."""
    if not main_fd_map:
        return ""
    return main_fd_map.get(fd, "")

def parse_line(ln):
    if "sys_enter_pwrite64" not in ln:
        return None

    mcp = COMM_PID.search(ln)
    if not mcp:
        return None
    comm = mcp.group("comm").strip()
    pid = int(mcp.group("pid"))

    mts = TS.search(ln)
    if not mts:
        return None

    sec  = int(mts.group("sec"))
    frac = mts.group("frac")
    ev   = mts.group("ev")

    ns = int((frac + "0"*9)[:9])
    t_sec = sec + ns / 1e9

    fd = None
    cnt = None
    off = None
    pli_val = None

    tail = ln[mts.end():]

    m = RE_FD.search(tail)
    if m: fd = parse_int(m.group(1))

    m = RE_CNT.search(tail)
    if m: cnt = parse_int(m.group(1))

    m = RE_OFF.search(tail)
    if m: off = parse_int(m.group(1))

    if ev == "pwrite64_p":
        m = RE_PLI.search(tail)
        if m:
            pli_val = parse_int(m.group(1))

    if fd is None or cnt is None or off is None:
        return None

    path = lookup_path(pid, fd)

    if datadir and not path:
        return None

    # datadir 필터: path가 있고 datadir도 있으면 prefix 아닌 건 버림
    if datadir and path and not path.startswith(datadir):
        return None

    pli_str = "None" if pli_val is None else str(pli_val)

    return {
        "time_sec": f"{t_sec:.9f}",
        "comm": comm,
        "pid": str(pid),
        "fd": str(fd),
        "bytes": str(cnt),
        "offset_bytes": str(off),
        "pli": pli_str,
        "event": ev,
        "path": path,
    }

rows = []
with open(src, "r", errors="replace") as f:
    for ln in f:
        rec = parse_line(ln)
        if rec:
            rows.append(rec)

if not rows:
    print("WARN: no sys_enter_pwrite64(_p) events parsed (after mapping/filter).", file=sys.stderr)

os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
with open(dst, "w", newline="") as fo:
    fieldnames = [
        "time_sec", "comm", "pid", "fd",
        "bytes", "offset_bytes",
        "pli", "event", "path"
    ]
    w = csv.DictWriter(fo, fieldnames=fieldnames)
    w.writeheader()
    for r in rows:
        w.writerow(r)

print(f"Wrote: {dst} (events={len(rows)})", file=sys.stderr)
