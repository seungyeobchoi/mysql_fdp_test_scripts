#!/usr/bin/env python3
import csv, argparse, os, sys, math, re
from collections import Counter
from matplotlib.colors import LogNorm

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def parse_block_size(bs_str: str):
    if not bs_str:
        return None
    s = bs_str.strip().lower()
    m = re.fullmatch(r"(\d+)\s*(b|k|kb|kib|m|mb|mib|g|gb|gib)?", s)
    if not m:
        raise ValueError(f"Invalid block size: {bs_str}")
    val = int(m.group(1))
    unit = m.group(2) or "b"
    if unit in ("b",):
        return val
    if unit in ("k", "kb", "kib"):
        return val * 1024
    if unit in ("m", "mb", "mib"):
        return val * 1024 * 1024
    if unit in ("g", "gb", "gib"):
        return val * 1024 * 1024 * 1024
    return val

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

# --- argparse ---
ap = argparse.ArgumentParser(
    description="Plot writes over time from offsets_size_*.csv with optional block grouping"
)
ap.add_argument("--csv", required=True, help="offsets_size_*.csv (from original script)")
ap.add_argument("--out-dir", required=True, help="output directory for PNG")
ap.add_argument("--style", choices=["segments","scatter","both"], default="segments",
                help="segments: vertical spans [offset, offset+size]; scatter: point marker")
ap.add_argument("--marker-base", type=float, default=6.0, help="scatter base marker size")
ap.add_argument("--y-pad-pct", type=float, default=0.02, help="top headroom percentage for y-axis")
ap.add_argument("--x-min", type=float, default=None)
ap.add_argument("--x-max", type=float, default=None)
ap.add_argument("--thin-every", type=int, default=1, help="plot every Nth record")
ap.add_argument("--max-writes", type=int, default=0, help="limit number of plotted writes (0 = no limit)")
# block size & histogram
ap.add_argument("-bs", "--block-size", type=str, default=None,
                help="Block size for offset grouping (e.g. 16KiB). "
                     "Same-block writes share color and duplication stats are reported.")
ap.add_argument("--hist-bins", type=int, default=50, help="bins for write size histogram (KiB)")
ap.add_argument("--hist-logy", action="store_true", help="log-scale y for histogram")
ap.add_argument("--show-top-sizes", type=int, default=8, help="top-N write sizes to list")

args = ap.parse_args()

# block size
bs_bytes = None
if args.block_size:
    try:
        bs_bytes = parse_block_size(args.block_size)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

if not os.path.exists(args.csv):
    print(f"CSV not found: {args.csv}", file=sys.stderr)
    sys.exit(1)

os.makedirs(args.out_dir, exist_ok=True)
base = os.path.basename(args.csv).replace(".csv","")

# --- read csv ---
with open(args.csv, newline="") as f:
    r = csv.reader(f)
    hdr = next(r)

    idx = {h:i for i,h in enumerate(hdr)}
    i_time = None
    time_unit = "units"
    for h, i in idx.items():
        if h.lower().startswith("time_"):
            i_time = i
            time_unit = h[5:]  # time_ms → ms
            break
    if i_time is None:
        i_time = 0
        time_unit = hdr[0].replace("time","").lstrip("_") or "units"

    i_beg   = idx.get("offset_start_bytes")
    i_end   = idx.get("offset_end_bytes")
    i_bytes = idx.get("write_bytes")

    if i_beg is None or i_end is None or i_bytes is None:
        print("CSV is missing required columns (offset_start_bytes/offset_end_bytes/write_bytes).", file=sys.stderr)
        sys.exit(1)

    rows = []
    count = 0
    for row_idx, row in enumerate(r):
        if args.thin_every > 1 and (row_idx % args.thin_every) != 0:
            continue
        try:
            t  = float(row[i_time])
            ob = int(row[i_beg])
            oe = int(row[i_end])
            wb = int(row[i_bytes])
        except Exception:
            continue

        rows.append((t, ob, oe, wb))
        count += 1
        if args.max_writes and count >= args.max_writes:
            break

if not rows:
    print("No data rows found.", file=sys.stderr)
    sys.exit(0)

