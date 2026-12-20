"""Run modules in parallel, then run full-size speed checks on their own."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISCOVER = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]


def run(module, stress):
    return subprocess.run(
        [*DISCOVER, "-p", module.name, *sys.argv[1:]], cwd=ROOT, timeout=120,
        env=dict(os.environ, BLUE_PENCIL_STRESS=stress),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )


def report(name, job, failed):
    print(name, flush=True)
    try:
        result = job.result()
    except subprocess.TimeoutExpired as exc:
        sys.stdout.buffer.write(exc.stdout or b"")
        print("Timed out after 120 seconds")
        failed.append(name)
        return
    sys.stdout.buffer.write(result.stdout)
    if result.returncode:
        failed.append(name)


def main():
    # A filter can match just one module. Let unittest determine the exit
    # code once for the whole suite, as in a direct run on this Python version.
    if sys.argv[1:] not in ([], ["-v"], ["--verbose"]):
        return subprocess.call([*DISCOVER, *sys.argv[1:]], cwd=ROOT)

    stress = os.environ.get("BLUE_PENCIL_STRESS", "1" if sys.argv[1:] else "0")
    tests = ROOT / "tests"
    # Filename filters cannot reliably partition nested test packages.
    if any(tests.glob("*/__init__.py")) or any(tests.glob("*/**/test*.py")):
        return subprocess.call([*DISCOVER, *sys.argv[1:]], cwd=ROOT,
                               env=dict(os.environ, BLUE_PENCIL_STRESS=stress))

    modules = sorted(tests.glob("test*.py"))
    if not modules:
        sys.exit("No test modules found")
    speed = tests / "test_speed.py"
    if stress != "0":
        modules.remove(speed)

    failed = []
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 1) as pool:
        jobs = {pool.submit(run, module, stress): module.name for module in modules}
        for job in as_completed(jobs):
            report(jobs[job], job, failed)
        if stress != "0":
            report(speed.name, pool.submit(run, speed, stress), failed)
    if failed:
        sys.exit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    sys.exit(main())
