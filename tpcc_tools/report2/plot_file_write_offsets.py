#!/usr/bin/env python3
import csv, argparse, subprocess, os, sys
import math
import statistics as stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from collections import Counter, defaultdict

SECTOR = 512

def filefrag_extents(file_path):
    out = subprocess.check_output(["filefrag","-e","-v","-b512", file_path],
                                  text=True, stderr=subprocess.DEVNULL)
    ext_map = {}  # phys_start_sector -> logical_start_sector
    for ln in out.splitlines():
        s = ln.strip()
        if not s or ":" not in s: continue
        parts = [p.strip() for p in s.split(":")]
        if len(parts) < 4 or ".." not in parts[1] or ".." not in parts[2]: continue
        try:
            l0 = int(parts[1].split("..",1)[0])  # logical start (sector)
            p0 = int(parts[2].split("..",1)[0])  # physical start (sector)
            _  = int(parts[3].split()[0])       # sectors
        except Exception:
            continue
        ext_map[p0] = l0
    return ext_map

def parse_time_to_ns(tstr):
    hh, mm, rest = tstr.split(":")
    ss, ns = rest.split(".")
    return (int(hh)*3600 + int(mm)*60 + int(ss))*1_000_000_000 + int(ns)

def scale_ns(ns, unit):
    if unit == "us":  return ns/1_000.0
    if unit == "ms":  return ns/1_000_000.0
    if unit == "s":   return ns/1_000_000_000.0
    if unit == "min": return ns/60_000_000_000.0
    if unit == "h":   return ns/3_600_000_000_000.0
    return ns

def pick_first_index(idx_map, candidates, default=None):
    for k in candidates:
        i = idx_map.get(k)
        if i is not None:
            return i
    return default

def classify_cmd(cmd: str) -> str:
    c = (cmd or "").lower()
    if "pwrite" in c:
        return "pwrite"
    elif "io_submit" in c or "libaio" in c:
        return "libaio"
    elif "io_uring" in c:
        return "io_uring"
    elif "nvme_setup_cmd" in c:
        return "ioctl_nvme"
    else:
        return "other"

# --- argparse
ap = argparse.ArgumentParser(description="Plot per-write offsets over time with sizes and observed y bound")
ap.add_argument("--csv", required=True, help="lba_to_file_data.csv (mapped)")
ap.add_argument("--file", required=True, help="absolute file path to plot")
ap.add_argument("--out-dir", required=True, help="output directory for PNG and CSV")
ap.add_argument("--time-unit", choices=["us","ms","s","min","h"], default="ms", help="x-axis unit")
ap.add_argument("--absolute", action="store_true", help="use absolute time (default: relative)")
ap.add_argument("--x-min", type=float, default=None)
ap.add_argument("--x-max", type=float, default=None)
ap.add_argument("--thin-every", type=int, default=1, help="plot every Nth record")
ap.add_argument("--max-writes", type=int, default=0, help="limit number of plotted writes (0 = no limit)")
ap.add_argument("--style", choices=["segments","scatter","both"], default="segments",
                help="segments: vertical spans [offset, offset+size]; scatter: point sized by bytes")
ap.add_argument("--marker-base", type=float, default=6.0, help="scatter base marker size")
ap.add_argument("--y-pad-pct", type=float, default=0.02, help="top headroom percentage for y-axis (default 2%)")
# histogram/stat options
ap.add_argument("--hist-bins", type=int, default=50, help="number of bins for write size histogram (KiB)")
ap.add_argument("--hist-logy", action="store_true", help="use log-scale on histogram y-axis")
ap.add_argument("--show-top-sizes", type=int, default=8, help="list top-N most frequent sizes")
args = ap.parse_args()

target = os.path.realpath(args.file)
if not os.path.exists(target):
    print(f"File not found: {target}", file=sys.stderr); sys.exit(1)

# extents
ext_map = filefrag_extents(target)

