import csv
import sys
from statistics import median
from collections import defaultdict
rows=defaultdict(list)
for r in csv.DictReader(open(sys.argv[1] if len(sys.argv)>1 else 'measurements.csv')):
    if int(r['round']):
        rows[int(r['GiB'])].append(r)
print('Touched GiB  Type        Rollup CPU ms   Rollup wall ms   Dump CPU ms')
for gb,rr in rows.items():
    kind='distinct' if gb<=int(rr[0]['pool_GiB']) else 'aliased'
    ms=[median(int(r[c]) for r in rr)/1e6 for c in ('rollup_cpu_ns','rollup_wall_ns','log_cpu_ns')]
    print(f'{gb:>11}  {kind:10} {ms[0]:14.3f} {ms[1]:16.3f} {ms[2]:13.3f}')
