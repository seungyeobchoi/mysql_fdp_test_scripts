#!/bin/bash
DATADIR="${DATADIR:-/mnt/fdp}"
RAWDIR="/mnt/mysql_8/raw"
mountpoint -q /mnt/fdp || { echo "FDP not mounted!"; exit 1; }
/mnt/yeob/tpcc_tools/start_ftrace_ext4_simple.sh --datadir "$DATADIR" -o /mnt/yeob/tpcc_tools/trace_out_test_ext4_0
sleep 5
/mnt/yeob/fdp_merge_test_buffer /mnt/fdp/pw64p_test.bin
sync; 
sleep 2
/mnt/yeob/tpcc_tools/trace_stop_ftrace.sh -o /mnt/yeob/tpcc_tools/trace_out_test_ext4_0

sudo grep fdp_merge_test /mnt/yeob/tpcc_tools/trace_out_test_ext4_0/ftrace.txt > /mnt/yeob/tpcc_tools/trace_out_test_ext4_0/ftrace2.txt

awk '
{
  # cdw10=ARRAY[...] 부분 찾기
  if (match($0, /cdw10=ARRAY\[[^]]*\]/)) {
    # 배열 내용만 뽑기
    start = RSTART + length("cdw10=ARRAY[")
    len   = RLENGTH - length("cdw10=ARRAY[") - 1   # 닫는 ] 제외
    arr   = substr($0, start, len)

    # 쉼표로 split
    n = split(arr, a, ",")

    # 처음 16바이트만 사용 (cdw10~cdw13)
    # 값은 10진수로 들어오므로 그냥 +0 으로 정수 변환
    for (i = 1; i <= 16 && i <= n; i++) {
      gsub(/^[ \t]+|[ \t]+$/, "", a[i])   # 공백 제거
      b[i-1] = a[i] + 0                   # 0~255 바이트 값
    }

    pli = "?"
    if (n >= 16) {
      # 리틀엔디언 dword: cdw13 = bytes[12..15]
      cdw13 = b[12] + 256*b[13] + 65536*b[14] + 16777216*b[15]
      # 상위 16비트가 PLI라고 가정
      pli = int(cdw13 / 65536)
    }

    # 원래 줄에서 cdw10=ARRAY[...] 부분만 pli= 로 치환
    prefix = substr($0, 1, RSTART-1)
    suffix = substr($0, RSTART+RLENGTH)
    print prefix "pli=" pli suffix
  } else {
    # cdw10=ARRAY[...] 없으면 그대로 출력
    print
  }
}
' /mnt/yeob/tpcc_tools/trace_out_test_ext4_0/ftrace2.txt > /mnt/yeob/tpcc_tools/trace_out_test_ext4_0/ftrace3.txt

