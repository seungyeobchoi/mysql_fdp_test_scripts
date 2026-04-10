#!/usr/bin/env python3
import re
import sys
import matplotlib.pyplot as plt

if len(sys.argv) < 2:
    print(f"사용법: {sys.argv[0]} <logfile.txt>")
    sys.exit(1)

logfile = sys.argv[1]

# "WS [nvme:WRITE pli=3]" 형태에서 pli 숫자 추출
WRITE_RE = re.compile(r'WS \[nvme:WRITE pli=(\d+)\]')

plis = []
with open(logfile, "r") as f:
    for line in f:
        m = WRITE_RE.search(line)
        if m:
            plis.append(int(m.group(1)))

if not plis:
    print("WRITE pli 패턴을 찾지 못했습니다.")
    sys.exit(0)

print(f"총 WRITE 엔트리 수: {len(plis)}")

# X축: 발생 순서 / Y축: pli 값
x = list(range(1, len(plis) + 1))

plt.figure(figsize=(10, 4))
plt.scatter(x, plis, s=10, c=plis, cmap='tab10')
plt.yticks(range(0, 7))
plt.xlabel("WRITE index (occurrence order)")
plt.ylabel("Placement Identifier (PLI)")
plt.title("PLI usage over NVMe WRITE sequence")
plt.grid(True, linestyle='--', alpha=0.5)
plt.tight_layout()

outfile = logfile.rsplit('.', 1)[0] + "_pli_usage.png"
plt.savefig(outfile, dpi=200)
print(f"그래프 저장 완료: {outfile}")

plt.show()
