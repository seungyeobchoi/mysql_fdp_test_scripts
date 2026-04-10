#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/syscall.h>
#include <errno.h>
#include <string.h>
#include <stdlib.h>
#include <inttypes.h>
#include <libaio.h>

#ifndef __NR_pwrite64_p
#define __NR_pwrite64_p 462   // 네 커널 syscall_64.tbl 기준
#endif

#ifndef IOCB_CMD_PWRITE_P
#define IOCB_CMD_PWRITE_P 9  // UAPI에서 네가 잡은 값과 동일해야 함
#endif
#define ONE_GIB (1024ULL * 1024 * 1024)
#define ROUNDS_FOR(bytes) (ONE_GIB / ((bytes) * 8))
#define ROUNDS_FOR_MIX(bytes) (4 * ONE_GIB / ((bytes) * 8))  // 4GiB 목표

/* 커널 쪽 SYSCALL 정의와 맞춰둔 래퍼 */
static ssize_t pwrite64_p(int fd, const void *buf, size_t count,
                          off_t offset, unsigned int pli)
{
    return syscall(__NR_pwrite64_p, fd, buf, count, offset, pli);
}

/* 네 스타일에 맞춘 libaio 버전 + PLI 추가 */
static inline void io_prep_pwrite_p(struct iocb *iocb, int fd, void *buf,
                                    size_t count, long long offset,
                                    unsigned int pli)
{
    io_prep_pwrite(iocb, fd, buf, count, offset);

    /* 2. opcode만 PWRITE_P(=9)로 교체 */
    iocb->aio_lio_opcode = IOCB_CMD_PWRITE_P;

    /* 3. PLI를 reserved 위치에 실어 보내기 (기존대로) */
    iocb->u.c.__pad3 = pli;
}

static int do_sync_phase_same_pli(int fd, void *buf, size_t bytes,
                                  off_t base_off, unsigned int pli)
{
    const size_t per_round = bytes * 8;      // run 한 번당 전체 쓰기량
    const unsigned int rounds = ONE_GIB / per_round;  // 1GiB 맞추기

    printf("[SYNC-SAME] pli=%u, base_off=%jd, bytes=%zu, rounds=%u (~1GiB)\n",
           pli, (intmax_t)base_off, bytes, rounds);

    for (unsigned int r = 0; r < rounds; r++) {
        for (int i = 0; i < 8; i++) {
            off_t off = base_off + (off_t)i * (off_t)bytes;
            ssize_t ret = pwrite64_p(fd, buf, bytes, off, pli);
            if (ret < 0) {
                fprintf(stderr,
                        "[SYNC-SAME] r=%u pwrite64_p(off=%jd, pli=%u, bytes=%zu) 실패: %s\n",
                        r, (intmax_t)off, pli, bytes, strerror(errno));
                return -1;
            }

            /* 너무 로그 많으면 부담되니까, 처음 몇 바퀴만 찍기 */
            if (r < 2 && i < 2) {
                printf("[SYNC-SAME] r=%u off=%jd pli=%u -> %zd bytes\n",
                       r, (intmax_t)off, pli, ret);
            }
        }
    }
    return 0;
}

static int do_sync_phase_mixed_pli(int fd, void *buf, size_t bytes,
                                   off_t base_off,
                                   const unsigned int *plis, int num_plis)
{
    const size_t per_round = bytes * 8;               // 한 라운드당 총 쓰기량
    const unsigned int rounds = 4 * ONE_GIB / per_round; // 4GiB 목표

    printf("[SYNC-MIX] base_off=%jd, bytes=%zu, rounds=%u, pli 집합={",
           (intmax_t)base_off, bytes, rounds);
    for (int i = 0; i < num_plis; i++)
        printf("%u%s", plis[i], (i + 1 < num_plis) ? "," : "");
    printf("}\n");

    for (unsigned int r = 0; r < rounds; r++) {
        for (int i = 0; i < 8; i++) {
            unsigned int pli = plis[i % num_plis];
            off_t off = base_off + (off_t)i * (off_t)bytes;
            ssize_t ret = pwrite64_p(fd, buf, bytes, off, pli);
            if (ret < 0) {
                fprintf(stderr,
                        "[SYNC-MIX] r=%u pwrite64_p(off=%jd, pli=%u, bytes=%zu) 실패: %s\n",
                        r, (intmax_t)off, pli, bytes, strerror(errno));
                return -1;
            }
            if (r < 1 && i < 2) {
                printf("[SYNC-MIX] r=%u off=%jd pli=%u -> %zd bytes\n",
                       r, (intmax_t)off, pli, ret);
            }
        }
    }
    return 0;
}

