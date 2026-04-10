#!/usr/bin/env bash
# Matrix build for InnoDB + FDP (with/without liburing)
set -euo pipefail

# ===== Config =====
SRC_DIR="${SRC_DIR:-/home/dblab/choi/mysql_fdp_8}"                    # MySQL 소스 루트 (storage/innobase/CMakeLists.txt 있는 루트)
BUILD_ROOT="${BUILD_ROOT:-/home/dblab/mysql_fdp_build}"  # 빌드 산출물 루트
BUILD_TYPE="${BUILD_TYPE:-RelWithDebInfo}"
CPU="${CPU:-$(nproc)}"

# MySQL 최종 바이너리 상대 경로(트리마다 약간 다를 수 있음)
MYSQLED_REL="bin/mysqld"

# ===== Helpers =====
banner(){ echo; echo "==== $* ===="; }

cmake_gen_build () {
  local name="$1"; shift
  local out="$BUILD_ROOT/$name"
  local opts=("$@")

  # banner "Configure: $name"
  # rm -rf "$out"
  # mkdir -p "$out"
  # cd "$out" || exit 1

  # # CMake configure 단계: 실패 시 즉시 중단
  # cmake "$SRC_DIR" \
  #   -DCMAKE_BUILD_TYPE="$BUILD_TYPE" \
  #   -DDOWNLOAD_BOOST=1 \
  #   -DWITH_BOOST="$HOME/boost" \
  #   "${opts[@]}" || {
  #     echo "❌ CMake configure failed for $name"
  #     exit 1
  #   }

  mkdir -p "$out"
  cd "$out" || exit 1
    # 이미 CMake configure가 되어 있다면 건너뜀
  if [[ ! -f "CMakeCache.txt" ]]; then
    banner "Configure: $name"
    cmake "$SRC_DIR" \
      -DCMAKE_BUILD_TYPE="$BUILD_TYPE" \
      -DDOWNLOAD_BOOST=1 \
      -DWITH_BOOST="$HOME/boost" \
      "${opts[@]}" || {
        echo "❌ CMake configure failed for $name"
        exit 1
      }
  fi

  banner "Build: $name"
  cmake --build "$out" -j"$CPU" || {
    echo "❌ Build failed for $name"
    exit 1
  }

  echo "[OK] $name -> $out"
  cd - >/dev/null || true
  sudo setcap cap_sys_admin+ep $out/bin/mysqld
}


check_uring_link () {
  local build_dir="$1"
  local bin="$build_dir/$MYSQLED_REL"
  if [[ -x "$bin" ]]; then
    echo "- ldd check:"
    ( ldd "$bin" | grep -i uring ) || echo "  (no liburing linked)"
  else
    echo "(!) mysqld not found at $bin"
  fi
}

# ===== Case 1: autodetect2 (default) =====
# CMakeLists가 find_path/find_library로 liburing을 찾으면 HAVE_LIBURING=1 정의 + 링크.
cmake_gen_build "fdp-autodetect2"

check_uring_link "$BUILD_ROOT/fdp-autodetect2"

# ===== Case 2: force no-io_uring =====
# LIBURING_* 캐시를 명시적으로 NOTFOUND로 박아 liburing 비활성화 강제.
# cmake_gen_build "fdp-force-noiouring" \
#   -DLIBURING_INCLUDE_DIR=LIBURING_INCLUDE_DIR-NOTFOUND \
#   -DLIBURING_LIBRARY=LIBURING_LIBRARY-NOTFOUND

# check_uring_link "$BUILD_ROOT/fdp-force-noiouring"

echo
echo "=== Build matrix completed ==="
echo "Artifacts:"
echo " - $BUILD_ROOT/fdp-autodetect2"
# echo " - $BUILD_ROOT/fdp-force-noiouring"
echo
echo "Tip) Run ldd check again if path differs:"
echo "    ldd <build_dir>/$MYSQLED_REL | grep -i uring || true"

sudo setcap cap_sys_admin+ep /home/dblab/mysql_fdp_build/fdp-autodetect2/bin/mysqld
getcap /home/dblab/mysql_fdp_build/fdp-autodetect2/bin/mysqld