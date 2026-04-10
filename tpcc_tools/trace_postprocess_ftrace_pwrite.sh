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

command -v python3  >/dev/null 2>&1 || { echo "Need python3"; exit 1; }

FTRACE_TXT="$OUTDIR/ftrace.txt"
[[ -f "$FTRACE_TXT" ]] || { echo "Missing $FTRACE_TXT (run trace_stop_ftrace.sh first)"; exit 1; }

# trace_state.json에서 datadir 가져오기 (없으면 빈 문자열)
DATADIR=""
MYSQLD_PID=""
if command -v jq >/dev/null 2>&1; then
  DATADIR="$(jq -r '.datadir // ""' "$STATE" 2>/dev/null || echo "")"
  MYSQLD_PID="$(jq -r '.pids.mysqld // ""' "$STATE" 2>/dev/null || echo "")"
fi

# ================================
# 1) ftrace.txt → pwrite64p_events.csv
# ================================
cat > "$OUTDIR/parse_pwrite64p_to_csv.py" <<'PY'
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
PY
chmod +x "$OUTDIR/parse_pwrite64p_to_csv.py"

EVENT_CSV="$OUTDIR/pwrite64p_events.csv"
python3 "$OUTDIR/parse_pwrite64p_to_csv.py" \
  "$FTRACE_TXT" "$EVENT_CSV" "$DATADIR" "$MYSQLD_PID"

# ================================
# 2) pwrite64p_events.csv → 통계/그림
# ================================
cat > "$OUTDIR/summarize_pwrite64p_stats.py" <<'PY'
#!/usr/bin/env python3
import csv, sys, os, math
from collections import defaultdict, Counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def fmt_bytes(b: int) -> str:
    if b >= (1<<30): return f"{b/(1<<30):.2f} GiB"
    if b >= (1<<20): return f"{b/(1<<20):.2f} MiB"
    if b >= (1<<10): return f"{b/(1<<10):.2f} KiB"
    return f"{b} B"

def percentile(data, p):
    if not data: return float("nan")
    s = sorted(data)
    k = (len(s)-1) * (p/100.0)
    f = math.floor(k); c = math.ceil(k)
    if f == c: return s[int(k)]
    d0 = s[f] * (c-k)
    d1 = s[c] * (k-f)
    return d0 + d1

def sanitize_path_for_filename(path: str) -> str:
    """파일 경로를 csv 파일명에 쓸 수 있게 치환"""
    if not path:
        return "unknown"
    # 앞의 / 제거 후 /, 공백, 콤마 정도만 치환
    s = path.lstrip("/")
    for ch in ["/", " ", ","]:
        s = s.replace(ch, "_")
    return s or "unknown"

if not (3 <= len(sys.argv) <= 4):
    print(f"Usage: {sys.argv[0]} events.csv out_dir [datadir]", file=sys.stderr)
    sys.exit(1)

csv_path = sys.argv[1]
out_dir  = sys.argv[2]
datadir = sys.argv[3] if len(sys.argv) >= 4 and sys.argv[3] else None
if datadir:
    datadir = datadir.rstrip("/") + "/"

os.makedirs(out_dir, exist_ok=True)

if not os.path.exists(csv_path):
    print(f"CSV not found: {csv_path}", file=sys.stderr)
    sys.exit(1)

events = []
with open(csv_path, newline="") as f:
    r = csv.DictReader(f)
    for row in r:
        try:
            ts = float(row["time_sec"])
            pid = int(row["pid"])
            fd  = int(row["fd"])
            n   = int(row["bytes"])
            off = int(row["offset_bytes"])
            ev  = (row.get("event") or "").strip() or "pwrite64_p"
            pli_str = (row.get("pli") or "").strip()
            if pli_str == "None" or pli_str == "":
                pli = None
            else:
                try:
                    pli = int(pli_str)
                except ValueError:
                    pli = None
            path = (row.get("path") or "").strip()
        except Exception:
            continue

        # datadir 필터 한 번 더 (혹시 CSV를 다른 곳에서 재사용할 때를 대비)
        if datadir and path and not path.startswith(datadir):
            continue

        # key: 통계 그룹은 path 기준, path 없으면 pid+fd
        key = path if path else f"pid{pid}_fd{fd}"
        events.append((ts, key, path, pid, fd, n, off, pli, ev))

if not events:
    print("No events found in CSV after filtering.", file=sys.stderr)
    sys.exit(0)

# ---- 전체 통계 ----
sizes = [e[5] for e in events]
total_calls = len(events)
total_bytes = int(sum(sizes))

mean_b   = sum(sizes) / total_calls
median_b = percentile(sizes, 50)
p90_b    = percentile(sizes, 90)
p99_b    = percentile(sizes, 99)
min_b    = min(sizes)
max_b    = max(sizes)

event_counts = Counter(e[8] for e in events)
pli_counts   = Counter(e[7] for e in events if e[7] is not None)

by_key_sizes = defaultdict(list)
by_key_plis  = defaultdict(list)
by_key_path  = {}

for ts, key, path, pid, fd, n, off, pli, ev in events:
    by_key_sizes[key].append(n)
    if pli is not None:
        by_key_plis[key].append(pli)
    if key not in by_key_path:
        by_key_path[key] = path if path else f"pid{pid}_fd{fd}"

all_plis = sorted({pli for pli in pli_counts.keys()})

