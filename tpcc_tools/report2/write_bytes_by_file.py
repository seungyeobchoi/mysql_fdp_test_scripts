#!/usr/bin/env python3
import argparse, csv, os, sys
import math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from collections import defaultdict

def detect_col(idx, candidates):
    for c in candidates:
        if c in idx: return c
    return None

def to_int(s, default=0):
    try:
        return int(s)
    except:
        try:
            return int(float(s))
        except:
            return default

def load_write_bytes_and_cmd(csv_path, action_filter="I", include_unmapped=False):
    """
    Returns:
      bytes_by_base: {basename: total_bytes}
      cmd_by_base: {basename: {"pwrite":N, "libaio":N, "io_uring":N, "ioctl_nvme":N, "other":N}}
    """
    bytes_by_base = defaultdict(int)
    cmd_by_base   = defaultdict(lambda: defaultdict(int))

    with open(csv_path, newline="") as f:
        r = csv.reader(f)
        header = next(r)
        idx = {h:i for i,h in enumerate(header)}

        c_path = detect_col(idx, ["path", "filepath", "file"])
        c_rw   = detect_col(idx, ["rw", "op"])
        c_act  = detect_col(idx, ["action"])
        c_cmd  = detect_col(idx, ["command_type", "cmd_type", "cmd"])
        # size columns: try bytes/len/nbytes/size/nr_bytes, or sectors*512
        c_bytes = detect_col(idx, ["bytes","len","nbytes","size","nr_bytes"])
        c_sects = detect_col(idx, ["sectors","nr_sectors"])

        if c_path is None or c_rw is None or c_act is None:
            print("CSV missing required columns: path/rw/action", file=sys.stderr)
            return {}, {}

        for row in r:
            act = (row[idx[c_act]] if idx[c_act] < len(row) else "").strip().upper()
            if action_filter and act != action_filter:
                continue

            rw = (row[idx[c_rw]] if idx[c_rw] < len(row) else "").strip().upper()
            if not rw.startswith("W"):
                continue

            p = (row[idx[c_path]] if idx[c_path] < len(row) else "").strip()
            if not p and not include_unmapped:
                continue
            if not p:
                p = "[UNMAPPED]"

            base = os.path.basename(p) if p != "[UNMAPPED]" else p

            # size
            nbytes = 0
            if c_bytes is not None:
                nbytes = to_int(row[idx[c_bytes]]) if idx[c_bytes] < len(row) else 0
            elif c_sects is not None:
                nsectors = to_int(row[idx[c_sects]]) if idx[c_sects] < len(row) else 0
                nbytes = nsectors * 512
            # accumulate
            bytes_by_base[base] += max(0, nbytes)

            # command breakdown (optional)
            if c_cmd is not None and idx[c_cmd] < len(row):
                cmd = (row[idx[c_cmd]] or "").strip().lower()
                if "pwrite" in cmd:
                    cmd_by_base[base]["pwrite"] += 1
                elif "io_submit" in cmd or "libaio" in cmd:
                    cmd_by_base[base]["libaio"] += 1
                elif "io_uring" in cmd:
                    cmd_by_base[base]["io_uring"] += 1
                elif "nvme_setup_cmd" in cmd:
                    cmd_by_base[base]["ioctl_nvme"] += 1
                else:
                    cmd_by_base[base]["other"] += 1
            else:
                # if command_type column absent, skip (no entry -> later detected)
                pass

    return dict(bytes_by_base), {k:dict(v) for k,v in cmd_by_base.items()}

def plot_bytes_bar(bytes_by_base, out_path, title, top=None, dpi=150):
    if not bytes_by_base:
        print("No data to plot.", file=sys.stderr)
        return
    # sort by bytes desc
    items = sorted(bytes_by_base.items(), key=lambda x: x[1], reverse=True)
    if top and len(items) > top:
        items = items[:top]

    labels = [k for k,_ in items]
    vals   = [v for _,v in items]

    # bytes -> MiB (float)
    vals_mib = [v / (1024.0*1024.0) for v in vals]

    fig, ax = plt.subplots(figsize=(12, 6))
    ax.bar(range(len(labels)), vals_mib)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=45, ha="right")
    ax.set_ylabel("MiB")
    ax.set_title(title)
    fig.tight_layout()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    plt.savefig(out_path, dpi=dpi, bbox_inches="tight")
    print(f"Wrote: {out_path}", file=sys.stderr)

def plot_cmd_pie_per_file(cmd_by_base, out_dir, dpi=150):
    """
    For each file (basename), plot a pie of command distribution.
    Saves: <out_dir>/<basename>_cmd_pie.png
    Skips files with no command data (empty dict).
    """
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    order = ["pwrite","libaio","io_uring","ioctl_nvme","other"]
    for base, d in cmd_by_base.items():
        # skip if all zero or empty
        sizes = [int(d.get(k,0)) for k in order]
        if sum(sizes) <= 0:
            continue
        labels = [k for k,v in zip(order, sizes) if v > 0]
        vals   = [v for v in sizes if v > 0]
        total  = sum(vals)

        fig, ax = plt.subplots(figsize=(6.5,6.5))
        wedges, _ = ax.pie(
            vals,
            startangle=90,
            labels=None,
            autopct=None,
            wedgeprops=dict(linewidth=0.5, edgecolor="white")
        )
        ax.set_title(f"{base} — write command breakdown")
        ax.axis('equal')

        legend_labels = [f"{name} — {val} ({val/total:.1%})" for name, val in zip(labels, vals)]
        ax.legend(
            wedges, legend_labels,
            title="Command",
            loc="center left",
            bbox_to_anchor=(1.02, 0.5),
            frameon=False
        )

        out_path = os.path.join(out_dir, f"{base}_cmd_pie.png")
        plt.tight_layout()
        plt.savefig(out_path, dpi=dpi, bbox_inches="tight")
        print(f"Wrote: {out_path}", file=sys.stderr)

def main():
    ap = argparse.ArgumentParser(
        description="Bar chart of write bytes by file; plus per-file write command pie charts"
    )
    ap.add_argument("--csv", required=True, help="lba_to_file_data.csv or lba_to_file_with_cmd.csv")
    ap.add_argument("--out", required=True, help="output PNG path for the bar chart (bytes by file)")
    ap.add_argument("--action", default="I", help="filter by action (e.g., I for issue, C for complete)")
    ap.add_argument("--top", type=int, default=20, help="top N files by bytes for bar chart")
    ap.add_argument("--include-unmapped", action="store_true", help="include [UNMAPPED]")
    ap.add_argument("--dpi", type=int, default=150, help="output dpi")
    args = ap.parse_args()

    bytes_by_base, cmd_by_base = load_write_bytes_and_cmd(
        args.csv,
        action_filter=args.action.strip().upper(),
        include_unmapped=args.include_unmapped
    )

    # --- original chart (kept) ---
    title = f"Write bytes by file (MiB) — action={args.action}"
    plot_bytes_bar(bytes_by_base, args.out, title, top=args.top, dpi=args.dpi)

    # --- NEW: per-file command distribution pies ---
    out_dir = os.path.dirname(args.out) or "."
    plot_cmd_pie_per_file(cmd_by_base, out_dir, dpi=args.dpi)

if __name__ == "__main__":
    main()
