#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$(pg_config --bindir):$PATH"
d=$(mktemp -d)
export PGHOST="$d" PGDATABASE=postgres LC_ALL=C
export POOL_GIB=${POOL_GIB:-4}
gcc -D_GNU_SOURCE -O2 -Wall -Werror -fPIC -shared -I"$(pg_config --includedir-server)" bench.c -o "$d/bench.so"
initdb -D "$d/db" -N -A trust --no-locale >/dev/null
cat >>"$d/db/postgresql.conf" <<CONF
listen_addresses=''
unix_socket_directories='$d'
jit=off
huge_pages=off
shared_buffers='${POOL_GIB}GB'
shared_memory_type=mmap
max_parallel_workers_per_gather=0
log_min_messages=warning
CONF
taskset -c "${CPU:-0}" pg_ctl -D "$d/db" -l "$d/log" start
trap 'pg_ctl -D "$d/db" stop; cp "$d/log" server.log; rm -rf "$d"' EXIT
pg_config --version
uname -r
grep -m1 "model name" /proc/cpuinfo
python3 -u run.py "$d/bench.so"
if grep -E 'Grand total:|logging memory contexts|level: [0-9]+;|more child contexts' "$d/log"; then exit 1; fi
python3 summarize.py
