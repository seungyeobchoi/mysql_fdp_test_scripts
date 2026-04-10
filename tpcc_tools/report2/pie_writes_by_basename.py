#!/usr/bin/env python3
import argparse, csv, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def load_counts_from_counts_csv(path, include_unmapped=False):
    with open(path, newline="") as f:
        r = csv.reader(f)
        header = next(r)
        idx = {h:i for i,h in enumerate(header)}
        i_path = idx.get("path", 0)
        i_wcnt = idx.get("write_count", 2)  # path,read_count,write_count,total_count
        agg = {}
        for row in r:
            p = (row[i_path] if i_path < len(row) else "").strip()
            if not p:
                continue
            if p == "[UNMAPPED]" and not include_unmapped:
                continue
            try:
                w = int(row[i_wcnt])
            except:
                continue
            base = os.path.basename(p)
            agg[base] = agg.get(base, 0) + w
        return agg

def load_counts_from_lba_csv(path, include_unmapped=False):
    with open(path, newline="") as f:
        r = csv.reader(f)
        header = next(r)
        idx = {h:i for i,h in enumerate(header)}
        i_path = idx.get("path", 8)
        i_rw   = idx.get("rw",   len(header)-1)
        agg = {}
        for row in r:
            p = (row[i_path] if i_path < len(row) else "").strip()
            rw = (row[i_rw] if i_rw < len(row) else "").strip().upper()
            if not rw.startswith("W"):
                continue
            if not p:
                if not include_unmapped:
                    continue
                p = "[UNMAPPED]"
            base = os.path.basename(p)
            agg[base] = agg.get(base, 0) + 1
        return agg

# --- NEW: 파일별 command별 write count 집계 로더 ---
def load_file_cmd_counts_from_counts_csv(path, include_unmapped=False):
    """
    counts CSV 컬럼:
      write_pwrite, write_libaio, write_io_uring, write_ioctl_nvme
    반환: {basename: {"pwrite":n,"libaio":n,"io_uring":n,"ioctl_nvme":n}}
    """
    keys_map = {
        "pwrite": "write_pwrite",
        "libaio": "write_libaio",
        "io_uring": "write_io_uring",
        "ioctl_nvme": "write_ioctl_nvme"
    }
    out = {}
    with open(path, newline="") as f:
        r = csv.reader(f)
        header = next(r)
        idx = {h:i for i,h in enumerate(header)}
        i_path = idx.get("path", 0)
        for row in r:
            p = (row[i_path] if i_path is not None and i_path < len(row) else "").strip()
            if not p:
                continue
            if p == "[UNMAPPED]" and not include_unmapped:
                continue
            base = os.path.basename(p)
            d = out.setdefault(base, {"pwrite":0,"libaio":0,"io_uring":0,"ioctl_nvme":0})
            for k, col in keys_map.items():
                j = idx.get(col)
                if j is None or j >= len(row):
                    continue
                try:
                    d[k] += int(row[j])
                except:
                    pass
    return out

def load_file_cmd_counts_from_lba_csv(path, include_unmapped=False):
    """
    lba_to_file_with_cmd.csv 기반:
      action=='I' and rw startswith('W') 행만 집계
    반환: {basename: {"pwrite":n,"libaio":n,"io_uring":n,"ioctl_nvme":n}}
    """
    out = {}
    with open(path, newline="") as f:
        r = csv.reader(f)
        header = next(r)
        idx = {h:i for i,h in enumerate(header)}
        ip = idx.get("path"); irw = idx.get("rw"); ia = idx.get("action"); icmd = idx.get("command_type")
        for row in r:
            act = (row[ia] if ia is not None and ia < len(row) else "").strip().upper()
            if act != "I":
                continue
            rw = (row[irw] if irw is not None and irw < len(row) else "").strip().upper()
            if not rw.startswith("W"):
                continue

            p = (row[ip] if ip is not None and ip < len(row) else "").strip()
            if not p and not include_unmapped:
                continue
            if not p:
                p = "[UNMAPPED]"
            base = os.path.basename(p) if p != "[UNMAPPED]" else p

            cmd = (row[icmd] if icmd is not None and icmd < len(row) else "").strip().lower()

            # 매칭 순서 중요: passthru -> ioctl
            key = None
            if "pwrite" in cmd:
                key = "pwrite"
            elif "io_submit" in cmd or "libaio" in cmd:
                key = "libaio"
            elif "io_uring" in cmd:
                key = "io_uring"
            elif "nvme_setup_cmd" in cmd:
                key = "ioctl_nvme"
            else:
                continue

            d = out.setdefault(base, {"pwrite":0,"libaio":0,"io_uring":0,"ioctl_nvme":0})
            d[key] += 1
    return out


def plot_file_pie(agg, out_path, title, dpi=150):
    agg = {k:v for k,v in agg.items() if v > 0}
    if not agg:
        print("No data to plot.", file=sys.stderr)
        return
    items = sorted(agg.items(), key=lambda x: x[1], reverse=True)
    labels = [k for k,_ in items]
    sizes  = [v for _,v in items]
    total  = sum(sizes)

    fig, ax = plt.subplots(figsize=(9,7))
    wedges, _ = ax.pie(
        sizes,
        startangle=90,
        labels=None,
        autopct=None,
        wedgeprops=dict(linewidth=0.5, edgecolor="white")
    )
    ax.set_title(title)
    ax.axis('equal')

    legend_labels = [f"{name} — {val} ({val/total:.1%})" for name, val in items]
    ax.legend(
        wedges, legend_labels,
        title="Files (basename)",
        loc="center left",
        bbox_to_anchor=(1.02, 0.5),
        frameon=False
    )

    plt.tight_layout()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    plt.savefig(out_path, dpi=dpi, bbox_inches="tight")
    print(f"Wrote: {out_path}", file=sys.stderr)


