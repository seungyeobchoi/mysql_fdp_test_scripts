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
    p.add_argument("--files", nargs=7, required=True,
                   help="7 CSV files: original_fdp_off, original_fdp_on, ext4_1, ext4_2, ext4_3, ext4_dblwr, ext4_all_types")
    p.add_argument("--mbmw", nargs=7, type=float, required=True,
                   help="Reference MBMW for each file")
    p.add_argument("--hbmw", nargs=7, type=float, required=True,
                   help="Reference HBMW for each file")
    p.add_argument("--out", default="", help="Output image")
    args = p.parse_args()

    label = [
        "Vanilla_fdp_off",
        "Vanilla_fdp_on",
        "Strategy_B",
        "Strategy_C",
        "Strategy_D",
        "Strategy_DBLWR",
        "Strategy_A",
    ]

    plt.figure(figsize=(10,6))

    for i, f in enumerate(args.files):
        df = process_file(f, args.mbmw[i], args.hbmw[i])
        plt.plot(df["time_rel"], df["waf"], label=label[i], linewidth=2)

    plt.xlabel("Relative Time (seconds)")
    plt.ylabel("WAF")
    plt.title("WAF over Relative Time (7 Experiments)")
    plt.grid(True, linestyle="--", alpha=0.6)

    plt.legend(fontsize=10, loc="best", frameon=True, framealpha=0.9,
               borderpad=1.2, labelspacing=1.0, handlelength=3.0)

    plt.tight_layout()

    if args.out:
        plt.savefig(args.out, dpi=150)
        print(f"Saved to {args.out}")
    else:
        plt.show()

if __name__ == "__main__":
    main()
