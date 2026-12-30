# PostgreSQL memory sampling

On a 1 TiB Azure E128s_v6, reading `Pss_Anon` from `smaps_rollup` cost about **7.5 ms per GiB** of shared buffers touched. In this stress test, it overtook the suppressed memory dump between 16 and 32 GiB.

![Median CPU per sample. At 512 GiB, smaps_rollup took 3,836 ms and the suppressed dump took 130 ms.](results/azure.svg)

A second backend reads the target’s rollup. The target signals itself to dump memory contexts, samples `MemoryContextMemAllocated()` and discards output in `emit_log_hook`.

**The 130 ms dump is a deliberately pathological case.** The target frees one million 64-byte chunks in random order in a single 72 MiB `AllocSet`. Each dump makes `AllocSetStats()` walk that same free list, even as the target touches more shared buffers. That fixed workload explains the nearly flat line.

Resetting the whole context would clear the free list. An earlier local test without synthetic fragmentation measured **24 µs per suppressed dump** (128 messages). That figure came from different hardware and is included only for context.

## Reproduce

Use a disposable Linux host with PostgreSQL 18 server and headers, GCC, Python 3 and sufficient free RAM. Run as a non-root user.

```sh
POOL_GIB=8 ROUNDS=3 bash run.sh
python3 summarize.py results/azure-e128s-v6.csv
```

Both [Azure runs](results/) used [the same code](https://github.com/ardentperf-labs/pg-memory-sampling/tree/f4bc5d4fd20da2ef2302ea810c4ac56a940393e4), PostgreSQL 18.7, Linux 7.0.0-1024-azure and 4 KiB pages. Set `POOL_GIB=512` for the charted run. Medians exclude one warmup. Only the local pilot reused physical pages above 4 GiB.