def plot_five_command_pies_per_files(file_cmd_counts, selected_files, out_path, dpi=150):
    """
    selected_files: 첫 번째 파이에서 사용된 상위 파일 리스트(“Others” 제외, 순서 유지).
    file_cmd_counts: {basename: {pwrite,libaio,io_uring,ioctl_nvme}}
    5개 파이를 2x3 배치로 그림(한 칸은 비게 될 수 있음).
    """
    cmds = ["pwrite","libaio","io_uring","ioctl_nvme"]
    titles = {
        "pwrite": "pwrite by file",
        "libaio": "libaio (io_submit) by file",
        "io_uring": "io_uring by file",
        "ioctl_nvme": "nvme ioctl by file",
    }

    def values_for(cmd):
        vals = []
        for f in selected_files:
            d = file_cmd_counts.get(f, {})
            vals.append(int(d.get(cmd, 0)))
        return vals

    # 2x3 레이아웃
    fig, axes = plt.subplots(2, 3, figsize=(16, 10))
    axes = axes.flatten()

    made_any = False
    for ax, cmd in zip(axes, cmds + [None]):  # 마지막 한 칸 남으면 None
        if cmd is None:
            ax.axis('off')
            ax.text(0.5, 0.5, " ", ha="center", va="center")
            continue
        vals = values_for(cmd)
        if sum(vals) <= 0:
            ax.text(0.5, 0.5, f"No data for {cmd}", ha="center", va="center")
            ax.axis('off')
            continue
        made_any = True
        wedges, _ = ax.pie(
            vals,
            startangle=90,
            labels=None,
            autopct=None,
            wedgeprops=dict(linewidth=0.5, edgecolor="white")
        )
        ax.set_title(titles[cmd])
        ax.axis('equal')
        total = sum(vals)
        legend_labels = [f"{name} — {val} ({(val/total):.1%})" for name, val in zip(selected_files, vals)]
        ax.legend(
            wedges, legend_labels,
            loc="center left", bbox_to_anchor=(1.02, 0.5), frameon=False, title="Files"
        )

    plt.tight_layout()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    plt.savefig(out_path, dpi=dpi, bbox_inches="tight")
    if made_any:
        print(f"Wrote: {out_path}", file=sys.stderr)
    else:
        print("No command-type data to plot for any file.", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(
        description="Pie chart of write_count grouped by file basename; plus a 2x2 pies (pwrite/libaio/io_uring/nvme ioctl) showing per-file counts"
    )
    ap.add_argument("--counts-csv", help="rw_counts_by_file.csv (from rw_counts.py)")
    ap.add_argument("--lba-csv", help="lba_to_file_data.csv or lba_to_file_with_cmd.csv")
    ap.add_argument("--out", required=True, help="output PNG path for file-basename pie; 4-pie figure saved as *_cmd4.png")
    ap.add_argument("--top", type=int, default=15, help="show top N slices, group the rest as 'Others' in file-basename pie")
    ap.add_argument("--include-unmapped", action="store_true", help="include [UNMAPPED] entries")
    ap.add_argument("--title", default="Write request count by file (basename)", help="figure title")
    ap.add_argument("--dpi", type=int, default=150, help="output dpi")
    args = ap.parse_args()

    if not args.counts_csv and not args.lba_csv:
        print("Provide --counts-csv or --lba-csv", file=sys.stderr)
        sys.exit(1)

    # --- 기존 파일-basename 파이 ---
    if args.counts_csv:
        agg = load_counts_from_counts_csv(args.counts_csv, include_unmapped=args.include_unmapped)
    else:
        agg = load_counts_from_lba_csv(args.lba_csv, include_unmapped=args.include_unmapped)

    agg = {k:v for k,v in agg.items() if v > 0}
    if not agg:
        print("No data to plot.", file=sys.stderr)
        sys.exit(0)

    items = sorted(agg.items(), key=lambda x: x[1], reverse=True)
    if args.top and len(items) > args.top:
        top_items = items[:args.top]
        others_sum = sum(v for _,v in items[args.top:])
        top_items.append(("Others", others_sum))
        items = top_items

    # 첫 번째 파이 저장
    out_main = args.out
    plot_file_pie(dict(items), out_main, args.title, dpi=args.dpi)

    # --- NEW: 4분할 파이 (파일별 커맨드 카운트 분포) ---
    # 첫 파이의 개별 파일(“Others” 제외) 순서를 그대로 사용
    selected_files = [name for name, _ in items if name != "Others"]

    # 출력 경로 결정
    if out_main.lower().endswith(".png"):
        out_cmdN = out_main[:-4] + "_cmd5.png"
    else:
        out_cmdN = out_main + "_cmd5.png"

    # 파일별 커맨드 카운트 로딩
    if args.counts_csv:
        file_cmd_counts = load_file_cmd_counts_from_counts_csv(args.counts_csv, include_unmapped=args.include_unmapped)
    else:
        file_cmd_counts = load_file_cmd_counts_from_lba_csv(args.lba_csv, include_unmapped=args.include_unmapped)

    # 5개 파이 그리기
    plot_five_command_pies_per_files(file_cmd_counts, selected_files, out_cmdN, dpi=args.dpi)

if __name__ == "__main__":
    main()
