#!/bin/bash
# - NVMe 장치 SN으로 대상 컨트롤러 찾고
# - FDP enable + namespace(4K LBA) 생성/attach (ns1=160GiB, ns2=잔여; ns2 부족 시 1GiB씩 축소 재시도)
# - 파티션 생성 → 파일시스템 생성 → 마운트까지 처리 (ns1만 대상)

# ====== 사용자 설정 ======
TARGET_SN="S77UNG0TB00662"     # 대상 NVMe Serial Number
BLK_SIZE=4096                  # 네임스페이스 LBA 크기
MNT_POINT="/mnt/fdp"           # 마운트 지점
FS_TYPE="ext4"                 # 파일시스템: xfs 또는 ext4
FS_LABEL="FDP"                 # 파일시스템 라벨
BUILD_DIR="${BUILD_DIR:-/home/dblab/mysql_fdp_build/fdp-autodetect}"
MYSQLADMIN_BIN="${MYSQLADMIN_BIN:-$BUILD_DIR/bin/mysqladmin}"
SOCKET="/tmp/mysql_fdp.sock"
PIDFILE="${PIDFILE:-/tmp/mysqld.pid}"

# =========================

# 1) mysqld 정리 종료
if [[ -S "$SOCKET" ]]; then
  echo "== Stopping mysqld via mysqladmin …"
  set +e
  "$MYSQLADMIN_BIN" -S "$SOCKET" -uroot shutdown
  rc=$?
  set -e
  if [[ $rc -ne 0 ]]; then
    echo "WARN: mysqladmin shutdown 실패 → 강제 종료 시도"
    pkill -9 mysqld || true
    rm -f "$PIDFILE" || true
  fi
else
  echo "INFO: 소켓 없음 → 강제 종료만 시도"
  pkill -9 mysqld || true
  rm -f "$PIDFILE" || true
fi

if mountpoint -q "$MNT_POINT"; then
  echo "[INFO] Unmounting existing $MNT_POINT ..."
  echo "[CHECK] Checking if $MNT_POINT is busy..."
  if lsof +D "$MNT_POINT" >/dev/null 2>&1; then
    echo "[ERROR] Mount point $MNT_POINT is busy. Please close all files and try again."
    exit 1
  fi
  if ! umount "$MNT_POINT"; then
    echo "[ERROR] Failed to unmount $MNT_POINT (maybe busy). Aborting to prevent data loss."
    exit 1
  fi
  sleep 2
fi

echo "[INFO] Searching NVMe controller with SN=$TARGET_SN..."
DEV_PATH=$(nvme list 2>/dev/null | awk -v sn="$TARGET_SN" 'NR>2 && $0 ~ sn {print $1; exit}')

# /dev/disk/by-id fallback
if [[ -z "${DEV_PATH:-}" ]]; then
  echo "[WARN] Not in 'nvme list'. Trying /dev/disk/by-id..."
  byid=$(ls -l /dev/disk/by-id/ 2>/dev/null | grep "$TARGET_SN" | grep nvme | awk '{print $9}' | head -n1)
  if [[ -n "${byid:-}" ]]; then
    DEV_PATH=$(readlink -f "/dev/disk/by-id/$byid")
  fi
fi

for nvme_dev in /dev/nvme*; do
    [[ -c "$nvme_dev" ]] || continue
    echo $nvme_dev
    sn=$(nvme id-ctrl "$nvme_dev" | awk '/sn/ {print $3}')
    if [[ "$sn" == "$TARGET_SN" ]]; then
        DEV_PATH=$nvme_dev
        break
    fi
done

if [[ -z "${DEV_PATH:-}" ]]; then
  echo "[ERROR] Device with SN=$TARGET_SN not found."
  exit 1
fi

DEV_NUM=$(basename "$DEV_PATH" | grep -o 'nvme[0-9]\+')
if [[ -z "${DEV_NUM:-}" ]]; then
  echo "[ERROR] Failed to extract nvme# from $DEV_PATH"
  exit 1
fi

DEV="/dev/$DEV_NUM"
echo "[INFO] Controller: $DEV (from $DEV_PATH)"

echo "[INFO] Getting tnvmcap..."
VAL=$(nvme id-ctrl "$DEV" | awk '/tnvmcap/ {print $3}')
if [[ -z "${VAL:-}" || ! "$VAL" =~ ^[0-9]+$ ]]; then
  echo "[ERROR] Invalid tnvmcap: ${VAL:-<empty>}"
  exit 1
fi

TOTAL_BLOCKS=$(( VAL / BLK_SIZE ))
echo "[INFO] Total blocks (by BLK_SIZE=$BLK_SIZE): $TOTAL_BLOCKS"

