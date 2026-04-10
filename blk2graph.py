#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sector_timeline_optimized.py
─────────────────────────────────────────────────────────────
대용량 blkparse 파일을 메모리 효율적으로 처리하는 최적화된 스크립트
─────────────────────────────────────────────────────────────
"""
import argparse
from pathlib import Path
import matplotlib.pyplot as plt
import gc  # 가비지 컬렉션용

def process_blkparse_streaming(path: Path, output_path: str = "sector_timeline.png"):
    """스트리밍 방식으로 대용량 blkparse 파일 처리"""
    
    # 데이터 저장용 리스트
    read_times, read_sectors = [], []
    write_times, write_sectors = [], []
    
    processed_lines = 0
    
    print(f"[+] 스트리밍 처리 시작: {path}")
    
    with path.open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
                
            parts = line.split()
            if len(parts) < 8:
                continue
                
            device, cpu, seq, ts, pid, event, rwbs = parts[:7]
            
            # 숫자 변환 검증
            try:
                cpu_int = int(cpu)
                seq_int = int(seq)
                pid_int = int(pid)
                ts_float = float(ts)
            except ValueError:
                continue
                
            # D(Dispatch) 이벤트만 처리
            if event != "D":
                continue
                
            # 섹터 정보 파싱
            sector_field = parts[7]
            if "+" in sector_field:
                try:
                    sector, size = map(int, sector_field.split("+", 1))
                except ValueError:
                    continue
            else:
                try:
                    sector = int(sector_field)
                except ValueError:
                    continue
                    
            # 읽기/쓰기 구분하여 저장
            rw = rwbs[0] if rwbs else "?"
            if rw == "R":
                read_times.append(ts_float)
                read_sectors.append(sector)
            elif rw == "W":
                write_times.append(ts_float)
                write_sectors.append(sector)
                
            processed_lines += 1
            
            # 진행 상황 출력
            if processed_lines % 100000 == 0:
                print(f"[+] 처리된 라인: {processed_lines:,}")
                
                # 메모리 관리 - 주기적으로 가비지 컬렉션 실행
                if processed_lines % 1000000 == 0:
                    gc.collect()
    
    print(f"[+] 총 처리된 라인: {processed_lines:,}")
    print(f"[+] 읽기 이벤트: {len(read_times):,}")
    print(f"[+] 쓰기 이벤트: {len(write_times):,}")
    
    # 그래프 생성
    create_optimized_plot(read_times, read_sectors, write_times, write_sectors, output_path)

def create_optimized_plot(read_times, read_sectors, write_times, write_sectors, output_path):
    """최적화된 그래프 생성"""
    print("[+] 그래프 생성 중...")
    
    plt.figure(figsize=(14, 6))
    
    # 점 크기와 투명도 최적화
    if read_times:
        plt.scatter(read_times, read_sectors, label="Read", 
                   color="steelblue", s=2, alpha=0.3)
    
    if write_times:
        plt.scatter(write_times, write_sectors, label="Write", 
                   color="salmon", s=2, alpha=0.3)
    
    plt.title("Request Sector Address Over Time (Optimized)", fontsize=16, fontweight="bold")
    plt.xlabel("Dispatch Time (seconds)", fontsize=12)
    plt.ylabel("Sector Address", fontsize=12)
    plt.legend(title="Type")
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    
    # 고해상도로 저장
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"[+] 그래프 저장: {output_path}")
    plt.close()  # 메모리 해제

def main():
    parser = argparse.ArgumentParser(
        description="대용량 blkparse 파일 최적화 처리"
    )
    parser.add_argument("--file", default="./blktrace/trace.parsed",
                        help="blkparse 텍스트 파일 경로")
    parser.add_argument("--out", default="sector_timeline_optimized.png",
                        help="저장할 그래프 파일명")
    args = parser.parse_args()

    trace_path = Path(args.file)
    if not trace_path.is_file():
        raise FileNotFoundError(f"{trace_path} not found")

    # 메모리 효율적인 스트리밍 처리
    process_blkparse_streaming(trace_path, args.out)

if __name__ == "__main__":
    main()
