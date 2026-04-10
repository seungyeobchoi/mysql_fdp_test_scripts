#!/bin/bash
# create_ns_single.sh
# Usage: sudo ./create_ns_single.sh

#for research
#TARGET_SN="S77UNG0TB00662"

#for student
TARGET_SN="S77UNG0TB00665"

BLK_SIZE=4096

echo "[INFO] Searching NVMe device with SN=$TARGET_SN..."
DEV_PATH=$(nvme list | awk -v sn="$TARGET_SN" 'NR>2 && $0 ~ sn {print $1; exit}')

# 2. nvme list에서 못 찾으면 /dev/disk/by-id에서 검색
if [[ -z "$DEV_PATH" ]]; then
    echo "[WARN] Device not found in nvme list. Trying /dev/disk/by-id..."
    DEV_PATH=$(ls -l /dev/disk/by-id/ | grep "$TARGET_SN" | grep nvme | awk '{print $9}' | head -n 1)
    if [[ -n "$DEV_PATH" ]]; then
        DEV_PATH=$(readlink -f "/dev/disk/by-id/$DEV_PATH")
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

echo "[INFO] Getting tnvmcap from ${DEV}..."
VAL=$(nvme id-ctrl $DEV | awk '/tnvmcap/ {print $3}')

if [[ -z "$VAL" ]]; then
    echo "[ERROR] Could not fetch tnvmcap"
    exit 1
fi

if ! [[ "$VAL" =~ ^[0-9]+$ ]]; then
    echo "[ERROR] Invalid tnvmcap value: $VAL"
    exit 1
fi

TOTAL_BLOCKS=$(( VAL / BLK_SIZE ))
echo "[INFO] Total blocks: $TOTAL_BLOCKS"

# Delete existing namespaces
echo "[INFO] Deleting existing namespaces..."
for ns in $(nvme list-ns "$DEV" | grep -o '0x[0-9a-fA-F]\+' | sed 's/^0x//'); do
    nvme delete-ns $DEV -n $ns
done

# Disable FDP
echo "[INFO] Enabling FDP..."
nvme set-feature $DEV -f 0x1D -c 0 -s
nvme get-feature $DEV -f 0x1D -H

# Enable FDP
echo "[INFO] Enabling FDP..."
nvme set-feature $DEV -f 0x1D -c 1 -s
nvme get-feature $DEV -f 0x1D -H

# Create namespace
echo "[INFO] Creating namespace..."
nvme create-ns $DEV -b $BLK_SIZE --nsze=$TOTAL_BLOCKS --ncap=$TOTAL_BLOCKS -p 0,1,2,3 -n 4

# Attach namespace

echo "[INFO] Attaching namespace $NSID..."
nvme attach-ns $DEV --namespace-id=1 --controllers=0x7

nvme dsm $DEV -n 1 -b $TOTAL_BLOCKS

echo "[DONE] Single namespace created and attached."
nvme list

sudo ./set_event.sh -s -d $DEV -n 1

sudo nvme fdp configs $DEV -e 1

sudo nvme fdp stats $DEV -e 1

sudo nvme fdp status $DEV -n 1