with open(args.csv, newline="") as f:
    r = csv.reader(f); hdr = next(r)
    idx = {h:i for i,h in enumerate(hdr)}
    gi  = lambda k, d=None: idx.get(k, d)

    # Column indices (robust against naming differences)
    i_time = pick_first_index(idx, ["time", "ts", "timestamp", "event_time", "t"])
    i_path = pick_first_index(idx, ["path", "file", "filename"])
    i_rw   = pick_first_index(idx, ["rw", "op", "rwbs"])
    i_act  = pick_first_index(idx, ["action", "evt", "event"], default=None)
    i_lba  = pick_first_index(idx, ["lba_start","lba","sector","phy_start","lba_start_sector","lba_start_lba"])
    i_ext  = pick_first_index(idx, ["extent_start_sector","extent_phy_start","extent_start","pstart","phys_start"])
    # input command column
    i_cmd  = pick_first_index(idx, ["input_cmd","cmd","command","input_cmd_type","command_type","trace_cmd"], default=None)

    # write length columns (prefer nbytes; else sectors*512)
    i_bytes = pick_first_index(idx, ["nbytes","bytes","write_bytes"])
    i_secs  = pick_first_index(idx, ["nsectors","sectors","len_sectors","nr_sectors","len"])

    if i_time is None or i_path is None or i_rw is None or i_lba is None or i_ext is None:
        print("CSV is missing required columns (time/path/rw/lba/extent).", file=sys.stderr)
        sys.exit(1)
    if i_bytes is None and i_secs is None:
        print("CSV is missing write length columns (nbytes or nsectors).", file=sys.stderr)
        sys.exit(1)

    xs = []   # time (scaled)
    y0 = []   # offset start (MiB)
    y1 = []   # offset end   (MiB)
    saved_rows = []  # (time, off_beg, off_end, wbytes, command_type)
    cmd_types = []   # for coloring

    count = 0
    first_ts = None

    for row_idx, row in enumerate(r):
        if args.thin_every > 1 and (row_idx % args.thin_every) != 0:
            continue

        # ISSUE only (if present)
        if i_act is not None:
            act = (row[i_act] or "").strip().upper()
            if act and act != "I":
                continue

        p = (row[i_path] or "").strip()
        if os.path.realpath(p) != target:
            continue

        rw = (row[i_rw] or "").strip().upper()
        if not rw.startswith("W"):
            continue

        if not row[i_lba] or not row[i_ext]:
            continue

        try:
            lba  = int(row[i_lba])
            ext0 = int(row[i_ext])
        except Exception:
            continue

        l0 = ext_map.get(ext0)
        if l0 is None:
            continue

        try:
            # length in bytes
            if i_bytes is not None and (row[i_bytes] or "").strip() != "":
                wbytes = int(row[i_bytes])
            else:
                wsecs = int(row[i_secs])
                wbytes = wsecs * SECTOR
            if wbytes <= 0:
                continue

            file_sector_start = l0 + (lba - ext0)
            off_beg = file_sector_start * SECTOR
            off_end = off_beg + wbytes

            off_beg = max(0, off_beg)
            off_end = max(0, off_end)

            t_ns = parse_time_to_ns(row[i_time])
            if first_ts is None:
                first_ts = t_ns
            t_plot = t_ns if args.absolute else (t_ns - first_ts)
            t_plot = scale_ns(t_plot, args.time_unit)

        except Exception:
            continue

        # command type tagging
        raw_cmd = row[i_cmd] if i_cmd is not None else ""
        ctype = classify_cmd(raw_cmd)

        xs.append(t_plot)
        y0.append(off_beg / (1024.0*1024.0))
        y1.append(off_end / (1024.0*1024.0))
        saved_rows.append((t_plot, off_beg, off_end, wbytes, ctype))
        cmd_types.append(ctype)

        count += 1
        if args.max_writes and count >= args.max_writes:
            break

if not xs:
    print("No data to plot.", file=sys.stderr); sys.exit(0)

