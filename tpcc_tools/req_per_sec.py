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


# <<< write_bytes 컬럼 위치 찾기
def detect_write_bytes_col(hdr):
    """
    헤더에서 write_bytes 컬럼 인덱스를 찾는다.
    이름이 정확히 write_bytes 아니더라도 'write_bytes'를 포함하면 잡아줌.
    """
    for i, h in enumerate(hdr):
        hl = h.strip().lower()
        if "write_bytes" in hl:
            return i
    return None
# >>>


def time_to_seconds(raw_t, unit):
    if unit in ("ms", "msec"):
        return float(raw_t) / 1000.0
    if unit in ("us", "usec"):
        return float(raw_t) / 1_000_000.0
    if unit in ("ns", "nsec"):
        return float(raw_t) / 1_000_000_000.0
    return float(raw_t)


def load_req_per_sec(csv_path):
    """
    CSV에서 per-second 요청 수 시계열(xs, counts)과
    write_bytes 총합(total_bytes)를 계산해서 리턴.
    """
    if not os.path.exists(csv_path):
        print(f"[WARN] CSV not found: {csv_path}", file=sys.stderr)
        return None, None, None  # <<< 변경

    with open(csv_path, newline="") as f:
        r = csv.reader(f)
        try:
            hdr = next(r)
        except StopIteration:
            print(f"[WARN] Empty CSV: {csv_path}", file=sys.stderr)
            return None, None, None  # <<< 변경

        i_time, unit = detect_time_col(hdr)
        i_wbytes = detect_write_bytes_col(hdr)  # <<< 추가

        times_sec = []
        total_bytes = 0  # <<< 추가

        for row in r:
            if not row or len(row) <= i_time:
                continue
            # 시간 처리
            try:
                t_sec = time_to_seconds(row[i_time], unit)
                times_sec.append(t_sec)
            except Exception:
                # 시간 파싱 실패 시 이 row는 스킵
                continue

            # write_bytes 합산
            if i_wbytes is not None and len(row) > i_wbytes:
                val = row[i_wbytes].strip()
                if val != "":
                    try:
                        # 정수/실수 다 받아줌
                        total_bytes += float(val)
                    except Exception:
                        # 숫자 변환 안 되면 무시
                        pass

    if not times_sec:
        return None, None, None  # <<< 변경

    t0 = times_sec[0]
    rel = [t - t0 for t in times_sec]

    max_rel = max(rel)
    n_bins = int(math.floor(max_rel)) + 1

    counts = [0] * n_bins
    for v in rel:
        idx = int(v)
        if 0 <= idx < n_bins:
            counts[idx] += 1

    xs = list(range(n_bins))
    return xs, counts, total_bytes  # <<< 변경


def moving_average(y, window):
    if window <= 1:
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
        description="Plot per-second request count over time from multiple CSVs"
    )
    ap.add_argument("--csv", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="Requests per second (per file)")
    ap.add_argument("--ma-window", type=int, default=0,
                    help="Moving average window in seconds (0 = disabled)")
    args = ap.parse_args()

    fig, ax = plt.subplots(figsize=(12, 6))

    any_series = False
    use_ma = (args.ma_window > 0)

    # --- 색 + 선 스타일 조합 준비 ---
    base_colors = plt.cm.tab20.colors
    linestyles = ["-", "--", "-.", ":"]
    style_cycle = cycle(
        (c, ls) for ls in linestyles for c in base_colors
    )

    # 파일별 write_bytes 총합 출력용
    print("=== Per-file total write_bytes ===")  # <<< 추가

    for path in args.csv:
        xs, ys, total_bytes = load_req_per_sec(path)  # <<< 변경
        if xs is None or ys is None:
            continue

        base = os.path.basename(path)
        label = base
        if base.startswith("offsets_size_"):
            label = base[len("offsets_size_"):]
        if label.endswith(".csv"):
            label = label[:-4]

        # 총 write_bytes 정보 출력 (MiB/GiB 단위도 같이 표시)
        if total_bytes is not None:
            mib = total_bytes / (1024**2)
            gib = total_bytes / (1024**3)
            # stdout으로 출력
            print(f"{label}: {total_bytes:.0f} bytes ({mib:.2f} MiB, {gib:.3f} GiB)")  # <<< 추가

        color, ls = next(style_cycle)

        if use_ma:
            ys_ma = moving_average(ys, args.ma_window)
            ax.plot(
                xs,
                ys_ma,
                linewidth=0.8,
                linestyle=ls,
                color=color,
                alpha=0.9,
                label=f"{label} (MA {args.ma_window}s)",
            )
        else:
            ax.plot(
                xs,
                ys,
                linewidth=0.6,
                linestyle=ls,
                color=color,
                alpha=0.9,
                label=label,
            )

        any_series = True

    if not any_series:
        print("[ERROR] No valid data", file=sys.stderr)
        sys.exit(1)

    ax.set_xlabel("Time (seconds from first write in each file)")
    ax.set_ylabel("Requests per second")
    ax.set_title(args.title)
    ax.grid(True, linestyle="--", alpha=0.3)

    # legend outside
    ax.legend(loc="center left", bbox_to_anchor=(1, 0.5), fontsize=8)

    fig.tight_layout(rect=[0, 0, 0.95, 1.0])
    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    fig.savefig(args.out, dpi=150)
    print(f"Wrote: {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
