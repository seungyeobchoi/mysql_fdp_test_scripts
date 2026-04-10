#!/bin/bash

sudo /mnt/yeob/create_ns_mount_256.sh
sleep 900
sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4.log 2>&1

sleep 10
mv /mnt/yeob/trace_ext4.log /mnt/yeob/tpcc_tools/report_ext4/
mv /mnt/yeob/prepare_ext4.log /mnt/yeob/tpcc_tools/report_ext4/
mv /mnt/yeob/waf_stats_ext4.csv /mnt/yeob/tpcc_tools/report_ext4/
mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report_ext4/
sleep 10


# sudo /mnt/yeob/create_ns_mount_256.sh
# sleep 900
# sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_1.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_1.log 2>&1

# sleep 10
# mv /mnt/yeob/trace_ext4_1.log /mnt/yeob/tpcc_tools/report_ext4_1/
# mv /mnt/yeob/prepare_ext4_1.log /mnt/yeob/tpcc_tools/report_ext4_1/
# mv /mnt/yeob/waf_stats_ext4_1.csv /mnt/yeob/tpcc_tools/report_ext4_1/
# mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report_ext4_1/
# sleep 10

# sudo /mnt/yeob/create_ns_mount_256.sh
# sleep 900
# sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_3.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_3.log 2>&1

# sleep 10
# mv /mnt/yeob/trace_ext4_3.log /mnt/yeob/tpcc_tools/report_ext4_3/
# mv /mnt/yeob/prepare_ext4_3.log /mnt/yeob/tpcc_tools/report_ext4_3/
# mv /mnt/yeob/waf_stats_ext4_3.csv /mnt/yeob/tpcc_tools/report_ext4_3/
# mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report_ext4_3/
# sleep 10

# sudo /mnt/yeob/create_ns_mount_256.sh
# sleep 900
# sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_2.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_2.log 2>&1

# sleep 10
# mv /mnt/yeob/trace_ext4_2.log /mnt/yeob/tpcc_tools/report_ext4_2/
# mv /mnt/yeob/prepare_ext4_2.log /mnt/yeob/tpcc_tools/report_ext4_2/
# mv /mnt/yeob/waf_stats_ext4_2.csv /mnt/yeob/tpcc_tools/report_ext4_2/
# mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report_ext4_2/
# sleep 10

# sudo /mnt/yeob/create_ns_mount_256.sh fdp_off
# sleep 900
# sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log.log 2>&1
 
# sleep 10
# mv /mnt/yeob/trace.log /mnt/yeob/tpcc_tools/report/
# mv /mnt/yeob/prepare.log /mnt/yeob/tpcc_tools/report/
# mv /mnt/yeob/waf_stats.csv /mnt/yeob/tpcc_tools/report/
# mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report/
# sleep 10

# sudo /mnt/yeob/create_ns_mount_256.sh
# sleep 900
# sudo /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_dblwr.sh > /mnt/yeob/tpcc_tools/run_tpcc_with_log_ext4_dblwr.log 2>&1

# sleep 10
# mv /mnt/yeob/trace_ext4_dblwr.log /mnt/yeob/tpcc_tools/report_ext4_dblwr/
# mv /mnt/yeob/prepare_ext4_dblwr.log /mnt/yeob/tpcc_tools/report_ext4_dblwr/
# mv /mnt/yeob/waf_stats_ext4_dblwr.csv /mnt/yeob/tpcc_tools/report_ext4_dblwr/
# mv /mnt/yeob/tpcc_tools/fdp_events.log /mnt/yeob/tpcc_tools/report_ext4_dblwr/
# sleep 10

# sudo /mnt/yeob/create_ns_mount.sh