static int do_aio_phase_same_pli(int fd, void *buf, size_t bytes,
                                 off_t base_off, unsigned int pli)
{
    const size_t per_round = bytes * 8;
    const unsigned int rounds = ONE_GIB / per_round;

    printf("[AIO-SAME] pli=%u, base_off=%jd, bytes=%zu, rounds=%u (~1GiB)\n",
           pli, (intmax_t)base_off, bytes, rounds);

    io_context_t ctx = 0;
    int ret = io_setup(128, &ctx);   // 동시 outstanding 많이 쓰려면 depth도 키워도 됨
    if (ret < 0) {
        fprintf(stderr, "[AIO-SAME] io_setup 실패: %s\n", strerror(-ret));
        return -1;
    }

    struct iocb cbs_arr[8];
    struct iocb *cbs[8];

    for (unsigned int r = 0; r < rounds; r++) {
        for (int i = 0; i < 8; i++) {
            off_t off = base_off + (off_t)i * (off_t)bytes;
            io_prep_pwrite_p(&cbs_arr[i], fd, buf, bytes, off, pli);
            cbs[i] = &cbs_arr[i];

            if (r < 2 && i < 2) {
                printf("[AIO-SAME] prep r=%u off=%jd pli=%u bytes=%zu\n",
                       r, (intmax_t)off, pli, bytes);
            }
        }

        ret = io_submit(ctx, 8, cbs);
        if (ret < 0) {
            fprintf(stderr, "[AIO-SAME] io_submit 실패: %s\n", strerror(-ret));
            io_destroy(ctx);
            return -1;
        }

        struct io_event events[8];
        int done = 0;
        while (done < 8) {
            int nr = io_getevents(ctx, 1, 8, events, NULL);
            if (nr < 0) {
                fprintf(stderr, "[AIO-SAME] io_getevents 실패: %s\n",
                        strerror(-nr));
                io_destroy(ctx);
                return -1;
            }
            for (int i = 0; i < nr; i++) {
                if (r < 2 && done < 4) {
                    printf("[AIO-SAME] r=%u complete: res=%lld\n",
                           r, (long long)events[i].res);
                }
                done++;
            }
        }
    }

    io_destroy(ctx);
    return 0;
}

