"""Fork-only macOS probe. Compare two cold V8 builds on the same runner."""

import csv
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TARGET = 200
CLANG = re.compile(r'\.?clang(?:\+\+)?(?:-\d+)?(?:-wrapped)?')


def output(*cmd):
    return subprocess.check_output(cmd, text=True)


def wait_for_idle():
    # Nix's daemon may still be cleaning up after nix-build exits.
    for _ in range(30):
        names = {os.path.basename(line.strip()) for line in output('ps', '-axwwo', 'comm=').splitlines()}
        if 'ninja' not in names and not any(CLANG.fullmatch(name) for name in names):
            return
        time.sleep(2)
    raise RuntimeError('Ninja or clang is still running, refusing to overlap measurements')


def sample():
    vm = output('vm_stat')
    page = int(re.search(r'page size of (\d+)', vm)[1])
    pages = {k: int(v) for k, v in re.findall(r'^([^:]+):\s+(\d+)\.', vm, re.M)}
    swap = output('sysctl', '-n', 'vm.swapusage')
    clang = []
    for line in output('ps', '-axwwo', 'pcpu=,rss=,comm=').splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3:
            continue
        cpu, rss, comm = fields
        if CLANG.fullmatch(os.path.basename(comm)):
            clang.append((float(cpu), int(rss)))
    # Use the second sample for a one-second window of system CPU usage.
    top = output('top', '-l', '2', '-s', '1', '-n', '0')
    idle = re.findall(r'([\d.]+)% idle', top)[-1]
    return {
        'busy_pct': round(100 - float(idle), 1),
        'clang_count': len(clang),
        'clang_cpu_pct': round(sum(cpu for cpu, _ in clang), 1),
        'clang_rss_mib': round(sum(rss for _, rss in clang) / 1024),
        'free_mib': round(pages['Pages free'] * page / 2**20),
        'active_mib': round(pages['Pages active'] * page / 2**20),
        'wired_mib': round(pages['Pages wired down'] * page / 2**20),
        'compressor_mib': round(pages['Pages occupied by compressor'] * page / 2**20),
        'swap_used_mib': float(re.search(r'used =\s*([\d.]+)M', swap)[1]),
        'swapins': pages['Swapins'],
        'swapouts': pages['Swapouts'],
        'pageouts': pages['Pageouts'],
    }


def monitor(start, stopped, logs):
    previous = {}
    rows = []
    with (logs / 'resources.csv').open('w', buffering=1) as f:
        while not stopped.is_set():
            now = time.monotonic()
            row = {'seconds': round(now - start, 2), **sample()}
            for key in ('swapins', 'swapouts', 'pageouts'):
                row[key + '_delta'] = row[key] - previous.get(key, row[key])
            if not previous:
                writer = csv.DictWriter(f, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            print(' '.join(f'{k}={v}' for k, v in row.items()))
            rows.append(row)
            previous = row
            stopped.wait(max(0, 30 - (time.monotonic() - now)))
    return rows


def profile(label, drv, summary):
    wait_for_idle()
    logs = Path('logs') / label
    logs.mkdir()
    print(f'Profiling {label}: {drv}')
    print(f'\n### {label} — first {TARGET} Ninja steps\n\n`{drv}`\n', file=summary)
    print('| Ninja step | Seconds from buildPhase |\n|---|---:|', file=summary)
    commands = Counter()
    times = []
    stopped = threading.Event()
    start = None
    with ThreadPoolExecutor(1) as pool, (logs / 'build.log').open('w', buffering=1) as log:
        with subprocess.Popen(['nix-build', '--no-out-link', drv], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, errors='replace') as build:
            try:
                building_v8 = False
                for line in build.stdout:
                    now = time.monotonic()
                    stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
                    offset = '-' if start is None else f'{now - start:.3f}s'
                    print(stamp, offset, line, end='', file=log)
                    if start is None:
                        print(line, end='')
                        if f"building '{drv}'" in line:
                            building_v8 = True
                        if building_v8 and 'Running phase: buildPhase' in line:
                            start = now
                            monitor_task = pool.submit(monitor, start, stopped, logs)
                        continue
                    if monitor_task.done():
                        monitor_task.result()
                    progress = re.search(r'\[(\d+)/(\d+)\] (.*)', line)
                    if not progress:
                        print(line, end='')
                        continue
                    step, total, command = progress.groups()
                    expected = len(times) + 1
                    if int(step) != expected:
                        raise RuntimeError(f'Expected step {expected}, got {step}')
                    if 'ccache ' in command:
                        raise RuntimeError('Unexpected compiler cache in V8 build')
                    if command.startswith('clang++ ') and ' -c ' in command:
                        commands[command] += 1
                    times.append(now - start)
                    elapsed = round(times[-1], 2)
                    print(f'{elapsed}s [{step}/{total}] {command.split()[-1]}')
                    if int(step) in (1, 50, 100, 113, 114, 150, TARGET):
                        print(f'| {step}/{total} | {elapsed} |', file=summary, flush=True)
                    if int(step) == TARGET:
                        print('Reached the sample limit. Interrupting Nix intentionally.')
                        break
                else:
                    raise RuntimeError(f'V8 did not reach step {TARGET}. Check for a cache hit or build failure.')
            finally:
                stopped.set()
                if build.poll() is None:
                    build.send_signal(signal.SIGINT)
                    try:
                        build.communicate(timeout=30)
                    except subprocess.TimeoutExpired:
                        build.kill()
                        build.communicate()
    samples = monitor_task.result()
    if not samples:
        raise RuntimeError('No resource samples collected')
    gaps = [b - a for a, b in zip(times, times[1:])]
    metrics = {
        f'Seconds to step {TARGET}': round(times[-1], 2),
        'Longest progress gap (s)': round(max(gaps), 2),
        'Gaps of at least 60 s': sum(gap >= 60 for gap in gaps),
        'clang++ compilations': sum(commands.values()),
        'Samples': len(samples),
    }
    for key in ('busy_pct', 'clang_count', 'clang_cpu_pct', 'clang_rss_mib', 'compressor_mib', 'swap_used_mib'):
        metrics[f'Peak {key}'] = max(row[key] for row in samples)
    for key in ('swapins', 'swapouts', 'pageouts'):
        metrics[f'{key} (pages)'] = samples[-1][key] - samples[0][key]
    return commands, metrics


if __name__ == '__main__':
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
        j2_cmds, j2 = profile('j2', sys.argv[2], summary)
        default_cmds, default = profile('default', sys.argv[1], summary)
        shared = sum((default_cmds & j2_cmds).values())
        print('\n### Cold build comparison (same runner, partial builds)\n', file=summary)
        print('| Metric | Default | -j2 |\n|---|---:|---:|', file=summary)
        for metric in default:
            print(f'| {metric} | {default[metric]} | {j2[metric]} |', file=summary)
        print(f'\nThe samples share {shared} identical clang++ compile commands. '
              'Ninja may schedule different files in each sample.', file=summary)
