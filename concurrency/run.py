"""Fixed-rate foreground reads with an increasing number of active sleepers."""
import csv
import os
import re
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

os.environ['OPENBLAS_NUM_THREADS'] = '1'
import numpy as np

mode, output = sys.argv[1:]
memory = mode.endswith(('inline', 'paced'))
seconds = int(os.getenv('SECONDS_PER_STEP', '7'))
root = Path(os.environ['PGHOST'])
pgbench = ['pgbench', '-n', '-M', 'simple', '-j', '8']
load = pgbench + ['-c', '8', '-S', '-R', '20000']
sleepers = []


def sql(query):
    return sp.check_output(['psql', '-XAtq', '-v', 'ON_ERROR_STOP=1', '-c', query], text=True).strip()


def active():
    # A sleeper servicing an interrupt can briefly clear its wait event.
    return int(sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='sleepers' "
                   "AND state='active' AND query LIKE 'SELECT pg_sleep(900)%'"))


def add_sleepers(count):
    args = pgbench + ['-t', '1', '-c', '500', '-f', str(root / 'wait.sql'), 'postgres']
    sleepers.append(sp.Popen(args, env=dict(os.environ, PGAPPNAME='sleepers'),
                             stdout=sp.DEVNULL, stderr=sp.DEVNULL))
    for _ in range(100):
        time.sleep(.1)
        if active() == count:
            return
        if any(client.poll() is not None for client in sleepers):
            break
    raise RuntimeError(f'{active()} sleepers ready, expected {count}')


def window_p99(end, lat, starts, width):
    starts = starts[(starts >= end.min()) & (starts <= end.max()-width)]
    if len(starts):
        delta = end - starts[np.maximum(0, np.searchsorted(starts, end, side='right')-1)]
        part = lat[(delta >= 0) & (delta < width)]
        if len(part):
            return round(np.percentile(part, 99))
    return ''


def ash(row, end, lat):
    mem = 'count(memory_bytes)' if memory else '0'
    data = sql(f"""SELECT (extract(epoch FROM ash_time)*1000000)::bigint, count(*), {mem}
                   FROM pg_active_session_history WHERE application_name='sleepers'
                   AND (extract(epoch FROM ash_time)*1000000)::bigint BETWEEN {end.min()} AND {end.max()}
                   GROUP BY ash_time ORDER BY 1""")
    samples = [list(map(int, line.split('|'))) for line in data.splitlines()]
    # A collection started at a previous step can arrive during this step.
    full = {t: v for t, n, v in samples if n == row['sleepers']}
    row.update(timestamps=len(samples), full_samples=len(full))
    if len(full) > 1:
        row['interval_ms'] = round(np.diff(list(full)).mean()/1000, 1)
    if not memory or not full:
        return
    row['populated'] = sum(full.values())
    if not row['populated']:
        raise RuntimeError('No backend memory measurements')
    trace = []
    for line in (root / 'server.log').read_text().splitlines():
        if line.startswith('DISPATCH '):
            # PostgreSQL uses 2000-01-01 as its timestamp epoch.
            stamp, first, last = (int(x)+946684800000000 for x in line.split()[1:])
            if stamp in full:
                trace.append([first, last-first, first-stamp])
    row['batches'] = len(trace)
    if trace:
        starts, span, offset = np.array(trace).T
        row.update(dispatch_ms=round(np.median(span)/1000, 2),
                   offset_ms=round(np.median(offset)/1000, 2),
                   first5_us=window_p99(end, lat, starts, 5000),
                   first250_us=window_p99(end, lat, starts, 250000))


def measure(count):
    add_sleepers(count)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as tmp:
        before = cpu()
        out = sp.check_output(load + ['-T', str(seconds), '-l', '--log-prefix=' + tmp + '/tx',
                                      'postgres'], text=True)
        after = cpu()
        if 'number of failed transactions: 0 ' not in out or active() != count:
            raise RuntimeError(out)
        log = np.concatenate([np.loadtxt(p, usecols=(2, 4, 5), dtype='i8', ndmin=2)
                              for p in Path(tmp).glob('tx*')])
    lat = log[:, 0]
    end = log[:, 1]*1000000 + log[:, 2]
    row = dict(mode=mode, sleepers=count, seconds=seconds, transactions=len(log),
               tps=round(float(re.search(r'tps = ([\d.]+)', out)[1])),
               p99_us=round(np.percentile(lat, 99)), p999_us=round(np.percentile(lat, 99.9)),
               max_us=int(max(lat)), over1ms=int((lat > 1000).sum()), worker_ms_s='',
               timestamps='', full_samples='', interval_ms='', populated='', batches='',
               dispatch_ms='', offset_ms='', first5_us='', first250_us='')
    time.sleep(1.1)  # Allow the last dispatch to finish before inspecting the ring.
    if pid:
        row['worker_ms_s'] = round((after-before)/1e6/seconds, 1)
        ash(row, end, lat)
    return row


def cpu():
    return int(Path(f'/proc/{pid}/schedstat').read_text().split()[0]) if pid else 0


pid = sql("SELECT pid FROM pg_stat_activity WHERE backend_type='pgsentinel'")
if bool(pid) != (mode != 'vanilla'):
    raise RuntimeError('Unexpected worker configuration')
sp.run(load + ['-T', '1', 'postgres'], stdout=sp.DEVNULL, check=True)
with open(output, 'a', newline='') as f:
    for step in range(1, int(os.getenv('STEPS', '10'))+1):
        row = measure(step * 500)
        writer = csv.DictWriter(f, fieldnames=row, lineterminator='\n')
        if not f.tell():
            writer.writeheader()
        writer.writerow(row)
        f.flush()
        print(mode, step, row['full_samples'], file=sys.stderr, flush=True)
