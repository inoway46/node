"""Fork-only experiment for #67915. Run from the repository root."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys

node, count_arg, output = sys.argv[1:]
count = int(count_arg)
guard = os.environ["GUARD"]
tests = {
    "PR 32 MiB": "test/parallel/test-http-server-close-idle-pending-response.js",
    "Corked 2 B": "test/parallel/test-http-server-close-idle-pending-response-corked.js",
}
totals = {test: Counter() for test in tests}
out = Path(output)
out.mkdir(parents=True, exist_ok=True)
with (out / "runs.jsonl").open("w", encoding="utf-8") as log:
    for index in range(count):
        order = list(tests) if index % 2 == 0 else list(reversed(tests))
        for test in order:
            cmd = [node, "--require", "./.github/experiments/67915/observe.cjs", tests[test]]
            try:
                proc = subprocess.run(cmd, capture_output=True, encoding="utf-8",
                                      errors="replace", timeout=120)
                stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
            except subprocess.TimeoutExpired:
                stdout, stderr, code = "", "Timed out after 120 seconds", None
            match = re.search(r"^queueAfterEnd=(\d+)$", stdout, re.MULTILINE)
            queue = int(match[1]) if match else None
            outcome = "other"
            if queue is not None and code == 0:
                outcome = "pass"
            elif queue is not None and "ECONNRESET" in stderr and code not in (None, 0):
                if "Error: aborted" in stderr or "socket hang up" in stderr:
                    outcome = "reset"
            totals[test][outcome] += 1
            if queue == 0:
                totals[test]["empty"] += 1
            log.write(json.dumps(dict(trial=index+1, test=test, guard=guard, queue=queue,
                                      outcome=outcome, code=code, stdout=stdout, stderr=stderr)) + "\n")
        if (index + 1) % 100 == 0:
            log.flush()
            print(f"{index + 1}/{count} pairs", flush=True)

rows = [f"### {guard} guard", "", "| Test | Runs | Pass | Client reset | Other | Empty queue |",
        "|---|---:|---:|---:|---:|---:|"]
ok = True
for test, stats in totals.items():
    rows.append(f"| {test} | {count} | {stats['pass']} | {stats['reset']} | {stats['other']} | {stats['empty']} |")
    if stats["other"] or (guard == "pr" and stats["pass"] != count):
        ok = False
    if test == "Corked 2 B" and (stats["empty"] or (guard == "stock" and stats["reset"] != count)):
        ok = False
summary = "\n".join(rows) + "\n"
print(summary)
with open(os.environ.get("GITHUB_STEP_SUMMARY", out / "summary.md"), "a", encoding="utf-8") as dest:
    dest.write(summary)
sys.exit(0 if ok else 1)
