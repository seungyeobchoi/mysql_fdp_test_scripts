#!/usr/bin/env python3
import re, sys, csv, argparse
import matplotlib.pyplot as plt
from pathlib import Path
from collections import deque

RE_IS_NEW_ORDER = re.compile(r"^\[Current\]\s+NEW_ORDER\b")
RE_TPM = re.compile(r"\bTPM:\s*([0-9.]+)")

def parse_series(path: Path):
    xs, ys = [], []
    if not path.exists():
        print(f"[WARN] file not found: {path}", file=sys.stderr)
        return xs, ys
    idx = 0
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not RE_IS_NEW_ORDER.search(line):
                continue
            m = RE_TPM.search(line)
            if not m:
                continue
            idx += 1
            xs.append(idx)
            ys.append(float(m.group(1)))
    return xs, ys

def moving_avg(values, k):
    if k <= 1 or not values:
        return values[:]
    out, q, s = [], deque(), 0.0
    for v in values:
        q.append(v)
        s += v
        if len(q) > k:
            s -= q.popleft()
        out.append(s / len(q))
    return out

def main():
    ap = argparse.ArgumentParser(description="Plot NEW_ORDER TPM vs window index")
    ap.add_argument("original_fdp_off")
    ap.add_argument("original_fdp_on")
    ap.add_argument("ext4_1")
    ap.add_argument("ext4_2")
    ap.add_argument("ext4_3")
    ap.add_argument("ext4_dblwr")
    ap.add_argument("ext4_all_types")
    ap.add_argument("--ma", type=int, default=1)
    ap.add_argument("--png", default="new_order_tpm_index_ext4.png")
    ap.add_argument("--csv", default="new_order_tpm_index_ext4.csv")
    args = ap.parse_args()

    logs = {
        "Vanilla_fdp_off": Path(args.original_fdp_off),
        "Vanilla_fdp_on": Path(args.original_fdp_on),
        "Strategy_B": Path(args.ext4_1),
        "Strategy_C": Path(args.ext4_2),
        "Strategy_D": Path(args.ext4_3),
        "Strategy_DBLWR": Path(args.ext4_dblwr),
        "Strategy_A": Path(args.ext4_all_types),
    }

    series = {name: parse_series(p) for name, p in logs.items()}

    # CSV 저장
    with open(args.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["series", "index", "time_sec", "TPM_raw", "TPM_MA"])
        for name, (xs, ys) in series.items():
            ma = moving_avg(ys, args.ma)
            for x, y, m in zip(xs, ys, ma):
                time_sec = (x - 1) * 10.0
                w.writerow([name, x, time_sec, y, m])

    # Plot
    plt.figure(figsize=(9, 4.5))
    for name, (xs, ys) in series.items():
        if not xs:
            continue
        time_xs = [(x - 1) * 10.0 for x in xs]
        if args.ma > 1:
            ma = moving_avg(ys, args.ma)
            plt.plot(time_xs, ma, label=f"{name} (MA{args.ma})", linewidth=0.7)
        else:
            plt.plot(time_xs, ys, label=name, linewidth=0.7)

    plt.title("NEW_ORDER TPM over time (10s interval)")
    plt.xlabel("Time (seconds)")
    plt.ylabel("TPM")
    plt.grid(True, linestyle="--", alpha=0.4)
    plt.legend()
    plt.tight_layout()
    plt.savefig(args.png, dpi=150)
    print(f"[OK] saved: {args.png}")
    print(f"[OK] saved: {args.csv}")

    # ---- 평균 TPM CLI Print ----
    print("\n===== Average TPM Results =====")
    for name, (_, ys) in series.items():
        if ys:
            avg_val = sum(ys) / len(ys)
            print(f"{name:20s} : {avg_val:.2f}")
        else:
            print(f"{name:20s} : (no data)")

if __name__ == "__main__":
    main()
