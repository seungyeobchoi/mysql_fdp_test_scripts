import matplotlib.pyplot as plt
import pandas as pd
import sys
import os

def read_bw_log(filepath):
    df = pd.read_csv(filepath, comment='#', header=None,
                     names=['time_ms', 'bw_kbps', 'col3', 'col4', 'col5'])
    df['time_sec'] = df['time_ms'] / 1000.0
    df['bw_mbps'] = df['bw_kbps'] / 1024.0
    return df

def read_latency_log(filepath):
    df = pd.read_csv(filepath, comment='#', header=None,
                     names=['time_ms', 'lat_ns', 'col3', 'col4', 'col5'])
    df['time_sec'] = df['time_ms'] / 1000.0
    df['lat_us'] = df['lat_ns'] / 1000.0
    return df

def filter_range(df, start, end):
    return df[(df['time_sec'] >= start) & (df['time_sec'] <= end)]

def plot_raw(ax, x, y, label, ylabel):
    ax.plot(x, y, label=label, linewidth=1)
    ax.grid(True)
    ax.legend()
    ax.set_ylabel(ylabel)

def main(bw_logs, lat_logs, base_output, start, end):
    fig, axs = plt.subplots(2, 1, figsize=(12, 14), sharex=True)

    # Bandwidth subplot
    axs[0].set_title("Bandwidth Over Time")
    for bw_file in bw_logs:
        if os.path.exists(bw_file):
            df_bw = filter_range(read_bw_log(bw_file), start, end)
            label = os.path.basename(bw_file).split('_')[0]  # e.g., RUH0
            plot_raw(axs[0], df_bw['time_sec'], df_bw['bw_mbps'], label, "MB/s")

    # Latency subplot
    axs[1].set_title("Latency Over Time")
    axs[1].set_xlabel("Time (sec)")
    for lat_file in lat_logs:
        if os.path.exists(lat_file):
            df_lat = filter_range(read_latency_log(lat_file), start, end)
            label = os.path.basename(lat_file).split('_')[0]  # e.g., RUH0
            plot_raw(axs[1], df_lat['time_sec'], df_lat['lat_us'], label, "Latency (µs)")

    plt.tight_layout()

    # Output filename
    output_file = f"{base_output}_{int(start)}_{int(end)}.png"
    plt.savefig(output_file)
    print(f"[INFO] Plot saved as {output_file} (Range: {start}-{end} sec)")

if __name__ == "__main__":
    if len(sys.argv) < 6:
        print("Usage: python plot_fio_multi.py <base_output> <start_sec> <end_sec> <bw_log1> <bw_log2> ... --lat <lat_log1> <lat_log2> ...")
        sys.exit(1)

    # 인자 파싱
    try:
        lat_index = sys.argv.index("--lat")
    except ValueError:
        print("Error: Missing '--lat' separator between bw and lat files.")
        sys.exit(1)

    base_output = sys.argv[1]
    start = float(sys.argv[2])
    end = float(sys.argv[3])
    bw_logs = sys.argv[4:lat_index]
    lat_logs = sys.argv[lat_index + 1:]

    main(bw_logs, lat_logs, base_output, start, end)