summary_txt = os.path.join(out_dir, "pwrite64p_stats.txt")
with open(summary_txt, "w") as fo:
    fo.write("== Overall pwrite64 / pwrite64_p stats ==\n")
    fo.write(f"calls (all)   : {total_calls}\n")
    fo.write(f"total bytes   : {fmt_bytes(total_bytes)} ({total_bytes} bytes)\n")
    fo.write(f"mean          : {fmt_bytes(int(mean_b))}\n")
    fo.write(f"median        : {fmt_bytes(int(median_b))}\n")
    fo.write(f"p90           : {fmt_bytes(int(p90_b))}\n")
    fo.write(f"p99           : {fmt_bytes(int(p99_b))}\n")
    fo.write(f"min           : {fmt_bytes(min_b)}\n")
    fo.write(f"max           : {fmt_bytes(max_b)}\n")
    fo.write("\nEvent type counts:\n")
    for ev, c in event_counts.items():
        fo.write(f"  {ev}: {c}\n")

    fo.write("\nPLI distribution (only pwrite64_p):\n")
    total_calls_f = float(total_calls) if total_calls > 0 else 1.0
    for pli in sorted(pli_counts.keys()):
        c = pli_counts[pli]
        fo.write(f"  PLI {pli}: {c} calls ({c/total_calls_f:.1%} of all calls)\n")

# ---- per-file summary CSV (기존 기능) ----
per_file_csv = os.path.join(out_dir, "pwrite64p_per_file.csv")
fieldnames = [
    "path", "calls", "total_bytes",
    "mean_bytes", "median_bytes", "p90_bytes", "p99_bytes",
    "min_bytes", "max_bytes"
] + [f"pli_{pli}" for pli in all_plis]

with open(per_file_csv, "w", newline="") as fo:
    w = csv.DictWriter(fo, fieldnames=fieldnames)
    w.writeheader()
    for key, sz_list in by_key_sizes.items():
        calls = len(sz_list)
        tb = int(sum(sz_list))
        row = {
            "path": by_key_path.get(key, key),
            "calls": calls,
            "total_bytes": tb,
            "mean_bytes": int(sum(sz_list)/calls),
            "median_bytes": int(percentile(sz_list, 50)),
            "p90_bytes": int(percentile(sz_list, 90)),
            "p99_bytes": int(percentile(sz_list, 99)),
            "min_bytes": min(sz_list),
            "max_bytes": max(sz_list),
        }
        pli_local = Counter(by_key_plis[key])
        for pli in all_plis:
            row[f"pli_{pli}"] = pli_local.get(pli, 0)
        w.writerow(row)

print(f"Wrote: {summary_txt}", file=sys.stderr)
print(f"Wrote: {per_file_csv}", file=sys.stderr)

# ---- 히스토그램 + PLI bar chart ----
sizes_kib = [s/1024.0 for s in sizes]

fig, axes = plt.subplots(ncols=2, figsize=(14, 5))
ax_hist, ax_pli = axes

ax_hist.hist(sizes_kib, bins=50)
ax_hist.set_xlabel("Write size (KiB)")
ax_hist.set_ylabel("Count")
ax_hist.set_title("pwrite64 / pwrite64_p write size histogram")

if pli_counts:
    pli_keys = sorted(pli_counts.keys())
    pli_vals = [pli_counts[p] for p in pli_keys]
    ax_pli.bar([str(p) for p in pli_keys], pli_vals)
    ax_pli.set_xlabel("PLI")
    ax_pli.set_ylabel("Calls")
    ax_pli.set_title("pwrite64_p PLI distribution")
else:
    ax_pli.text(0.5, 0.5, "No PLI data (no pwrite64_p?)",
                ha="center", va="center")
    ax_pli.set_xticks([])
    ax_pli.set_yticks([])

fig.tight_layout()
png_out = os.path.join(out_dir, "pwrite64p_stats.png")
fig.savefig(png_out, dpi=150, bbox_inches="tight")
print(f"Wrote: {png_out}", file=sys.stderr)

# ---- [추가] 파일별 write 타임라인 CSV 생성 ----
per_file_dir = os.path.join(out_dir, "per_file_writes")
os.makedirs(per_file_dir, exist_ok=True)

# path(또는 label)별로 이벤트 묶기
events_by_path = defaultdict(list)
for ts, key, path, pid, fd, n, off, pli, ev in events:
    label = path if path else by_key_path.get(key, key)
    events_by_path[label].append((ts, off, n, ev))

for path_label, lst in events_by_path.items():
    if not lst:
        continue
    lst.sort(key=lambda x: x[0])
    base_ts = lst[0][0]
    fname = sanitize_path_for_filename(path_label)
    out_csv = os.path.join(per_file_dir, f"writes_{fname}.csv")

    with open(out_csv, "w", newline="") as fo:
        w = csv.writer(fo)
        w.writerow(["time_ms", "offset_start_bytes", "offset_end_bytes",
                    "write_bytes", "command_type"])
        for ts, off, n, ev in lst:
            t_ms = (ts - base_ts) * 1000.0
            offset_start = off
            offset_end   = off + n
            cmd_type = "pwrite64_p" if ev == "pwrite64_p" else "pwrite64"
            w.writerow([f"{t_ms:.3f}", offset_start, offset_end, n, cmd_type])

print(f"Wrote per-file write CSVs under: {per_file_dir}", file=sys.stderr)
PY
chmod +x "$OUTDIR/summarize_pwrite64p_stats.py"

python3 "$OUTDIR/summarize_pwrite64p_stats.py" "$EVENT_CSV" "$OUTDIR" "$DATADIR"

echo "Done."
echo "  - Raw events : $EVENT_CSV"
echo "  - Overall    : $OUTDIR/pwrite64p_stats.txt"
echo "  - Per-file   : $OUTDIR/pwrite64p_per_file.csv"
echo "  - Plot       : $OUTDIR/pwrite64p_stats.png"


sudo python3 req_per_sec.py --csv "$OUTDIR/per_file_writes/writes_mnt_fdp_mysql_*.csv" --out "$OUTDIR/per_file_writes/req_per_sec.png" --ma-window 2