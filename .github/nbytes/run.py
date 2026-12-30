"""Fork only. Compare Node binaries on one CPU, shuffling order each round."""
import json
import os
from pathlib import Path
import random
from statistics import median
import subprocess

logs = Path('results')
rng = random.Random(42)
data = {v: [] for v in ('old', 'new', 'plain', 'skip')}
rounds = int(os.getenv('ROUNDS', '12'))
official = [('ucs2', 'neighbouring pool', 4000), ('utf8', 'neighbouring pool', 4000),
            ('utf8', 'a' * 17, 50000)]
for i in range(rounds):
    for v in rng.sample(list(data), len(data)):
        exe = str(logs / ('node-' + v))
        row = json.loads(subprocess.check_output([exe, '.github/nbytes/bench.cjs'], timeout=60))
        if i < 6:
            for encoding, needle, count in official:
                cmd = [exe, 'benchmark/buffers/buffer-indexof.js', 'encoding=' + encoding,
                       'type=string', 'search=' + needle, 'n=' + str(count)]
                line = subprocess.check_output(cmd, text=True, timeout=90).strip()
                print(i, v, line, flush=True)
                row[f'stock/{encoding}/{needle}'] = 1e9 / float(line.split(': ')[-1].replace(',', ''))
        data[v].append(row)
    (logs / 'samples.json').write_text(json.dumps(data, indent=2))

summary = ['### Buffer searches, median ns per call (lower is faster)',
           '| Case | Runs | Base | PR 23 | span | DropFront | PR vs base | DropFront vs base |',
           '|---|---:|---:|---:|---:|---:|---:|---:|']
for case in data['old'][0]:
    rows = [[s[case] for s in runs if case in s] for runs in data.values()]
    a, b, c, d = map(median, rows)
    summary.append(f'| {case} | {len(rows[0])} | {a:.1f} | {b:.1f} | {c:.1f} | {d:.1f} | '
                   f'{b/a-1:+.1%} | {d/a-1:+.1%} |')
report = '\n'.join(summary) + '\n'
print(report)
(logs / 'summary.md').write_text(report)
with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
    f.write(report)
