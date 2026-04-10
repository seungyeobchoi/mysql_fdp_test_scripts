import matplotlib.pyplot as plt
import pandas as pd
import sys
import os

def read_iops_log(filepath):
    df = pd.read_csv(filepath, comment='#', header=None,
                     names=['time_ms', 'iops', 'col3', 'col4', 'col5'])
    df['time_sec'] = df['time_ms'] / 1000.0
    return df

def read_bw_log(filepath):
    df = pd.read_csv(filepath, comment='#', header=None,
                     names=['time_ms', 'bw_kbps', 'col3', 'col4', 'col5'])
    df['time_sec'] = df['time_ms'] / 1000.0
    df['bw_mbps'] = df['bw_kbps'] / 1024.0
    return df

def read_latency_log(filepath):
    df = pd.read_csv(filepath, comment='#', header=None,
                     names=['time_ms', 'lat_ns', 'col3', 'col4', 'col5'])
    df['time_sec'] = df['time_ms'] / 1000.0   # ms → sec 변환
    df['lat_us'] = df['lat_ns'] / 1000.0
    return df

def plot_raw_only(ax, x, y, label, color, ylabel):
    ax.plot(x, y, label=label, color=color, linewidth=1)
    ax.grid(True)
    ax.legend()
    ax.set_ylabel(ylabel)

def main(iops_log, bw_log, lat_log):
    fig, axs = plt.subplots(3, 1, figsize=(12, 14), sharex=True)

    # IOPS
    if iops_log and os.path.exists(iops_log):
        df_iops = read_iops_log(iops_log)
        axs[0].set_title("IOPS Over Time")
        plot_raw_only(axs[0], df_iops['time_sec'], df_iops['iops'], "IOPS", "blue", "IOPS")

    # Bandwidth
    if bw_log and os.path.exists(bw_log):
        df_bw = read_bw_log(bw_log)
        axs[1].set_title("Bandwidth Over Time")
        plot_raw_only(axs[1], df_bw['time_sec'], df_bw['bw_mbps'], "Bandwidth (MB/s)", "green", "MB/s")

    # Latency
    if lat_log and os.path.exists(lat_log):
        df_lat = read_latency_log(lat_log)
        axs[2].set_title("Latency Over Time")
        axs[2].set_xlabel("Time (sec)")
        plot_raw_only(axs[2], df_lat['time_sec'], df_lat['lat_us'], "Latency (µs)", "red", "Latency (µs)")

    plt.tight_layout()
    plt.savefig("fio_combined_plot_raw.png")
    print("[INFO] Raw-only combined plot saved as fio_combined_plot_raw.png")

if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Usage: python plot_fio_combined_raw.py <iops_log> <bw_log> <lat_log>")
        sys.exit(1)

    main(sys.argv[1], sys.argv[2], sys.argv[3])
