#!/usr/bin/env python3
import pandas as pd
import matplotlib.pyplot as plt
import argparse

def parse_time_to_seconds(tstr):
    day, hh, mm, ss = tstr.split(":")
    sec = float(ss)
    return (int(day)*24*3600) + int(hh)*3600 + int(mm)*60 + sec

def process_file(path, mbmw0, hbmw0):
    df = pd.read_csv(path, skipinitialspace=True)
    df.columns = ["time","waf","mbmw","hbmw"]

    df["time_sec"] = df["time"].apply(parse_time_to_seconds)
    df["time_rel"] = df["time_sec"] - df["time_sec"].iloc[0]

    df["mbmw_adj"] = df["mbmw"] - mbmw0
    df["hbmw_adj"] = df["hbmw"] - hbmw0
    return df

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--files", nargs=3, required=True,
                   help="CSV files: original, only_dblwr, all_types")
    p.add_argument("--mbmw", nargs=3, type=float, required=True)
    p.add_argument("--hbmw", nargs=3, type=float, required=True)
    p.add_argument("--out", default="", help="Output image")

    args = p.parse_args()

    # ---------------------------------------------------------
    # ★ 시리즈 이름 하드코딩
    # ---------------------------------------------------------
    labels = [
        "original",
        "FDP(only dblwr)",
        "FDP(all types)",
    ]

    # ---------------------------------------------------------
    # ★ x축(index) 제한 하드코딩 (TPM 스크립트와 동일)
    # ---------------------------------------------------------
    MAX_INDEX = {
        "original": float("inf"),   # 끝까지
        "FDP(only dblwr)": 87,
        "FDP(all types)": 143,
    }
    # ---------------------------------------------------------

    plt.figure(figsize=(10, 6))

    for i, f in enumerate(args.files):
        df = process_file(f, args.mbmw[i], args.hbmw[i])
        name = labels[i]

        # limit 적용
        limit = MAX_INDEX[name]
        df_len = len(df)

        if limit < df_len:
            df = df.iloc[:limit]

        print(f"[INFO] {name}: total={df_len}, used={len(df)}")

        # x축 = time_rel(minutes)
        plt.plot(df["time_rel"] / 60, df["waf"], label=name, linewidth=2)

    plt.xlabel("Relative Time (minutes)")
    plt.ylabel("WAF")
    plt.title("WAF over Relative Time")
    plt.grid(True, linestyle="--", alpha=0.6)

    plt.legend(fontsize=13, loc="best", frameon=True, framealpha=0.9,
               borderpad=1.2, labelspacing=1.0, handlelength=3.0)

    plt.tight_layout()

    if args.out:
        plt.savefig(args.out, dpi=150)
        print(f"Saved to {args.out}")
    else:
        plt.show()

if __name__ == "__main__":
    main()
