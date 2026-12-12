"""Run a quick check in parallel. Delegate filtered and stress runs to unittest."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISCOVER = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]


def run(module):
    return subprocess.run(
        [*DISCOVER, "-p", module.name], cwd=ROOT, timeout=120,
        env=dict(os.environ, BLUE_PENCIL_STRESS="0"),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def main():
    # A filter can match just one module. Let unittest determine the exit
    # code once for the whole suite, as in a direct run on this Python version.
    if sys.argv[1:] or os.environ.get("BLUE_PENCIL_STRESS", "0") != "0":
        return subprocess.call([*DISCOVER, *sys.argv[1:]], cwd=ROOT)

    modules = sorted((ROOT / "tests").glob("test*.py"))
    if not modules:
        sys.exit("No test modules found")
    failed = []
    with ThreadPoolExecutor(max_workers=min(len(modules), os.cpu_count() or 1)) as pool:
        jobs = {pool.submit(run, module): module.name for module in modules}
        for job in as_completed(jobs):
            name = jobs[job]
            print(name, flush=True)
            try:
                result = job.result()
            except subprocess.TimeoutExpired as exc:
                sys.stdout.buffer.write(exc.stdout or b"")
                print("Timed out after 120 seconds")
                failed.append(name)
                continue
            sys.stdout.buffer.write(result.stdout)
            if result.returncode:
                failed.append(name)
    if failed:
        sys.exit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    sys.exit(main())