# === 원하는 NS 용량 계산 (ns1=160GiB, ns2=잔여) ===
GIB=1073741824
STEP_BLOCKS=$(( 10 * GIB / BLK_SIZE ))   # 1GiB당 블록 수
NS1_GIB=160
NS1_BYTES=$(( NS1_GIB * GIB ))
NS1_BLOCKS=$(( NS1_BYTES / BLK_SIZE ))
if (( NS1_BLOCKS <= 0 || NS1_BLOCKS >= TOTAL_BLOCKS )); then
  echo "[ERROR] Invalid NS1 size ($NS1_GIB GiB) for this device."
  exit 1
fi
NS2_BLOCKS=$(( TOTAL_BLOCKS - NS1_BLOCKS ))
echo "[INFO] NS1 blocks: $NS1_BLOCKS  (~${NS1_GIB}GiB)"
echo "[INFO] NS2 blocks (initial): $NS2_BLOCKS  (~remaining)"

# 기존 네임스페이스 중 NSID=1만 삭제
echo "[INFO] Deleting existing namespace 1 (if exists)..."
NS_EXIST=$(nvme list-ns "$DEV" | grep -E -o '0x1(\s|$)' | sed 's/^0x//')

if [[ -n "$NS_EXIST" ]]; then
  echo "  - delete-ns 1"
  nvme delete-ns "$DEV" -n 1
else
  echo "  - namespace 1 not found, skipping."
fi

# FDP 비활성 → 활성 (확실히 토글)
echo "[INFO] Disabling FDP (if enabled)..."
nvme set-feature "$DEV" -f 0x1D -c 0 -s
nvme get-feature "$DEV" -f 0x1D -H

echo "[INFO] Enabling FDP..."
nvme set-feature "$DEV" -f 0x1D -c 1 -s
nvme get-feature "$DEV" -f 0x1D -H

# 네임스페이스 생성 (ns1=160GiB)
echo "[INFO] Creating namespace1 (4K LBA, 160GiB)..."
nvme create-ns "$DEV" -b "$BLK_SIZE" --nsze="$NS1_BLOCKS" --ncap="$NS1_BLOCKS" -p 0,1,2,3,4,5,6 -n 7

echo "[INFO] Attaching namespaces to controller 0x7 ..."
nvme attach-ns "$DEV" --namespace-id=1 --controllers=0x7

sleep 3

NS_DEV1="/dev/${DEV_NUM}n1"
NS_DEV2="/dev/${DEV_NUM}n2"
if [[ ! -b "$NS_DEV1" ]]; then
  echo "[ERROR] Namespace1 block device not found: $NS_DEV1"
  nvme list
  exit 1
fi
if [[ ! -b "$NS_DEV2" ]]; then
  echo "[ERROR] Namespace2 block device not found: $NS_DEV2"
  nvme list
  exit 1
fi
echo "[INFO] Namespace1 device: $NS_DEV1"
echo "[INFO] Namespace2 device: $NS_DEV2 (no FS/mount per request)"

# 전체 DSM(TRIM) - ns1만 수행 (기존 동작 유지)
echo "[INFO] DSM(TRIM) namespace1..."
nvme dsm "$NS_DEV1" -b "$NS1_BLOCKS"

# 파일시스템 생성 - ns1만
echo "[INFO] Making filesystem ($FS_TYPE) on ns1 ..."
case "$FS_TYPE" in
  xfs)
    mkfs.xfs -f -s size=4096 -L "$FS_LABEL" "$NS_DEV1"
    ;;
  ext4)
    mkfs.ext4 -F -b 4096 -L "$FS_LABEL" "$NS_DEV1"
    ;;
  *)
    echo "[ERROR] Unknown FS_TYPE: $FS_TYPE (use xfs or ext4)"
    exit 1
    ;;
esac

# 마운트 - ns1만
echo "[INFO] Mounting $NS_DEV1 to $MNT_POINT ..."
mkdir -p "$MNT_POINT"
mount -o noatime,nodiratime,nodelalloc,data=ordered "$NS_DEV1" "$MNT_POINT"
echo "[OK] Mounted: $NS_DEV1 -> $MNT_POINT"
lsblk -f | grep -E "$(basename "$NS_DEV1")"

# FDP 정보 출력 (ns1 기준)
echo "[INFO] FDP configs/stats/status"
nvme fdp configs "$DEV" -e 1
nvme fdp stats   "$DEV" -e 1
nvme fdp status  "$NS_DEV1"   || nvme fdp status "$DEV" -n 1

echo "[DONE] Namespace1 ready and mounted at $MNT_POINT; Namespace2 created & attached (no FS/mount)"

# (기존 라인 유지)
chgrp disk /dev/nvme3
chgrp disk /dev/nvme3n1
chgrp disk /dev/ng3n1
sudo chmod 660 /dev/ng3n1
sudo chmod 660 /dev/nvme3
