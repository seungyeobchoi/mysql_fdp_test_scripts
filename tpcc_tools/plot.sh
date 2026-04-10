#!/bin/bash


python3 plot_waf.py \
  --files ./report_w1000_off/waf_stats.csv ./report_ext4_dblwr/waf_stats_ext4_dblwr.csv ./report_ext4/waf_stats_ext4.csv\
  --mbmw 0 3542286336000 3542286336000\
  --hbmw 0 3486941896704 3486941872128\
  --out waf_comparison.png

python3 plot_waf_ext4.py \
  --files ./report_w1000_off/waf_stats.csv ./report_w1000_on/waf_stats.csv  ./report_ext4_1/waf_stats_ext4_1.csv ./report_ext4_2/waf_stats_ext4_2.csv ./report_ext4_3/waf_stats_ext4_3.csv ./report_ext4_dblwr/waf_stats_ext4_dblwr.csv ./report_ext4/waf_stats_ext4.csv\
  --mbmw 0 0 3542286336000 3542286336000 3542286336000 3542286336000 3542286336000\
  --hbmw 0 0 3486941896704 3486941884416 3486941872128 3486941884416 3486941872128\
  --out waf_comparison_ext4.png

python3 plot_waf_ext4_diff.py \
  --files ./report_w1000_on/waf_stats.csv ./report_ext4/waf_stats_ext4.csv\
  --mbmw 0 1587623755776\
  --hbmw 0 1562821591040\
  --out waf_comparison_ext4_diff.png


python3 plot_tpm.py ./report_w1000_off/trace.log ./report_ext4_dblwr/trace_ext4_dblwr.log ./report_ext4/trace_ext4.log --ma 10

python3 plot_tpm_ext4.py ./report_w1000_off/trace.log ./report_w1000_on/trace.log ./report_ext4_1/trace_ext4_1.log ./report_ext4_2/trace_ext4_2.log ./report_ext4_3/trace_ext4_3.log ./report_ext4_dblwr/trace_ext4_dblwr.log ./report_ext4/trace_ext4.log --ma 3

python3 plot_tpm_ext4_diff.py ./report_w1000_on/trace.log ./report_ext4/trace_ext4.log --ma 3

sudo python3 req_per_sec.py --csv ./trace_out_test_ext4_1/per_file_writes/writes_mnt_fdp_mysql_*.csv --out ./trace_out_test_ext4_1/per_file_writes/req_per_sec.png --ma-window 3
sudo python3 req_per_sec_grid.py --csv ./trace_out_test_ext4_1/per_file_writes/writes_mnt_fdp_mysql_*.csv --out ./trace_out_test_ext4_1/per_file_writes/req_per_sec_pairs.png --ma-window 3




python3 plot_waf_ext4.py \
  --files ./report_w1000_off/waf_stats.csv ./report_w1000_on/waf_stats.csv  ./report_ext4_1/waf_stats_ext4_1.csv ./report_ext4_2/waf_stats_ext4_2.csv ./report_ext4_3/waf_stats_ext4_3.csv ./report_ext4_dblwr/waf_stats_ext4_dblwr.csv ./report_ext4/waf_stats_ext4.csv\
  --mbmw 0 0 3542286336000 3542286336000 3542286336000 3542286336000 3542286475264\
  --hbmw 0 0 3486941896704 3486941884416 3486941872128 3486941872128 3486941868032\
  --out waf_comparison_ext4.png

python3 plot_tpm_ext4.py ./report_w1000_off/trace.log ./report_w1000_on/trace.log ./report_ext4_1/trace_ext4_1.log ./report_ext4_2/trace_ext4_2.log ./report_ext4_3/trace_ext4_3.log ./report_ext4_dblwr/trace_ext4_dblwr.log ./report_ext4/trace_ext4.log --ma 3