static int do_aio_phase_mixed_pli(int fd, void *buf, size_t bytes,
                                  off_t base_off,
                                  const unsigned int *plis, int num_plis)
{
    const size_t per_round = bytes * 8;
    const unsigned int rounds = 4 * ONE_GIB / per_round; // 4GiB 목표

    printf("[AIO-MIX] base_off=%jd, bytes=%zu, rounds=%u, pli 집합={",
           (intmax_t)base_off, bytes, rounds);
    for (int i = 0; i < num_plis; i++)
        printf("%u%s", plis[i], (i + 1 < num_plis) ? "," : "");
    printf("}\n");

    io_context_t ctx = 0;
    int ret = io_setup(128, &ctx); // 깊이 조금 여유 있게
    if (ret < 0) {
        fprintf(stderr, "[AIO-MIX] io_setup 실패: %s\n", strerror(-ret));
        return -1;
    }

    struct iocb cbs_arr[8];
    struct iocb *cbs[8];
    struct io_event events[8];

    for (unsigned int r = 0; r < rounds; r++) {
        for (int i = 0; i < 8; i++) {
            unsigned int pli = plis[i % num_plis];   // 4,5,6 순환
            off_t off = base_off + (off_t)i * (off_t)bytes;
            io_prep_pwrite_p(&cbs_arr[i], fd, buf, bytes, off, pli);
            cbs[i] = &cbs_arr[i];

            if (r < 1 && i < 2) {
                printf("[AIO-MIX] prep r=%u off=%jd pli=%u bytes=%zu\n",
                       r, (intmax_t)off, pli, bytes);
            }
        }

        ret = io_submit(ctx, 8, cbs);
        if (ret < 0) {
            fprintf(stderr, "[AIO-MIX] io_submit 실패: %s\n", strerror(-ret));
            io_destroy(ctx);
            return -1;
        }

        int done = 0;
        while (done < 8) {
            int nr = io_getevents(ctx, 1, 8, events, NULL);
            if (nr < 0) {
                fprintf(stderr, "[AIO-MIX] io_getevents 실패: %s\n",
                        strerror(-nr));
                io_destroy(ctx);
                return -1;
            }
            done += nr;
        }
    }

    io_destroy(ctx);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "사용법: %s <path>\n", argv[0]);
        return 1;
    }

    const char *path = argv[1];
    printf("[fdp_merge_test] path=%s\n", path);

    /* ext4 + O_DIRECT */
    int fd = open(path, O_CREAT | O_RDWR | O_DIRECT, 0644);
    if (fd < 0) {
        perror("open");
        return 1;
    }

    const size_t BS  = 4096;        // 최소 블록 단위
    const size_t SZ1 = BS;          // 4K
    const size_t SZ2 = BS * 2;      // 8K
    const size_t SZ3 = BS * 4;      // 16K
    const size_t SZ4 = BS * 8;      // 32K
    const size_t MAX_BYTES = SZ4;   // 가장 큰 쓰기 크기

    void *buf;
    if (posix_memalign(&buf, 4096, MAX_BYTES) != 0) {
        fprintf(stderr, "posix_memalign 실패\n");
        close(fd);
        return 1;
    }

    /* 패턴만 구분용으로 살짝 다르게 */
    memset(buf, 0xAA, MAX_BYTES);

    /*
     * 오프셋 구간 (블록 기준):
     *
     *  0   ~   8*1-1  (0~7)     : SYNC-SAME   (pli=0, 4K)
     * 16   ~  16+8*2-1(16~31)   : SYNC-MIX    (pli=1/2, 8K)
     * 48   ~  48+8*4-1(48~79)   : AIO-SAME    (pli=3, 16K)
     * 96   ~  96+8*8-1(96~159)  : AIO-MIX     (pli=4/5/6, 32K)
     *
     * 모두 4K 배수이며, 각 phase가 서로 다른 LBA 범위를 사용.
     */

    off_t base_sync_same  = 0  * (off_t)BS;   // blocks [0..7]
    off_t base_sync_mix   = 16 * (off_t)BS;   // blocks [16..31]
    off_t base_aio_same   = 48 * (off_t)BS;   // blocks [48..79]
    off_t base_aio_mix    = 96 * (off_t)BS;   // blocks [96..159]

    const unsigned int sync_mix_plis[] = {1u, 2u};
    const unsigned int aio_mix_plis[]  = {4u, 5u, 6u};

    int err = 0;

    /* 1) sync + same pli (pli=0, bytes=4K) */
    if (do_sync_phase_same_pli(fd, buf, SZ1, base_sync_same, 0u))
        err = 1;

    if (!err && fsync(fd) < 0)
        perror("fsync after SYNC-SAME");

    /* 2) sync + mixed pli (pli=1,2, bytes=8K) */
    if (!err &&
        do_sync_phase_mixed_pli(fd, buf, SZ2, base_sync_mix,
                                sync_mix_plis,
                                (int)(sizeof(sync_mix_plis) /
                                      sizeof(sync_mix_plis[0]))))
        err = 1;

    if (!err && fsync(fd) < 0)
        perror("fsync after SYNC-MIX");

    /* 3) aio + same pli (pli=3, bytes=16K) */
    if (!err &&
        do_aio_phase_same_pli(fd, buf, SZ3, base_aio_same, 3u))
        err = 1;

    if (!err && fsync(fd) < 0)
        perror("fsync after AIO-SAME");

    /* 4) aio + mixed pli (pli=4/5/6 순환, bytes=32K) */
    if (!err &&
        do_aio_phase_mixed_pli(fd, buf, SZ4, base_aio_mix,
                               aio_mix_plis,
                               (int)(sizeof(aio_mix_plis) /
                                     sizeof(aio_mix_plis[0]))))
        err = 1;

    if (!err && fsync(fd) < 0)
        perror("fsync after AIO-MIX");

    free(buf);
    close(fd);

    printf("[fdp_merge_test] done (err=%d)\n", err);
    return err ? 1 : 0;
}
