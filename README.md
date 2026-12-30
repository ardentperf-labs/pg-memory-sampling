# PostgreSQL memory sampling

- [Cost of reading one backend’s memory usage](#memory-per-backend)
- [The thundering herd problem](#the-thundering-herd-problem)

## Memory per backend

On a 1 TiB Azure E128s_v6, reading `Pss_Anon` from `smaps_rollup` cost about **7.5 ms per GiB** of shared buffers touched. In this stress test, it overtook the suppressed memory dump between 16 and 32 GiB.

![Median CPU time per sample on an Intel Xeon Platinum 8573C VM with 128 vCPUs and 1 TiB RAM. At 512 GiB, smaps_rollup took 3,836 ms and the suppressed dump took 130 ms.](results/azure-e128s-v6.svg)

### What makes each case pathological?

Both tests sample the same backend. We increased the number of populated page-table entries while keeping the allocator’s free list fixed.

**Linux page-table walk.** Even when a reader only wants `Pss_Anon`, Linux walks the target’s shared mappings to compute `smaps_rollup`. We disabled huge pages and read one byte from every 4 KiB page in progressively larger slices of `shared_buffers`. At 512 GiB that populated 134 million page entries. The [Azure run](results/azure-e128s-v6.csv) recorded over 1 GiB of page tables alone (`VmPTE`). At each step the harness checked that resident shared memory (`RssShmem`) grew as expected and that `VmSwap` was zero.

**PostgreSQL free-list walk.** We allocated one million 64-byte chunks in one 72 MiB `AllocSet`, shuffled the pointers with a fixed seed and freed each chunk individually. Leaving the context intact forces `AllocSetStats()` to follow a long chain of scattered pointers on every dump. That fixed cost explains the nearly flat 130 ms line.

The target signals itself to dump memory contexts. Its `emit_log_hook` samples `MemoryContextMemAllocated()` and suppresses output. The harness verifies each dump completed and no dump messages reached the log. An earlier local test without synthetic fragmentation measured **24 µs per dump** on different hardware.

### Reproduce

Use a disposable Linux host with PostgreSQL 18 server and headers, GCC, Python 3 and sufficient free RAM. Run as a non-root user.

```sh
POOL_GIB=8 ROUNDS=3 bash run.sh
python3 summarize.py results/azure-e128s-v6.csv
```

Both [Azure runs](results/) used [the same code](https://github.com/ardentperf-labs/pg-memory-sampling/tree/f4bc5d4fd20da2ef2302ea810c4ac56a940393e4), PostgreSQL 18.7, Linux 7.0.0-1024-azure and 4 KiB pages. Set `POOL_GIB=512` for the charted run. Medians exclude one warmup. Only the local pilot reused physical pages above 4 GiB.

## The thundering herd problem

**Can asking thousands of sessions for their memory usage at once slow down an unrelated query?**

**Yes. We saw a brief spike in tail latency at all ten session counts.** With the direct collector sending signals back to back, unrelated reads that finished in the first 5 ms of each batch had more than twice the p99 latency of reads finishing in the first 250 ms. At 5,000 sessions, that was **405 µs versus 169 µs**. [Pacing the signals](#signal-delivery) reduced the initial spike at every session count, though [p99.9 over the full run](#foreground-latency) went up.

Each sleeping PostgreSQL process needs a little CPU time to report its memory usage. Wake enough processes together and they can briefly occupy every CPU, leaving an unrelated query waiting. Spacing out the signals can leave a CPU free to run that query.

![Example with four CPUs. When four processes wake together, the query waits. When two wake first, the query runs while the other two processes sleep.](concurrency/herd.svg)

The timing of the spike is strong evidence of a thundering herd. The diagram illustrates the mechanism. We didn’t measure how many processes were waiting for a CPU.

Eight pgbench clients target 20,000 indexed reads per second while another 500 to 5,000 backends run `SELECT pg_sleep(900)`. PostgreSQL reports these sleepers as active. They do little CPU work until a signal wakes them.

[Measurements](concurrency/results/azure-e128s-v6.csv) · [Host details](concurrency/results/azure-e128s-v6.txt) · [Reproduction](#reproduce-the-concurrency-test)

### Six configurations

| Label | Collector | Memory requests |
|---|---|---|
| PostgreSQL | None | None |
| Upstream | pgSentinel SQL query | None |
| #84 inline | SQL | After each ASH row |
| #84 paced | SQL | After storing all rows, 100 µs pause per successful send |
| #82 + #84 inline | Direct calls | After each ASH row |
| #82 + #84 paced | Direct calls | After storing all rows, 100 µs pause per successful send |

[Upstream](https://github.com/pgsentinel/pgsentinel/commit/145e73f738821b1fe36575c728635dd7aba26a6a) joins pg_stat_activity to itself to look up blockers. [PR #82](https://github.com/pgsentinel/pgsentinel/pull/82) calls PostgreSQL functions directly. [PR #84](https://github.com/pgsentinel/pgsentinel/pull/84) requests memory measurements through the memory-context interrupt. The paced variants also deduct elapsed collection time from the next wait. The comparison measures these changes together.

[prepare.sh](concurrency/prepare.sh) pins all three revisions. The combined builds use #82's collector with [#84's version check and signal call](concurrency/combine.patch). The [pacing change](concurrency/common.patch) uses a second pass over the [SQL results](concurrency/spi-loop.patch) or [direct collector's rows](concurrency/direct-loop.patch). The four memory builds include [one timing trace per batch](concurrency/trace.py).

### Collection

All three SQL builds captured one full snapshot at 2,000 sleepers and none at 2,500 through 5,000 within the seven-second windows. At 5,000 sleepers, upstream pgSentinel used about one CPU core. With #82 and inline memory requests, the worker used 62 ms of CPU per second and captured six full snapshots.

![Full ASH snapshots and sampler CPU usage at each step](concurrency/results/collection.svg)

A full snapshot has one ASH row per sleeper in the current step. A slow query started earlier may still return a smaller group. Zero full snapshots means none covered the current group during that window. It does not establish that the worker stopped. The CPU metric uses the worker's scheduled runtime from `/proc/PID/schedstat` and excludes backend CPU.

### Foreground latency

With the direct collector, pacing increased full-run p99.9 at all ten steps. At 5,000 sleepers it reached 332 µs, compared with 202 µs inline and 173 µs on vanilla PostgreSQL. The SQL builds did little memory sampling at high concurrency, which limits latency comparisons.

![p99 and p99.9 foreground latency in all six configurations](concurrency/results/latency.svg)

Latency runs from the scheduled transaction start through completion, including client scheduling delay. Each cell comes from a single seven-second run. Counts increase in order, so isolated spikes and small differences need confirmation. This fixed-rate test does not measure maximum throughput.

### Signal delivery

With the direct collector, pacing lowered foreground p99 in the first 5 ms of dispatch at all ten steps. At 5,000 sleepers it fell from 405 to 261 µs. Sending requests to those sleepers took 58 ms inline and 834 ms paced. The corresponding p99 values over the first 250 ms were nearly identical at 169 and 170 µs. Mean ASH intervals were 1,073 ms inline and 999 ms paced.

![Batch duration and p99 foreground latency during the first 5 and 250 milliseconds](concurrency/results/delivery.svg)

The dispatch timer starts inside the first request and ends after the loop. It includes interleaved row storage for inline delivery and the final sleep for paced delivery. The worker does not wait for replies. At high session counts even the 250 ms window can cover only part of a batch.

### Method

One [Azure host](concurrency/results/azure-e128s-v6.txt), six sequential private clusters in table order. Each has 5,100 connection slots, 256 MiB shared buffers and a warmed scale-10 pgbench database. JIT, parallel queries and autovacuum are off. Vanilla loads no extensions. The other clusters preload pg_stat_statements and pgSentinel with PGSSH off, 50,000 ASH slots and a one-second target interval. Normal PostgreSQL logging is essential because #84 uses the log hook. More than 99.9% of sleeper rows in full snapshots had memory values in each memory-enabled build.

After a one-second warmup, the harness adds 500 sleepers per step. It verifies the active query count before and after every run. Foreground clients use `pgbench -S -M simple -c 8 -j 8 -R 20000` over Unix sockets. The harness records individual transaction latencies and completion timestamps with `pgbench -l` in tmpfs, waits 1.1 seconds for pending signals and reads ASH. It uses NumPy to compute percentiles from the transaction log. A transaction that stalls past the end of a window falls outside that window.

- `timestamps` counts distinct ASH timestamps for sleepers during the measured window. `full_samples` counts timestamps covering the current group. `interval_ms` needs at least two such timestamps.
- `populated` counts non-null memory values across those full snapshots. Divide by `sleepers × full_samples` for coverage. A later response can populate a previous row. Coverage is not a count of acknowledged signals.
- `batches` counts traces matched to full snapshots. `dispatch_ms` and `offset_ms` are median batch duration and median delay from ASH timestamp to first request. `first5_us` and `first250_us` are p99 across transactions completing within those windows from first request. Only whole windows count.
- `over1ms` counts transactions above 1 ms. `worker_ms_s` is CPU milliseconds per second. Blank fields mean unavailable or inapplicable.

### Reproduce the concurrency test

Use a disposable Linux host with PostgreSQL 18, development headers, pgbench, GCC, Make, Git, Python 3 and NumPy. Allow at least 5,100 backend processes and enough free memory. Run as a non-root user from the repository root. The harness creates trust-authenticated clusters on private Unix sockets and removes them after immediate shutdown.

```sh
cd concurrency
STEPS=1 SECONDS_PER_STEP=3 bash run.sh pilot.csv
bash run.sh measurements.csv
python3 plot.py
```

The plot script reads the saved Azure CSV. The Azure run used a copy of the sources prepared locally with `bash prepare.sh /path/to/builds` and passed to `run.sh` via `SOURCES`.
