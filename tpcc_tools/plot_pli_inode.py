#!/usr/bin/env python3
import csv, sys, re, os
import matplotlib.pyplot as plt
from matplotlib import cm
from matplotlib.patches import Patch
from collections import Counter

"""
사용법:
  python3 plot_pli_pies.py input.csv [output.png]

기능:
- comm == "nvme:WRITE pli=?" 이면서 action == "I" 만 집계
- /mnt/fdp 전체 포함 (tpcc는 'tpcc/...'로, 그 외는 '/mnt/fdp/' 이후 부분으로 축약)
- PLI 0~6 별 파이차트 7개를 한 장에 저장
- 파일별 색상을 전 그래프에서 통일 (공통 범례 제공)
"""

WRITE_RE = re.compile(r'^nvme:WRITE pli=(\d+)$')
PREFIX_ALL = '/mnt/fdp/'
PREFIX_TPCC = '/mnt/fdp/tpcc/'

MAX_LABELS_PER_PIE = 8     # 각 PLI 파이에서 상위 N개만 표시 + (other)
OTHER_LABEL = "(other)"

def label_from_row(path: str, inode: str) -> str:
    p = (path or "").strip()
    if p.startswith(PREFIX_TPCC):
        rest = p[len(PREFIX_TPCC):]
        return rest or "(tpcc root)"
    if p.startswith(PREFIX_ALL):
        rest = p[len(PREFIX_ALL):]
        return rest or "(fdp root)"
    if p:
        return os.path.basename(p)
    inode = (inode or "").strip()
    return f"inode:{inode}" if inode else "(unknown)"

def group_small_slices(counts: Counter, max_labels=8, other_label="(other)"):
    if len(counts) <= max_labels:
        return counts
    items = counts.most_common()
    head = items[:max_labels]
    tail = items[max_labels:]
    grouped = Counter(dict(head))
    grouped[other_label] = sum(v for _, v in tail)
    return grouped

def build_global_palette(per_pli_grouped):
    """
    per_pli_grouped: {pli: Counter(label->count)}  // 이미 (other) 포함된 상태
    전 PLI에 등장하는 라벨의 total count 기준으로 정렬해
    tab20 팔레트에서 일관 색상 매핑을 만든다.
    (other)는 고정 회색.
    """
    global_counts = Counter()
    for counts in per_pli_grouped.values():
        global_counts.update(counts)

    labels = [lbl for lbl in global_counts.keys() if lbl != OTHER_LABEL]
    # 총합 내림차순, 이름 오름차순으로 안정 정렬
    labels.sort(key=lambda k: (-global_counts[k], k))

    cmap = cm.get_cmap("tab20")
    color_map = {}
    for i, lbl in enumerate(labels):
        color_map[lbl] = cmap(i % cmap.N)
    color_map[OTHER_LABEL] = (0.8, 0.8, 0.8, 1.0)  # 고정 회색
    return color_map, labels + ([OTHER_LABEL] if OTHER_LABEL in global_counts else [])

def main():
    if len(sys.argv) < 2:
        print(f"사용법: {sys.argv[0]} input.csv [output.png]")
        sys.exit(1)
    infile = sys.argv[1]
    outfile = (sys.argv[2] if len(sys.argv) >= 3
               else os.path.splitext(infile)[0] + "_pli_pies.png")

    # 1) CSV 로드 & 집계
    per_pli_raw = {pli: Counter() for pli in range(7)}
    with open(infile, newline="") as f:
        r = csv.DictReader(f)
        for row in r:
            if (row.get("action") or "").strip() != "I":
                continue
            m = WRITE_RE.match((row.get("comm") or "").strip())
            if not m:
                continue
            pli = int(m.group(1))
            if not (0 <= pli <= 6):
                continue
            label = label_from_row(row.get("path") or "", row.get("inode") or "")
            per_pli_raw[pli][label] += 1

    # 2) 각 PLI에서 상위 N개 + (other)로 축소
    per_pli_grouped = {pli: group_small_slices(cnts, MAX_LABELS_PER_PIE, OTHER_LABEL)
                       for pli, cnts in per_pli_raw.items()}

    # 3) 전 PLI 공통 팔레트 생성(라벨별 색 통일)
    color_map, legend_order = build_global_palette(per_pli_grouped)

    # 4) 그림 생성: 2x4(마지막 비움), 범례는 아래쪽 공통 표시
    fig, axes = plt.subplots(2, 4, figsize=(18, 9))
    axes = axes.flatten()

    total_sum = 0
    for pli in range(7):
        ax = axes[pli]
        counts = per_pli_grouped[pli]
        ax.set_title(f"PLI {pli}")

        if not counts:
            ax.text(0.5, 0.5, "no data", ha="center", va="center")
            ax.axis("off")
            continue

        # 조각 라벨 없음(겹침 방지). 색상만 사용.
        labels = list(counts.keys())
        sizes  = [counts[k] for k in labels]
        colors = [color_map.get(lbl, (0.5, 0.5, 0.5, 1.0)) for lbl in labels]

        ax.pie(sizes, labels=None, autopct=None, startangle=90,
               counterclock=False, colors=colors, wedgeprops=dict(linewidth=0.5, edgecolor='white'))
        ax.axis("equal")
        total_sum += sum(sizes)

    # 마지막 서브플롯은 비움
    axes[7].axis("off")

    # 5) 공통 범례(라벨 색 고정). 너무 많으면 여러 열로 나눠 표기.
    legend_handles = [Patch(facecolor=color_map[lbl], edgecolor='white', label=lbl)
                      for lbl in legend_order]
    # 범례를 아래쪽 전체에 배치
    fig.legend(handles=legend_handles, loc="lower center", ncol=4, frameon=False)

    fig.suptitle(f"File usage per PLI (from {os.path.basename(infile)}, total={total_sum})", fontsize=14)
    plt.tight_layout(rect=[0, 0.08, 1, 0.92])  # 아래 범례 공간 확보
    plt.savefig(outfile, dpi=200)
    print(f"저장 완료: {outfile}")

if __name__ == "__main__":
    main()
