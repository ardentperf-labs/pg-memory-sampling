"""Rebuild the three README figures from the consolidated Azure run."""
import csv
from pathlib import Path

folder = Path(__file__).parent / 'results'
with (folder / 'azure-e128s-v6.csv').open() as f:
    rows = {(r['mode'], int(r['sleepers'])): r for r in csv.DictReader(f)}
labels = dict(vanilla='PostgreSQL', upstream='Upstream', inline='#84 inline',
              paced='#84 paced', direct_inline='#82 + #84 inline', direct_paced='#82 + #84 paced')
counts = range(500, 5001, 500)
assert len(rows) == len(labels)*len(counts)
collectors = list(labels)[1:]
tracking = list(labels)[2:]


def box(x, y, w, h, color, radius=4):
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{color}"/>')


def text(x, y, value, size=18, color='#193149', bold=False, anchor='start'):
    weight = 'bold' if bold else 'normal'
    svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
               f'font-weight="{weight}" text-anchor="{anchor}">{value}</text>')


def panel(y, title, modes, field, fmt, limits, palette):
    text(26, y, title, 21, bold=True)
    text(26, y+32, 'Active sleepers', 16, '#486079')
    for j, count in enumerate(counts):
        text(240+79*j, y+32, f'{count:,}', 16, '#486079', anchor='middle')
    y += 42
    for mode in modes:
        if mode == 'direct_inline':
            y += 8
        text(26, y+24, labels[mode], 18, bold=mode.startswith('direct'))
        for j, count in enumerate(counts):
            raw = rows[mode, count][field]
            x = 203+79*j
            if raw:
                value = float(raw)
                shade = sum(value >= n for n in limits)
                box(x, y, 74, 35, palette[shade])
                text(x+37, y+24, fmt(value), 17, 'white' if shade >= 3 else '#132c43',
                     anchor='middle')
            else:
                text(x+37, y+24, '–', 18, '#8292a2', anchor='middle')
        y += 39
    return y


def figure(name, title, sections, note):
    svg.clear()
    text(26, 42, title, 27, bold=True)
    text(26, 74, 'Azure E128s_v6 · Intel Xeon Platinum 8573C · 128 vCPUs · 1 TiB RAM · PostgreSQL 18.7',
         18, '#486079')
    y = 121
    for section in sections:
        y = panel(y, *section) + 42
    text(26, y-10, note, 17, '#486079')
    head = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {y+16}" font-family="Arial,sans-serif">'
    bg = f'<rect width="1000" height="{y+16}" rx="12" fill="white"/>'
    (folder / (name+'.svg')).write_text('\n'.join([head, bg, *svg, '</svg>'])+'\n')


svg = []
blue = ['#edf3fa', '#c8def4', '#90bfed', '#306ca6', '#144977']
green = ['#f2f4f6', '#ccebe5', '#83cfc3', '#18796e', '#07584e']
orange = ['#f7f1e9', '#ffe0b4', '#ffb775', '#a94a0f', '#77320b']


def integer(v):
    return f'{v:,.0f}'


figure('collection', 'How much activity did ASH capture in seven seconds?', [
    ('Snapshots containing every sleeper', collectors, 'full_samples', integer, [1, 3, 5, 7], green),
    ('Sampler CPU time in ms per second', collectors, 'worker_ms_s', integer, [25, 100, 400, 800], blue)],
    'Darker cells indicate higher values. 1,000 ms/s is one CPU core. Vanilla PostgreSQL has no ASH worker.')

figure('latency', 'Foreground reads under a fixed load of 20,000 requests/s', [
    ('p99 latency in µs', labels, 'p99_us', integer, [145, 155, 175, 250], blue),
    ('p99.9 latency in µs', labels, 'p999_us', integer, [200, 300, 500, 1000], orange)],
    'Latency includes scheduling delay. Each cell represents one seven-second run. Darker means slower.')

figure('delivery', 'How long did dispatch take, and what happened to reads?', [
    ('Median time to send one batch in ms', tracking, 'dispatch_ms', lambda v: f'{v:.1f}', [10, 50, 200, 500], blue),
    ('Foreground p99 in the first 5 ms of each batch in µs', tracking, 'first5_us', integer, [175, 225, 300, 450], orange),
    ('Foreground p99 in the first 250 ms of each batch in µs', tracking, 'first250_us', integer, [175, 225, 300, 450], orange)],
    'Dashes indicate no qualifying batch or window. The sender can still be dispatching after 250 ms.')