# ==== OUTPUT CSV (row별 command_type 포함) ====
os.makedirs(args.out_dir, exist_ok=True)
base = os.path.basename(target).replace("/","_")
csv_out = os.path.join(args.out_dir, f"offsets_size_{base}.csv")
with open(csv_out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow([f"time_{args.time_unit}", "offset_start_bytes", "offset_end_bytes", "write_bytes", "command_type"])
    w.writerows(saved_rows)

# ==== OBSERVED Y-BOUND ====
obs_max_bytes = max(off_end for (_, _, off_end, _, _) in saved_rows)
obs_max_mib   = obs_max_bytes / (1024.0*1024.0)
y_headroom    = max(0.0, obs_max_mib * args.y_pad_pct)

# ==== WRITE SIZE STATS ====
sizes_b = [row[3] for row in saved_rows]
sizes_kib = [b/1024.0 for b in sizes_b]

def percentile(data, p):
    if not data: return float("nan")
    s = sorted(data)
    k = (len(s)-1) * (p/100.0)
    f = math.floor(k); c = math.ceil(k)
    if f == c: return s[int(k)]
    d0 = s[f] * (c-k)
    d1 = s[c] * (k-f)
    return d0 + d1

total_writes = len(sizes_b)
total_bytes  = int(sum(sizes_b))
mean_b       = sum(sizes_b)/total_writes
median_b     = percentile(sizes_b, 50)
p90_b        = percentile(sizes_b, 90)
p99_b        = percentile(sizes_b, 99)
min_b        = min(sizes_b)
max_b        = max(sizes_b)
stdev_b      = stats.pstdev(sizes_b) if total_writes > 1 else 0.0

# 사이즈별 카운트(정수 바이트 기준)
cnt = Counter(sizes_b)
topN = cnt.most_common(args.show_top_sizes)

# 통계 CSV 저장
stats_out = os.path.join(args.out_dir, f"write_size_stats_{base}.csv")
with open(stats_out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["metric", "value", "unit"])
    w.writerow(["writes", total_writes, "count"])
    w.writerow(["total", total_bytes, "bytes"])
    w.writerow(["mean", mean_b, "bytes"])
    w.writerow(["median", median_b, "bytes"])
    w.writerow(["p90", p90_b, "bytes"])
    w.writerow(["p99", p99_b, "bytes"])
    w.writerow(["min", min_b, "bytes"])
    w.writerow(["max", max_b, "bytes"])
    w.writerow(["stdev", stdev_b, "bytes"])
    w.writerow([])
    w.writerow(["size(bytes)", "count", "fraction"])
    for sz, c in sorted(cnt.items()):
        w.writerow([sz, c, c/total_writes])

# ==== PLOT (메인 + 우측 통계 패널), command_type별 색상 ====
png_out = os.path.join(args.out_dir, f"offsets_size_{base}.png")

palette = {
    "pwrite":      "#1f77b4",
    "libaio":      "#2ca02c",
    "io_uring":    "#ff7f0e",
    "ioctl_nvme":  "#d62728",
    "other":       "#9467bd",
}
def color_for(ctype: str) -> str:
    return palette.get(ctype, "#7f7f7f")

colors = [color_for(ct) for ct in cmd_types]

fig, axes = plt.subplots(
    ncols=2, figsize=(15, 6), gridspec_kw={"width_ratios": [3.2, 1.4]}
)
ax_main, ax_stat = axes
fig.subplots_adjust(wspace=0.28)
ax_stat.axis("off")

ax_main.axhline(0, linewidth=0.8)
ax_main.axhline(obs_max_mib, linewidth=0.8)

if args.style in ("segments", "both"):
    for x, y_start, y_end, col in zip(xs, y0, y1, colors):
        ax_main.vlines(x, y_start, y_end, linewidth=1.2, alpha=0.85, color=col)

if args.style in ("scatter", "both"):
    bmin = min((row[3] for row in saved_rows))
    bmax = max((row[3] for row in saved_rows))
    def size_for(b):
        if bmax == bmin: return args.marker_base
        s01 = (b - bmin) / (bmax - bmin)
        return args.marker_base * (3.0 + 9.0 * math.sqrt(max(0.0, s01)))
    ymid = [(a + b) / 2.0 / (1024.0 * 1024.0) for (_, a, b, _, _) in saved_rows]
    ax_main.scatter(xs, ymid, s=[size_for(b) for *_, b, _ in saved_rows], alpha=0.65, c=colors)

xlabel = f"Time ({args.time_unit})" + (" (relative to first event)" if not args.absolute else " (absolute)")
ax_main.set_xlabel(xlabel)
ax_main.set_ylabel("File offset (MiB)")
title = (f"Writes over time with sizes (ISSUE)\n"
         f"{target}\n"
         f"Observed max end: {obs_max_mib:.2f} MiB ({int(obs_max_bytes)} bytes), writes: {len(xs)}")
ax_main.set_title(title, loc="left", fontsize=10)

if args.x_min is not None or args.x_max is not None:
    left  = args.x_min if args.x_min is not None else min(xs)
    right = args.x_max if args.x_max is not None else max(xs)
    ax_main.set_xlim(left=left, right=right)

ax_main.set_ylim(0, obs_max_mib + y_headroom)

# 범례 (command_type별)
from matplotlib.lines import Line2D
legend_items = []
for key in ["pwrite","libaio","io_uring","ioctl_nvme","other"]:
    legend_items.append(Line2D([0],[0], marker='o', linestyle='',
                               label=key, markersize=8, markerfacecolor=palette.get(key), markeredgecolor=palette.get(key)))
ax_main.legend(handles=legend_items, title="command_type", loc="upper right", frameon=True)

# --- 우측 패널: 히스토그램 + 요약 텍스트 ---
def fmt_bytes(b):
    if b >= (1<<30): return f"{b/(1<<30):.2f} GiB"
    if b >= (1<<20): return f"{b/(1<<20):.2f} MiB"
    if b >= (1<<10): return f"{b/(1<<10):.2f} KiB"
    return f"{b} B"

summary_lines = [
    "Write Size Summary",
    f"• Writes: {total_writes}",
    f"• Total: {fmt_bytes(total_bytes)}",
    f"• Mean : {fmt_bytes(mean_b)}",
    f"• Med  : {fmt_bytes(median_b)}",
    f"• p90  : {fmt_bytes(p90_b)}",
    f"• p99  : {fmt_bytes(p99_b)}",
    f"• Min  : {fmt_bytes(min_b)}",
    f"• Max  : {fmt_bytes(max_b)}",
    "",
    f"Top {min(args.show_top_sizes, len(topN))} sizes:",
]
for sz, c in topN:
    frac = c / total_writes
    summary_lines.append(f"  - {fmt_bytes(sz)} : {c} ({frac:.1%})")

ax_hist = ax_stat.inset_axes([0.08, 0.52, 0.90, 0.45])
ax_hist.hist(sizes_kib, bins=args.hist_bins)
ax_hist.set_xlabel("Write size (KiB)")
ax_hist.set_ylabel("Count")
ax_hist.set_title("Write Size Histogram", fontsize=10)
if args.hist_logy:
    ax_hist.set_yscale("log")
ax_hist.margins(x=0.02)

ax_txt = ax_stat.inset_axes([0.06, 0.05, 0.92, 0.40])
ax_txt.axis("off")
ax_txt.text(0.0, 1.0, "\n".join(summary_lines), va="top", ha="left", fontsize=9)

plt.tight_layout()
png_out = os.path.join(args.out_dir, f"offsets_size_{base}.png")
plt.savefig(png_out, dpi=150)

print(f"Wrote: {csv_out}\nWrote: {stats_out}\nWrote: {png_out}", file=sys.stderr)
