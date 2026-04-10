#!/bin/bash

TARGET_SN="S77UNG0TB00662"
BLK_SIZE=4096

echo "[INFO] Searching NVMe device with SN=$TARGET_SN..."
DEV_PATH=$(nvme list | awk -v sn="$TARGET_SN" '
    NR>2 && $0 ~ sn {print $1; exit}
')

# 2. nvme list에서 못 찾으면 /dev/disk/by-id에서 검색
if [[ -z "$DEV_PATH" ]]; then
    echo "[WARN] Device not found in nvme list. Trying /dev/disk/by-id..."
    DEV_PATH=$(ls -l /dev/disk/by-id/ | grep "$TARGET_SN" | grep nvme | awk '{print $9}' | head -n 1)
    if [[ -n "$DEV_PATH" ]]; then
        DEV_PATH=$(readlink -f "/dev/disk/by-id/$LINK_NAME")
    fi
fi

# 3. 그래도 못 찾으면 종료
if [[ -z "$DEV_PATH" ]]; then
    echo "[ERROR] Device with SN=$TARGET_SN not found."
    exit 1
fi

echo "[INFO] Found device: $DEV_PATH"

# 4. nvme#만 추출
DEV_NUM=$(basename "$DEV_PATH" | grep -o 'nvme[0-9]\+')
if [[ -z "$DEV_NUM" ]]; then
    echo "[ERROR] Failed to extract nvme# from $DEV_PATH"
    exit 1
fi

echo "[INFO] Using NVMe device: /dev/$DEV_NUM"

DEVICE="/dev/$DEV_NUM"
NSID=1
INTERVAL=1   # 초 단위 갱신 간격
LOOPS=0      # 0이면 무한 반복, N이면 N번 반복

# LBA 크기(바이트)
KB_SIZE=4096

# Reclaim Unit Nominal Size(바이트 단위) 한 번만 계산 → 블록 단위 환산
RU_NOMINAL_BYTES=$(sudo nvme fdp configs "$DEVICE" -e "$NSID" \
  | awk '/Reclaim Unit Nominal Size/ {print $5}')
RU_NOMINAL_BLOCKS=$(( RU_NOMINAL_BYTES / KB_SIZE ))

# RUAMW 추출 함수 (PID, UID, RUAMW 블록, % of RU in blocks)
function get_rusize_blocks() {
  sudo nvme fdp status "$DEVICE" --namespace-id="$NSID" | \
    awk -v ru_blocks="$RU_NOMINAL_BLOCKS" '
      /Placement Identifier/ { pid=$3; uid=$7 }
      /RUAMW/ {
        pct = ($NF / ru_blocks) * 100
        printf("%s %s %s %.2f\n", pid, uid, $NF, pct)
      }'
}

# 헤더 출력
echo "Monitoring RUAMW every $INTERVAL seconds on $DEVICE (NSID $NSID)"
echo "Reclaim Unit Nominal Size: $RU_NOMINAL_BLOCKS blocks"
echo "Press Ctrl+C to stop"
echo ""

COUNT=0
while [ $LOOPS -eq 0 ] || [ $COUNT -lt $LOOPS ]; do
  NOW=$(date '+%Y-%m-%d %H:%M:%S')
  DATA=$(get_rusize_blocks)

  clear
  echo "Monitoring RUAMW every $INTERVAL seconds on $DEVICE (NSID $NSID)"
  echo "Reclaim Unit Nominal Size: $RU_NOMINAL_BLOCKS blocks"
  echo "Press Ctrl+C to stop"
  echo ""
  echo "$NOW"
  echo "PID UID : RUAMW (available media writes) | Available % of 1 of RU"
  echo "------------------------------------"

  while read -r pid uid ruamw pct; do
    printf "PID %s UID %s : %s KBi | %5.2f%%\n" \
      "$pid" "$uid" "$ruamw" "$pct"
  done <<< "$DATA"

  sleep $INTERVAL
  COUNT=$((COUNT + 1))
done
