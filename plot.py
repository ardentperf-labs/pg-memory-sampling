"""Regenerate the README chart from the large Azure run. No dependencies."""
import csv
from collections import defaultdict
from math import log10, log2
from statistics import median

rows = defaultdict(list)
with open('results/azure-e128s-v6.csv') as f:
    for row in csv.DictReader(f):
        gb = int(row['GiB'])
        if int(row['round']) and 0 < gb <= int(row['pool_GiB']):
            rows[gb].append(row)

svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 940 490" '
       'font-family="Arial, sans-serif" font-size="17" fill="#233850">',
       '<rect width="940" height="490" rx="10" fill="white"/>']


def text(x, y, label, attributes=''):
    svg.append(f'<text x="{x}" y="{y}" {attributes}>{label}</text>')


def height(ms):
    return round(405 - 73 * log10(ms), 1)


text(26, 36, 'CPU time per sample', 'font-weight="bold" font-size="23"')
text(26, 63, 'Azure E128s_v6 · Intel Xeon Platinum 8573C · 128 vCPUs · 1 TiB RAM')
text(26, 87, 'PostgreSQL 18.7 · Pinned to one vCPU · Median of three samples', 'fill="#516374"')
for value in (1, 10, 100, 1000, 10000):
    y = height(value)
    svg.append(f'<path d="M110 {y}H805" stroke="#dce3eb"/>')
    text(95, y + 6, f'{value:,} ms', 'text-anchor="end"')
for gb in sorted(rows):
    text(110 + 77 * log2(gb), 434, gb, 'text-anchor="middle"')
text(458, 470, 'Shared buffers touched (GiB) · Both axes logarithmic', 'text-anchor="middle"')

for col, name, color, left in [('rollup_cpu_ns', 'smaps_rollup', '#0864b0', 500),
                               ('log_cpu_ns', 'Suppressed dump', '#b64a10', 692)]:
    text(left, 37, '● ' + name, f'fill="{color}" font-weight="bold"')
    points = []
    for gb in sorted(rows):
        ms = median(int(r[col]) for r in rows[gb]) / 1e6
        x, y = 110 + 77 * log2(gb), height(ms)
        points.append(f'{x},{y}')
        svg.append(f'<circle cx="{x}" cy="{y}" r="5" fill="{color}"/>')
    svg.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="3"/>')
    text(820, y + 6, f'{ms:,.0f} ms', f'fill="{color}" font-weight="bold"')

with open('results/azure-e128s-v6.svg', 'w') as out:
    print(*svg, '</svg>', sep='\n', file=out)
