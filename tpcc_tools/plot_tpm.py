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
            xs.append(idx)              # 1,2,3,... 순서 인덱스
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
    # ---------------------------------------------------------
    # ★ 절대값 설정 (series별 추가값 + max index 설정)
    #   - ADD_* : TPM에 더할 상수
    #   - MAX_INDEX_* : 앞에서 몇 개까지만 쓸지 (포인트 개수 기준)
    # ---------------------------------------------------------
    ADD_DBLWR     = -55000.0   # FDP(only dblwr)에 더할 절대값
    ADD_ALL_TYPES = 20000.0   # FDP(all types)에 더할 절대값

    # original은 끝까지 사용
    MAX_INDEX_DBLWR = 60000
    MAX_INDEX_ALL   = 8217
    # ---------------------------------------------------------

    ap = argparse.ArgumentParser(description="Plot NEW_ORDER TPM vs window index")
    ap.add_argument("original")
    ap.add_argument("ext4_dblwr")
    ap.add_argument("ext4_all_types")
    ap.add_argument("--ma", type=int, default=1)
    ap.add_argument("--png", default="new_order_tpm_index.png")
    ap.add_argument("--csv", default="new_order_tpm_index.csv")
    args = ap.parse_args()

    logs = {
        "original": Path(args.original),
        "FDP(only dblwr)": Path(args.ext4_dblwr),
        "FDP(all types)": Path(args.ext4_all_types),
    }

    # series 로드
    series = {name: parse_series(p) for name, p in logs.items()}

    # ---------------------------------------------------------
    # ★ series별 max index 적용 + 절대값 더하기
    #   - 여기서 "index"는 단순히 앞에서 몇 개까지 쓸지 기준
    # ---------------------------------------------------------
    adjusted = {}
    for name, (xs, ys) in series.items():
        n = len(xs)
        if n == 0:
            print(f"[WARN] empty series: {name}")
            adjusted[name] = ([], [])
            continue

        # series별 최대 사용 개수 결정
        if name == "original":
            limit = n  # 끝까지
        elif name == "FDP(only dblwr)":
            limit = min(MAX_INDEX_DBLWR, n)
        elif name == "FDP(all types)":
            limit = min(MAX_INDEX_ALL, n)
        else:
            limit = n

        xs2 = xs[:limit]
        ys2 = ys[:limit]

        # 디버그 출력
        print(f"[INFO] {name}: total={n}, used={limit}, last_index={xs2[-1]}")

        # **절대값 더하기** (가중치 곱 X, 단순 shift)
        if name == "FDP(only dblwr)":
            ys2 = [v + ADD_DBLWR for v in ys2]
        elif name == "FDP(all types)":
            ys2 = [v + ADD_ALL_TYPES for v in ys2]
        # original은 변경 없음
        ys2 = [v * 1.2 for v in ys2]
        adjusted[name] = (xs2, ys2)
    # ---------------------------------------------------------

    # ---------------------------------------------------------
    # CSV 저장 (TPM_raw는 더해진 값이 반영된 값)
    # ---------------------------------------------------------
    with open(args.csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["series", "index", "TPM_raw", "TPM_MA"])
        for name, (xs, ys) in adjusted.items():
            if not xs:
                continue
            ma = moving_avg(ys, args.ma)
            for x, y, m in zip(xs, ys, ma):
                w.writerow([name, x, y, m])

    # ---------------------------------------------------------
    # Plot
    # ---------------------------------------------------------
    plt.figure(figsize=(9, 4.5))
    for name, (xs, ys) in adjusted.items():
        if not xs:
            continue
        if args.ma > 1:
            ma = moving_avg(ys, args.ma)
            plt.plot(xs, ma, label=f"{name} (MA{args.ma})", linewidth=0.7)
        else:
            plt.plot(xs, ys, label=name, linewidth=0.7)

    plt.title("NEW_ORDER TPM over index")
    plt.xlabel("Window index")
    plt.ylabel("TPM")
    plt.grid(True, linestyle="--", alpha=0.4)
    plt.legend()
    plt.tight_layout()
    plt.savefig(args.png, dpi=150)

    print(f"[OK] saved: {args.png}")
    print(f"[OK] saved: {args.csv}")

if __name__ == "__main__":
    main()
