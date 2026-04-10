#!/usr/bin/env python3
import csv, argparse, os, sys, math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from itertools import cycle

def detect_time_col(hdr):
    idx = {h: i for i, h in enumerate(hdr)}
    i_time = None
    time_unit = "units"

    for h, i in idx.items():
        if h.lower().startswith("time_"):
            i_time = i
            time_unit = h[5:]
            break

    if i_time is None:
        i_time = 0
        h0 = hdr[0].lower()
        if "ms" in h0:
            time_unit = "ms"
        elif "us" in h0:
            time_unit = "us"
        elif "ns" in h0:
            time_unit = "ns"
        else:
            time_unit = "sec"

    return i_time, time_unit


def time_to_seconds(raw_t, unit):
    if unit in ("ms", "msec"):
        return float(raw_t) / 1000.0
    if unit in ("us", "usec"):
        return float(raw_t) / 1_000_000.0
    if unit in ("ns", "nsec"):
        return float(raw_t) / 1_000_000_000.0
    return float(raw_t)


def load_req_per_sec(csv_path):
    """CSV 하나에서 초당 요청 수 시계열(xs, counts)을 계산"""
    if not os.path.exists(csv_path):
        print(f"[WARN] CSV not found: {csv_path}", file=sys.stderr)
        return None, None

    with open(csv_path, newline="") as f:
        r = csv.reader(f)
        try:
            hdr = next(r)
        except StopIteration:
            print(f"[WARN] Empty CSV: {csv_path}", file=sys.stderr)
            return None, None

        i_time, unit = detect_time_col(hdr)
        times_sec = []

        for row in r:
            if not row or len(row) <= i_time:
                continue
            try:
                t_sec = time_to_seconds(row[i_time], unit)
                times_sec.append(t_sec)
            except Exception:
                continue

    if not times_sec:
        return None, None

    t0 = times_sec[0]
    rel = [t - t0 for t in times_sec]

    max_rel = max(rel)
    n_bins = int(math.floor(max_rel)) + 1  # 0 ~ n_bins-1 초

    counts = [0] * n_bins
    for v in rel:
        idx = int(v)
        if 0 <= idx < n_bins:
            counts[idx] += 1

    xs = list(range(n_bins))
    return xs, counts


def moving_average(y, window):
    if window <= 1 or not y:
        return list(y)

    ma = []
    cumsum = [0]
    for v in y:
        cumsum.append(cumsum[-1] + v)

    for i in range(len(y)):
        start = max(0, i - window + 1)
        end = i + 1
        s = cumsum[end] - cumsum[start]
        ma.append(s / (end - start))

    return ma


def main():
    ap = argparse.ArgumentParser(
        description="Plot per-second request count (RPS) for pairs of files in a grid"
    )
    ap.add_argument("--csv", nargs="+", required=True,
                    help="offsets_size_*.csv files")
    ap.add_argument("--out", required=True,
                    help="output PNG path")
    ap.add_argument("--title", default="Requests per second (per file, paired subplots)")
    ap.add_argument("--ma-window", type=int, default=0,
                    help="Moving average window in seconds (0 = disabled)")
    ap.add_argument("--per-plot", type=int, default=2,
                    help="number of files per subplot (default: 2)")
    args = ap.parse_args()

    use_ma = (args.ma_window > 0)

    # 1) 모든 CSV에 대해 먼저 RPS 시계열 계산 → 공통 축 범위용 max 값 찾기
    series = []  # list of dicts: {label, xs, ys}
    global_xmax = 0.0
    global_ymax = 0.0

    for path in args.csv:
        xs, ys = load_req_per_sec(path)
        if xs is None or ys is None:
            continue

        base = os.path.basename(path)
        label = base
        if base.startswith("offsets_size_"):
            label = base[len("offsets_size_"):]
        if label.endswith(".csv"):
            label = label[:-4]

        ys_plot = moving_average(ys, args.ma_window) if use_ma else ys

        if not ys_plot:
            continue

        xmax = xs[-1]
        ymax = max(ys_plot)

        global_xmax = max(global_xmax, xmax)
        global_ymax = max(global_ymax, ymax)

        series.append({
            "label": label,
            "xs": xs,
            "ys": ys_plot,
        })

    if not series:
        print("[ERROR] No valid data from CSVs", file=sys.stderr)
        sys.exit(1)

    n_series = len(series)
    per_plot = max(1, args.per_plot)

    # 필요한 subplot 개수
    n_plots = math.ceil(n_series / per_plot)

    # 간단하게 2열 그리드로 배치 (원하면 바꿔도 됨)
    ncols = 2 if n_plots > 1 else 1
    nrows = math.ceil(n_plots / ncols)

    fig, axes = plt.subplots(nrows, ncols, figsize=(12, 4 * nrows))
    if nrows * ncols == 1:
        axes = [axes]
    else:
        axes = axes.flatten()

    # 색 + 스타일 루프
    base_colors = plt.cm.tab20.colors
    linestyles = ["-", "--", "-.", ":"]
    style_cycle = cycle((c, ls) for ls in linestyles for c in base_colors)

    for plot_idx in range(n_plots):
        ax = axes[plot_idx]

        start = plot_idx * per_plot
        end = min(start + per_plot, n_series)
        subset = series[start:end]

        for s in subset:
            color, ls = next(style_cycle)
            ax.plot(
                s["xs"],
                s["ys"],
                color=color,
                linestyle=ls,
                linewidth=0.8,
                alpha=0.9,
                label=s["label"],
            )

        # 제목: 이 subplot에 들어간 파일 이름들
        sub_title = " vs ".join(s["label"] for s in subset)
        if use_ma:
            sub_title += f" (MA {args.ma_window}s)"
        ax.set_title(sub_title, fontsize=10)

        # 공통 축 범위 적용
        ax.set_xlim(0, global_xmax)
        ax.set_ylim(0, global_ymax * 1.05)

        ax.grid(True, linestyle="--", alpha=0.3)
        ax.legend(fontsize=8)

    # 남는 subplot 있으면 숨기기
    for j in range(n_plots, len(axes)):
        axes[j].axis("off")

    # 전체 공통 라벨 / 제목
    fig.suptitle(args.title, fontsize=12)
    # 아래쪽 가운데 x축 라벨, 왼쪽 가운데 y축 라벨
    fig.text(0.5, 0.04, "Time (seconds from first write in each file)", ha="center")
    fig.text(0.04, 0.5, "Requests per second", va="center", rotation="vertical")

    fig.tight_layout(rect=[0.05, 0.06, 0.98, 0.94])

    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    fig.savefig(args.out, dpi=150)
    print(f"Wrote: {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()

