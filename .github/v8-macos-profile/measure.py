"""Fork-only macOS probe. Profile a full cold V8 build or its first 200 steps."""

import csv
import os
import re
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SAMPLE_STEPS = 200
CLANG = re.compile(r'\.?clang(?:\+\+)?(?:-\d+)?(?:-wrapped)?')


def output(*cmd):
    return subprocess.check_output(cmd, text=True)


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


def profile(drv, mode, summary):
    if mode not in ('full', 'sample'):
        raise ValueError(f'Unknown profile mode: {mode}')
    logs = Path('logs')
    scope = 'full build' if mode == 'full' else f'first {SAMPLE_STEPS} Ninja steps'
    print(f'### V8 -j{os.environ["NINJA_JOBS"]} — {scope}\n\n`{drv}`\n', file=summary)
    print('| Ninja step | Seconds from buildPhase |\n|---|---:|', file=summary)
    total = None
    compilations = []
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
                    step, total = int(step), int(total)
                    expected = len(times) + 1
                    if step != expected:
                        raise RuntimeError(f'Expected step {expected}, got {step}')
                    if 'ccache ' in command:
                        raise RuntimeError('Unexpected compiler cache in V8 build')
                    compilations.append(command.startswith('clang++ ') and ' -c ' in command)
                    times.append(now - start)
                    elapsed = round(times[-1], 2)
                    print(f'{elapsed}s [{step}/{total}] {command.split()[-1]}')
                    if step in (1, 50, 100, 113, 114, 150, SAMPLE_STEPS, 1200, 1400, total):
                        print(f'| {step}/{total} | {elapsed} |', file=summary, flush=True)
                    if mode == 'sample' and step == SAMPLE_STEPS:
                        if not any(compilations):
                            raise RuntimeError('No V8 compilation in the sample')
                        print('Reached the sample limit. Interrupting Nix intentionally.')
                        break
                else:
                    if build.wait() != 0:
                        raise subprocess.CalledProcessError(build.returncode, build.args)
                    if len(times) < SAMPLE_STEPS or len(times) != total or not any(compilations):
                        raise RuntimeError('Expected a complete cold V8 build. Check for a cache hit or missing steps.')
                    print(f'| Nix finished | {time.monotonic() - start:.2f} |', file=summary)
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
    report(summary, times[:SAMPLE_STEPS], compilations[:SAMPLE_STEPS],
           [row for row in samples if row['seconds'] <= times[SAMPLE_STEPS - 1]])
    if mode == 'full':
        report(summary, times, compilations, samples)


def report(summary, times, compilations, samples):
    gaps = [b - a for a, b in zip(times, times[1:])]
    metrics = {
        'Elapsed seconds': round(times[-1], 2),
        'Longest progress gap (s)': round(max(gaps), 2),
        'Gaps of at least 60 s': sum(gap >= 60 for gap in gaps),
        'clang++ compilations': sum(compilations),
        'Samples': len(samples),
    }
    for key in ('busy_pct', 'clang_count', 'clang_cpu_pct', 'clang_rss_mib', 'compressor_mib', 'swap_used_mib'):
        metrics[f'Peak {key}'] = max(row[key] for row in samples)
    for key in ('swapins', 'swapouts', 'pageouts'):
        metrics[f'{key} (pages)'] = samples[-1][key] - samples[0][key]
    print(f'\n| Metric | First {len(times)} steps |\n|---|---:|', file=summary)
    for metric, value in metrics.items():
        print(f'| {metric} | {value} |', file=summary)


if __name__ == '__main__':
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
        profile(sys.argv[1], os.environ['PROFILE_MODE'], summary)
