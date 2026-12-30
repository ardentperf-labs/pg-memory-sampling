/* PostgreSQL 18. Only load in a disposable benchmark cluster. */
#include "postgres.h"
#include "fmgr.h"
#include "miscadmin.h"
#include "storage/bufmgr.h"
#include "storage/fd.h"
#include "storage/procsignal.h"
#include "utils/builtins.h"
#include "utils/memutils.h"
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

PG_MODULE_MAGIC;

static volatile Size sample;
static int headers, totals, messages;
static emit_log_hook_type previous;

static uint64
ns(clockid_t clock)
{
    struct timespec t;
    if (clock_gettime(clock, &t))
        elog(ERROR, "clock_gettime: %m");
    return (uint64) t.tv_sec * 1000000000 + t.tv_nsec;
}

static void
filter(ErrorData *e)
{
    if (previous)
        previous(e);
    if (e->elevel != LOG_SERVER_ONLY || !e->filename || !strstr(e->filename, "mcxt.c"))
        return;
    if (e->message_id && strcmp(e->message_id, "logging memory contexts of PID %d") == 0)
    {
        sample = MemoryContextMemAllocated(TopMemoryContext, true);
        headers++;
    }
    if (e->message_id && strncmp(e->message_id, "Grand total:", 12) == 0)
        totals++;
    messages++;
    e->output_to_server = false;
}

/* Retain a randomly ordered free list in one long-lived AllocSet. */
PG_FUNCTION_INFO_V1(fragment);
Datum
fragment(PG_FUNCTION_ARGS)
{
    const int n = 1000000;
    uint32 seed = 713373;
    void **ptr = palloc(n * sizeof(void *));
    MemoryContext c = AllocSetContextCreate(TopMemoryContext, "stress", ALLOCSET_DEFAULT_SIZES);

    for (int i = 0; i < n; i++)
        ptr[i] = MemoryContextAllocZero(c, 64);
    for (int i = n - 1; i > 0; i--)
    {
        seed = 1664525U * seed + 1013904223U;
        int j = ((uint64) seed * (i + 1)) >> 32;
        void *p = ptr[i];
        ptr[i] = ptr[j];
        ptr[j] = p;
    }
    for (int i = 0; i < n; i++)
        pfree(ptr[i]);
    pfree(ptr);
    PG_RETURN_INT64(MemoryContextMemAllocated(c, true));
}

PG_FUNCTION_INFO_V1(dump_sample);
Datum
dump_sample(PG_FUNCTION_ARGS)
{
    uint64 started, elapsed;
    headers = totals = messages = 0;
    previous = emit_log_hook;
    emit_log_hook = filter;
    PG_TRY();
    {
        started = ns(CLOCK_PROCESS_CPUTIME_ID);
        if (SendProcSignal(MyProcPid, PROCSIG_LOG_MEMORY_CONTEXT, MyProcNumber))
            elog(ERROR, "signal failed");
        CHECK_FOR_INTERRUPTS();
        elapsed = ns(CLOCK_PROCESS_CPUTIME_ID) - started;
    }
    PG_FINALLY();
    {
        emit_log_hook = previous;
    }
    PG_END_TRY();
    if (headers != 1 || totals != 1 || !sample)
        elog(ERROR, "expected exactly one complete dump");
    PG_RETURN_TEXT_P(cstring_to_text(psprintf(UINT64_FORMAT ",%d", elapsed, messages)));
}

/* Read one byte per base page. Only the optional alias test uses mremap. */
PG_FUNCTION_INFO_V1(touch_pool);
Datum
touch_pool(PG_FUNCTION_ARGS)
{
    static int copies = 1;
    Size unit = (Size) 1 << 30;
    Size bytes = (Size) NBuffers * BLCKSZ;
    Size goal = unit * PG_GETARG_INT32(0);
    volatile unsigned char *base = (unsigned char *) BufferBlocks;
    unsigned char checksum = 0;

    if (sysconf(_SC_PAGESIZE) != 4096 || (uintptr_t) base % 4096 || bytes % unit)
        elog(ERROR, "unexpected alignment or pool size");
    for (Size i = 0; i < Min(bytes, goal); i += 4096)
        checksum += base[i];
    while (copies * bytes < goal)
    {
        void *p = mremap((void *) base, 0, bytes, MREMAP_MAYMOVE);
        if (p == MAP_FAILED)
            elog(ERROR, "cannot duplicate mapping: %m");
        ++copies;
        for (Size i = 0; i < bytes; i += 4096)
            checksum += ((volatile unsigned char *) p)[i];
    }
    PG_RETURN_INT32(checksum);
}

PG_FUNCTION_INFO_V1(read_rollup);
Datum
read_rollup(PG_FUNCTION_ARGS)
{
    char path[64], line[256];
    int64 kb = -1;
    uint64 cpu = ns(CLOCK_PROCESS_CPUTIME_ID);
    uint64 wall = ns(CLOCK_MONOTONIC);
    snprintf(path, sizeof(path), "/proc/%d/smaps_rollup", PG_GETARG_INT32(0));
    FILE *f = AllocateFile(path, "r");
    if (!f)
        elog(ERROR, "cannot open rollup: %m");
    while (fgets(line, sizeof(line), f))
        if (sscanf(line, "Pss_Anon: " INT64_FORMAT, &kb) == 1)
            break;
    FreeFile(f);
    wall = ns(CLOCK_MONOTONIC) - wall;
    cpu = ns(CLOCK_PROCESS_CPUTIME_ID) - cpu;
    if (kb < 0)
        elog(ERROR, "Pss_Anon unavailable");
    PG_RETURN_TEXT_P(cstring_to_text(psprintf(INT64_FORMAT "," UINT64_FORMAT "," UINT64_FORMAT,
                                              kb, cpu, wall)));
}
