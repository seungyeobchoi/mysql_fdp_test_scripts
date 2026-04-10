#!/bin/bash
# create_ns_dual.sh
# Example: sudo ./create_ns_dual.sh /dev/nvme2 4096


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

DEV="/dev/$DEV_NUM"

echo "[INFO] Getting nvmcap from ${DEV}..."
VAL=$(nvme id-ctrl $DEV | awk '/tnvmcap/ {print $3}')

if [ -z "$VAL" ]; then
    echo "[ERROR] Could not fetch nvmcap"
    exit 1
fi

TOTAL_BLOCKS=$(( VAL / BLK_SIZE ))
HALF_BLOCKS=$(( TOTAL_BLOCKS / 2 ))

echo "[INFO] Total blocks: $TOTAL_BLOCKS"
echo "[INFO] Each namespace: $HALF_BLOCKS blocks"

# Delete existing namespaces
nvme delete-ns $DEV -n 2
nvme delete-ns $DEV -n 1

# Disable FDP
echo "[INFO] Enabling FDP..."
nvme set-feature $DEV -f 0x1D -c 0 -s
nvme get-feature $DEV -f 0x1D -H

# Enable FDP
echo "[INFO] Enabling FDP..."
nvme set-feature $DEV -f 0x1D -c 1 -s
nvme get-feature $DEV -f 0x1D -H

RU_VAL=$(sudo nvme fdp configs $DEV -e 1 | awk '/Nominal Size/ {print $5}')
RUB_VAL=$((RU_VAL / BLK_SIZE))
NSZ=$((HALF_BLOCKS-RUB_VAL))

echo "NSZ: $NSZ"

# Create namespace 1
echo "[INFO] Creating namespace 1..."
nvme create-ns $DEV -b $BLK_SIZE --nsze=$NSZ --ncap=$NSZ -p 0,1,2,3,4,5,6,7 -n 8

# Create namespace 2
echo "[INFO] Creating namespace 2..."
#nvme create-ns $DEV -b $BLK_SIZE --nsze=$NSZ --ncap=$NSZ -p 1,3 -n 2

# Attach both
echo "[INFO] Attaching namespaces..."
nvme attach-ns $DEV --namespace-id=1 --controllers=0x7
nvme attach-ns $DEV --namespace-id=2 --controllers=0x7

sleep 2

nvme dsm /dev/nvme2n2 -n 2 -b $NSZ
nvme dsm /dev/nvme2n1 -n 1 -b $NSZ

echo "[DONE] Two namespaces created and attached."
nvme list

sudo ./set_event.sh -d $DEV -s -n 1
sudo ./set_event.sh -d $DEV -s -n 2

sudo nvme fdp configs $DEV -e 1

sudo nvme fdp stats $DEV -e 1

echo "[INFO] namespace 1 status"
sudo nvme fdp status "${DEV}n1"

echo "[INFO] namespace 2 status"
sudo nvme fdp status "${DEV}n2"