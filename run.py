import csv
import os
import subprocess
import sys
from pathlib import Path

pool = int(os.environ['POOL_GIB'])
limit = int(os.getenv('MAX_GIB', pool))
assert pool > 0 and pool & (pool - 1) == 0 and limit >= pool


class Backend:
    def __init__(self):
        self.p = subprocess.Popen(['psql', '-XqAt', '-v', 'ON_ERROR_STOP=1'],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def sql(self, query):
        print(query + ';', file=self.p.stdin, flush=True)
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(query)
        return line.strip()

    def close(self):
        self.p.stdin.close()
        if self.p.wait():
            raise RuntimeError('psql failed')


target = Backend()
for name, args, out in [('fragment', '', 'bigint'), ('dump_sample', '', 'text'),
                        ('touch_pool', 'int', 'int'), ('read_rollup', 'int', 'text')]:
    target.sql(f"CREATE FUNCTION {name}({args}) RETURNS {out} AS '{sys.argv[1]}',"
               f"'{name}' LANGUAGE C STRICT VOLATILE; SELECT 1")
reader = Backend()
pid = int(target.sql('SELECT pg_backend_pid()'))
print('Fragmented context bytes', target.sql('SELECT fragment()'))
peers = [Backend() for _ in range(int(os.getenv('PEERS', 0)))]
for peer in peers:
    peer.sql(f'SELECT touch_pool({pool})')

with open('measurements.csv', 'w') as out:
    w = csv.writer(out, lineterminator='\n')
    w.writerow(['GiB', 'pool_GiB', 'rss_shmem_kb', 'pte_kb', 'swap_kb', 'round',
                'pss_anon_kb', 'rollup_cpu_ns', 'rollup_wall_ns', 'log_cpu_ns', 'messages'])
    for gb in [0] + [2**i for i in range(limit.bit_length())]:
        target.sql(f'SELECT touch_pool({gb})')
        status = Path(f'/proc/{pid}/status').read_text()
        fields = {s.split(':')[0]: int(s.split()[1]) for s in status.splitlines()
                  if s.startswith(('VmPTE:', 'RssShmem:', 'VmSwap:'))}
        rss = fields['RssShmem']
        if gb == 0:
            initial = rss
        if abs((rss - initial) / 1024**2 - gb) > 0.15 or fields['VmSwap']:
            raise RuntimeError(f'Unexpected residency at {gb} GiB: {fields}')
        print(gb, 'GiB', fields)
        for i in range(int(os.getenv('ROUNDS', 5)) + 1):
            if i % 2:
                roll = reader.sql(f'SELECT read_rollup({pid})')
                dump = target.sql('SELECT dump_sample()')
            else:
                dump = target.sql('SELECT dump_sample()')
                roll = reader.sql(f'SELECT read_rollup({pid})')
            w.writerow([gb, pool, rss, fields['VmPTE'], fields['VmSwap'], i,
                        *roll.split(','), *dump.split(',')])
            out.flush()
for backend in peers + [target, reader]:
    backend.close()
