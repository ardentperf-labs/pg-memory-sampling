# PostgreSQL memory sampling

Compare CPU time for reading `Pss_Anon` from another backend's `smaps_rollup` and a self-signaled PostgreSQL memory dump suppressed by `emit_log_hook`. The target touches 4 KiB pages across shared buffers and holds one million randomly freed 64-byte chunks.

On a disposable Linux host with PostgreSQL 18 server and development files, GCC and Python 3, run as a non-root user with enough spare RAM.

```sh
POOL_GIB=8 bash run.sh
python3 summarize.py results/local.csv
```

The script creates a temporary cluster and writes `measurements.csv`. Use a power of two for the pool size. Medians exclude the first pair. Local pilot results above 4 GiB reuse physical pages via `MAX_GIB=128`. The peers run adds three backends touching the same pool.
