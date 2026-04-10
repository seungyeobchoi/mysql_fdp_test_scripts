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

def filter_range(df, start, end):
    return df[(df['time_sec'] >= start) & (df['time_sec'] <= end)]

def plot_raw(ax, x, y, label, color, ylabel):
    ax.plot(x, y, label=label, color=color, linewidth=1)
    ax.grid(True)
    ax.legend()
    ax.set_ylabel(ylabel)

def main(iops_log, bw_log, lat_log, base_output, start, end):
    fig, axs = plt.subplots(3, 1, figsize=(12, 14), sharex=True)

    # IOPS
    if iops_log and os.path.exists(iops_log):
        df_iops = filter_range(read_iops_log(iops_log), start, end)
        axs[0].set_title("IOPS Over Time")
        plot_raw(axs[0], df_iops['time_sec'], df_iops['iops'], "IOPS", "blue", "IOPS")

    # Bandwidth
    if bw_log and os.path.exists(bw_log):
        df_bw = filter_range(read_bw_log(bw_log), start, end)
        axs[1].set_title("Bandwidth Over Time")
        plot_raw(axs[1], df_bw['time_sec'], df_bw['bw_mbps'], "Bandwidth (MB/s)", "green", "MB/s")

    # Latency
    if lat_log and os.path.exists(lat_log):
        df_lat = filter_range(read_latency_log(lat_log), start, end)
        axs[2].set_title("Latency Over Time")
        axs[2].set_xlabel("Time (sec)")
        plot_raw(axs[2], df_lat['time_sec'], df_lat['lat_us'], "Latency (µs)", "red", "Latency (µs)")

    plt.tight_layout()

    # 자동으로 파일명 지정: base_output_start_end.png
    output_file = f"{base_output}_{int(start)}_{int(end)}.png"
    plt.savefig(output_file)
    print(f"[INFO] Plot saved as {output_file} (Range: {start}-{end} sec)")

if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("Usage: python plot_fio_range_auto.py <iops_log> <bw_log> <lat_log> <base_output> <start_sec> <end_sec>")
        sys.exit(1)

    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], float(sys.argv[5]), float(sys.argv[6]))