# --- 전체 파일 offset 중 "rewrite(>=2회)" 비율 ---
rewrite_frac = None
if rows:
    max_end = max(oe for (_, _, oe, _) in rows)
    if max_end > 0:
        events = []
        for (_, ob, oe, _) in rows:
            events.append((ob, +1))
            events.append((oe, -1))
        events.sort(key=lambda x: (x[0], -x[1]))

        cur = 0
        last = None
        rewritten_bytes = 0

        for pos, delta in events:
            if last is not None and pos > last:
                span = pos - last
                if cur >= 2:
                    rewritten_bytes += span
            cur += delta
            last = pos

        rewrite_frac = rewritten_bytes / max_end

# --- block grouping & duplicate counts ---
block_counts = Counter()
plot_segments = []  # (time, plot_beg_bytes_or_blockstart, plot_end_bytes_or_blockend, write_bytes, block_id or None)

if bs_bytes is not None:
    for (t, ob, oe, wb) in rows:
        blk_start = (ob // bs_bytes) * bs_bytes
        blk_end   = blk_start + bs_bytes
        blk_id    = blk_start // bs_bytes
        block_counts[blk_id] += 1
        plot_segments.append((t, blk_start, blk_end, wb, blk_id))
else:
    for (t, ob, oe, wb) in rows:
        plot_segments.append((t, ob, oe, wb, None))

# --- 기본 통계 ---
MiB = 1024.0 * 1024.0
xs = [seg[0] for seg in plot_segments]

obs_max_bytes = max(seg[2] for seg in plot_segments)
obs_max_mib   = obs_max_bytes / MiB

sizes_b   = [seg[3] for seg in plot_segments]
sizes_kib = [b/1024.0 for b in sizes_b]

total_writes = len(plot_segments)
total_bytes  = int(sum(sizes_b))
mean_b       = sum(sizes_b)/total_writes
median_b     = percentile(sizes_b, 50)
p90_b        = percentile(sizes_b, 90)
p99_b        = percentile(sizes_b, 99)
min_b        = min(sizes_b)
max_b        = max(sizes_b)

# --- y축 좌표 변환 ---
if bs_bytes is not None:
    y0 = []
    y1 = []
    for (_, blk_start_or_off, _, _, blk_id) in plot_segments:
        if blk_id is not None:
            bid = blk_id
        else:
            bid = blk_start_or_off // bs_bytes
        y0.append(bid)
        y1.append(bid + 1)

    y_label = f"Block index (bs={fmt_bytes(bs_bytes)})"
    max_block_idx = max(y1) if y1 else 1
    y_headroom = max_block_idx * args.y_pad_pct
    ylim_low = min(y0)
    ylim_high = max_block_idx + y_headroom
else:
    y0 = [seg[1] / MiB for seg in plot_segments]
    y1 = [seg[2] / MiB for seg in plot_segments]
    y_label = "File offset (MiB)"
    y_headroom = max(0.0, obs_max_mib * args.y_pad_pct)
    ylim_low = 0
    ylim_high = obs_max_mib + y_headroom

# --- duplicate block stats (비율 2개) ---
dup_stats = None
if bs_bytes is not None and block_counts:
    distinct_blocks    = len(block_counts)
    blocks_multi       = sum(1 for c in block_counts.values() if c > 1)
    blocks_multi_3plus = sum(1 for c in block_counts.values() if c >= 3)

    frac_dup_blocks = (blocks_multi / distinct_blocks) if distinct_blocks > 0 else 0.0
    frac_3plus_in_dup = (blocks_multi_3plus / blocks_multi) if blocks_multi > 0 else 0.0

    dup_stats = {
        "frac_dup_blocks":   frac_dup_blocks,
        "frac_3plus_in_dup": frac_3plus_in_dup,
    }

# --- 색상: block rewrite count (log scale) ---
colors = []
if bs_bytes is not None and block_counts:
    max_cnt = max(block_counts.values())
    cmap = plt.get_cmap("viridis")
    norm = LogNorm(vmin=2, vmax=max_cnt)   # 최소값 2부터 로그 스케일

    for (_, pb, pe, wb, blk_id) in plot_segments:
        if blk_id is None:
            colors.append("#7f7f7f")
            continue

        cnt = block_counts[blk_id]

        if cnt == 1:
            colors.append("#CCCCCC")  # 1회 write는 연한 회색
        else:
            colors.append(cmap(norm(cnt)))

# --- 메인 플롯 + 우측 패널 ---
fig, axes = plt.subplots(
    ncols=2, figsize=(15, 7), gridspec_kw={"width_ratios": [3.2, 1.4]}
)
ax_main, ax_stat = axes
fig.subplots_adjust(wspace=0.28)
ax_stat.axis("off")

ax_main.axhline(0, linewidth=0.8)
if bs_bytes is None:
    ax_main.axhline(obs_max_mib, linewidth=0.8)

# segments
if args.style in ("segments", "both"):
    for x, ys, ye, col in zip(xs, y0, y1, colors):
        ax_main.vlines(x, ys, ye, linewidth=1.0, alpha=0.9, color=col)

# scatter
if args.style in ("scatter", "both"):
    bmin = min(sizes_b)
    bmax = max(sizes_b)
    def size_for(b):
        if bmax == bmin:
            return args.marker_base
        s01 = (b - bmin) / (bmax - bmin)
        return args.marker_base * (3.0 + 9.0 * math.sqrt(max(0.0, s01)))
    ymid = [(a + b)/2.0 for (a, b) in zip(y0, y1)]
    ax_main.scatter(xs, ymid,
                    s=[size_for(b) for b in sizes_b],
                    alpha=0.6, c=colors)

xlabel = f"Time ({time_unit})"
ax_main.set_xlabel(xlabel)
ax_main.set_ylabel(y_label)

title = f"Writes over time (from {os.path.basename(args.csv)})\n" \
        f"Observed max end: {obs_max_mib:.2f} MiB ({int(obs_max_bytes)} bytes), writes: {total_writes}"
if bs_bytes is not None:
    title += f"\nBlock grouping: {fmt_bytes(bs_bytes)}"
ax_main.set_title(title, loc="left", fontsize=10)

# colorbar: block rewrite count (log scale)
if bs_bytes is not None and block_counts and cmap is not None and norm is not None:
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax_main, pad=0.02)
    cbar.set_label("Block write count (log scale)", fontsize=9)

