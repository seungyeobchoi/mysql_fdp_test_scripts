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
