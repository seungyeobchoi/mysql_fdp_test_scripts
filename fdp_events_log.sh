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

EVENT_FILE="fdp_events.log"
TMP_PREV="./fdp_prev_events.json"
TMP_CURR="./fdp_curr_events.json"

rm $TMP_CURR
rm $TMP_PREV

# ---- 로그 파일 중복 방지 ----
if [[ -f "$EVENT_FILE" ]]; then
    TS_NOW=$(date +"%Y%m%d_%H%M%S")
    BACKUP_FILE="${EVENT_FILE%.log}_$TS_NOW.log"
    mv "$EVENT_FILE" "$BACKUP_FILE"
    echo "[INFO] Existing log renamed to $BACKUP_FILE"
fi

# Initialize
echo "[]" > "$TMP_PREV"
touch "$EVENT_FILE"

echo "[INFO] FDP event monitoring started. Logging to: $EVENT_FILE"

# ---- blkparse-style time 변환 (Python 예시 로직 기반) ----
convert_to_blk_time() {
    local ts_float="$1"
    local sec=${ts_float%.*}
    local frac=${ts_float#*.}
    frac="${frac}000000000"
    frac=${frac:0:9}

    local total_ns=$((sec * 1000000000 + 10#${frac}))
    local total_sec=$((total_ns / 1000000000))
    local ns=$((total_ns % 1000000000))
    local days=$((total_sec / 86400))
    local rem=$((total_sec % 86400))
    local hh=$((rem / 3600))
    rem=$((rem % 3600))
    local mm=$((rem / 60))
    local ss=$((rem % 60))
    printf "%03d:%02d:%02d:%02d.%09d\n" "$days" "$hh" "$mm" "$ss" "$ns"
}

while true; do
    # Get current events as JSON
    sudo nvme fdp events "$DEVICE" -e 1 -o json > "$TMP_CURR"
    
    # Extract previous and current timestamps
    PREV_TIMESTAMPS=$(jq '.events[].timestamp' "$TMP_PREV" 2>/dev/null)
    CURR_EVENTS=$(jq -c '.events[]' "$TMP_CURR")

    # Loop through current events
    for evt in $CURR_EVENTS; do
        ts=$(echo "$evt" | jq '.timestamp')
        if ! echo "$PREV_TIMESTAMPS" | grep -q "$ts"; then
            # blk_time 계산
            ts_val=$(echo "$ts" | tr -d '"')
            blk_ts=$(convert_to_blk_time "$ts_val")

            # pid 추출 (없을 경우 null 처리)
            pid=$(echo "$evt" | jq '.pid // null')

            # pid, blk_time만 로그에 저장
            jq -n --argjson pid "$pid" --arg blk_time "$blk_ts" '{pid: $pid, blk_time: $blk_time}' >> "$EVENT_FILE"

            echo "[NEW EVENT] pid=$pid blk_time=$blk_ts"
        fi
    done

    # Update previous event log
    cp "$TMP_CURR" "$TMP_PREV"

    sleep 5
done
