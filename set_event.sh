#!/bin/bash
# fdp_toggle_events.sh
# Usage: sudo ./fdp_toggle_events.sh -d /dev/nvme3 -n 1 -s
# Description: Disable FDP events (0x00, 0x02, 0x80, 0x81) and then enable them again

DEV="/dev/nvme3"
NSID="1"
while getopts "s:d:n" opt; do
    case $opt in
        s)
            SKIP_DISABLE=true
            ;;
        d)
            DEV=$OPTARG
            ;;
        n)
            NSID=$OPTARG
            ;;
        ?)
            echo "Usage: $0 [-s] [-d device] [-n nsid]" >&2
            echo "  -s: skip disable phase" >&2
            echo "  -d: target fdp device" >&2
            echo "  -n: target namespace identifier" >&2
            exit 1
            ;;
    esac
done

echo "[INFO] Using device: $DEV, namespace: $NSID"
echo "[INFO] Skip disable: $SKIP_DISABLE"

EVENTS=("0x00" "0x02" "0x80" "0x81")

if ! $SKIP_DISABLE; then
    echo "[INFO] Disabling FDP events on $DEV (NSID=$NSID, Placements=0,1,2,3)"
    for ev in "${EVENTS[@]}"; do
        echo "  -> Disabling event $ev"
        nvme fdp set-events $DEV -n $NSID -p 0 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 1 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 2 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 3 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 4 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 5 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 6 -e -t $ev
        nvme fdp set-events $DEV -n $NSID -p 7 -e -t $ev
    done
else
    echo "[INFO] Skipping disable phase"
fi


echo "[INFO] Re-enabling FDP events"
for ev in "${EVENTS[@]}"; do
    echo "  -> Enabling event $ev"
    nvme fdp set-events $DEV -n $NSID -p 0 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 1 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 2 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 3 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 4 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 5 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 6 -e -t $ev
    nvme fdp set-events $DEV -n $NSID -p 7 -e -t $ev
done

echo "[DONE] FDP events toggled successfully."

#sudo nvme get-feature $DEV --namespace-id=1 --feature-id=0x1E --cdw11=0xFF0000 --data-len=512 --human-readable

for ph in $(seq 0 7); do          # 0~3번 핸들러
    nfdpe=0xff                    # 최대 256개 디스크립터 요청
    cdw11=$(( (nfdpe<<16) | ph ))
    printf "\n=== Placement Handle ID %d ===\n" $ph
    sudo nvme get-feature $DEV -n $NSID -f 0x1E \
         --cdw11=$(printf '0x%x' $cdw11) -l 512 -H
done
