#!/usr/bin/env bash
# Use a disposable Linux host with PostgreSQL 18. Run as a non-root user.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-measurements.csv}
tmp=$(mktemp -d)
export PATH="$(pg_config --bindir):$PATH" PGDATABASE=postgres PGHOST=$tmp
cleanup() {
    if [[ -f "$tmp/data/postmaster.pid" ]]; then
        pg_ctl -D "$tmp/data" -m immediate stop >&2 || return
    fi
    rm -rf "$tmp"
}
trap cleanup EXIT
if [[ -z ${SOURCES:-} ]]; then
    SOURCES=$tmp/builds
    bash "$here/prepare.sh" "$SOURCES"
fi
echo 'SELECT pg_sleep(900);' > "$tmp/wait.sql"
set -C
: >"$out"
set +C
for mode in vanilla upstream inline paced direct_inline direct_paced; do
    echo "$(date -u) $mode" >&2
    initdb -D "$tmp/data" -A trust --no-locale -E UTF8 -N >/dev/null
    conf="$tmp/data/postgresql.conf"
    cat >>"$conf" <<CFG
listen_addresses=''
unix_socket_directories='$tmp'
max_connections=5100
shared_buffers='256MB'
jit=off
autovacuum=off
max_parallel_workers_per_gather=0
checkpoint_timeout='30min'
CFG
    if [[ $mode != vanilla ]]; then
        cp -r "$SOURCES/$mode/src" "$tmp/src"
        make -s -C "$tmp/src" -j2
        mkdir "$tmp/extension"
        cp "$tmp"/src/*.sql "$tmp/extension/"
        sed "s|\$libdir/pgsentinel|$tmp/src/pgsentinel|" "$tmp/src/pgsentinel.control" >"$tmp/extension/pgsentinel.control"
        cat >>"$conf" <<CFG
dynamic_library_path='$tmp/src:\$libdir'
extension_control_path='$tmp:\$system'
shared_preload_libraries='pg_stat_statements,pgsentinel'
pgsentinel.db_name='postgres'
pgsentinel_ash.max_entries=50000
pgsentinel_ash.sampling_period=1
pgsentinel_pgssh.enable=off
CFG
        case "$mode" in
            *inline|*paced) echo pgsentinel_ash.track_memory=on >>"$conf" ;;
        esac
    fi
    : >"$tmp/server.log"
    pg_ctl -D "$tmp/data" -l "$tmp/server.log" start >&2 || { tail "$tmp/server.log"; exit 1; }
    if [[ $mode != vanilla ]]; then
        psql -Xq -v ON_ERROR_STOP=1 -c 'CREATE EXTENSION pg_stat_statements; CREATE EXTENSION pgsentinel;'
    fi
    pgbench -i -s 10 -q postgres >/dev/null 2>&1
    psql -Xq -v ON_ERROR_STOP=1 -c CHECKPOINT -c 'SELECT sum(abalance) FROM pgbench_accounts' >/dev/null
    python3 "$here/run.py" "$mode" "$out"
    pg_ctl -D "$tmp/data" -m immediate -t 90 stop >&2
    rm -rf "$tmp/data" "$tmp/src" "$tmp/extension"
done