# x/y lim
if args.x_min is not None or args.x_max is not None:
    left  = args.x_min if args.x_min is not None else min(xs)
    right = args.x_max if args.x_max is not None else max(xs)
    ax_main.set_xlim(left=left, right=right)

ax_main.set_ylim(ylim_low, ylim_high)

# --- 우측: 히스토그램 + 텍스트 요약 ---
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
]

from collections import Counter as Cnt
size_cnt = Cnt(sizes_b)
top_sizes = size_cnt.most_common(args.show_top_sizes)
if top_sizes:
    summary_lines.append("")
    summary_lines.append(f"Top {len(top_sizes)} sizes:")
    for sz, c in top_sizes:
        frac = c / total_writes
        summary_lines.append(f"  - {fmt_bytes(sz)} : {c} ({frac:.1%})")

if dup_stats:
    pct_dup_blocks   = dup_stats["frac_dup_blocks"]   * 100.0
    pct_3plus_in_dup = dup_stats["frac_3plus_in_dup"] * 100.0
    pct_rewrite      = (rewrite_frac * 100.0) if rewrite_frac is not None else 0.0

    summary_lines.extend([
        "",
        f"Block / rewrite stats (bs={fmt_bytes(bs_bytes)}):",
        f"• % dup blocks (count) : {pct_dup_blocks:.1f}%",
        f"• % rewritten offset   : {pct_rewrite:.1f}%",
        f"• % dup blocks (>=3 wr): {pct_3plus_in_dup:.1f}%",
    ])
elif rewrite_frac is not None:
    pct_rewrite = rewrite_frac * 100.0
    summary_lines.extend([
        "",
        "Rewrite stats:",
        f"• % rewritten offset   : {pct_rewrite:.1f}%",
    ])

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

fig.tight_layout(rect=[0, 0.03, 1, 0.97])

png_out = os.path.join(args.out_dir, f"offsets_blocks_{base}.png")
fig.savefig(png_out, dpi=150, bbox_inches="tight")
print(f"Wrote: {png_out}", file=sys.stderr)
