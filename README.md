# PostgreSQL memory sampling

On a 1 TiB Azure E128s_v6, reading `Pss_Anon` from `smaps_rollup` cost about **7.5 ms per GiB** of shared buffers touched. In this stress test, it overtook the suppressed memory dump between 16 and 32 GiB.

![Median CPU time per sample on an Intel Xeon Platinum 8573C VM with 128 vCPUs and 1 TiB RAM. At 512 GiB, smaps_rollup took 3,836 ms and the suppressed dump took 130 ms.](results/azure-e128s-v6.svg)

## What makes each case pathological?

Both tests sample the same backend. We increased the number of populated page-table entries while keeping the allocator’s free list fixed.

**Linux page-table walk.** Even when a reader only wants `Pss_Anon`, Linux walks the target’s shared mappings to compute `smaps_rollup`. We disabled huge pages and read one byte from every 4 KiB page in progressively larger slices of `shared_buffers`. At 512 GiB that populated 134 million page entries. The [Azure run](results/azure-e128s-v6.csv) recorded over 1 GiB of page tables alone (`VmPTE`). At each step the harness checked that resident shared memory (`RssShmem`) grew as expected and that `VmSwap` was zero.

**PostgreSQL free-list walk.** We allocated one million 64-byte chunks in one 72 MiB `AllocSet`, shuffled the pointers with a fixed seed and freed each chunk individually. Leaving the context intact forces `AllocSetStats()` to follow a long chain of scattered pointers on every dump. That fixed cost explains the nearly flat 130 ms line.

The target signals itself to dump memory contexts. Its `emit_log_hook` samples `MemoryContextMemAllocated()` and suppresses output. The harness verifies each dump completed and no dump messages reached the log. An earlier local test without synthetic fragmentation measured **24 µs per dump** on different hardware.

## Reproduce

Use a disposable Linux host with PostgreSQL 18 server and headers, GCC, Python 3 and sufficient free RAM. Run as a non-root user.

```sh
POOL_GIB=8 ROUNDS=3 bash run.sh
python3 summarize.py results/azure-e128s-v6.csv
```

Both [Azure runs](results/) used [the same code](https://github.com/ardentperf-labs/pg-memory-sampling/tree/f4bc5d4fd20da2ef2302ea810c4ac56a940393e4), PostgreSQL 18.7, Linux 7.0.0-1024-azure and 4 KiB pages. Set `POOL_GIB=512` for the charted run. Medians exclude one warmup. Only the local pilot reused physical pages above 4 GiB.
