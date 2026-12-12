"""Run each unittest module in its own interpreter, in parallel."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(module):
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", module.name, *sys.argv[1:]]
    return subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def main():
    modules = sorted((ROOT / "tests").glob("test*.py"))
    if not modules:
        sys.exit("No test modules found")
    failed = False
    with ThreadPoolExecutor(max_workers=5) as pool:
        for module, result in zip(modules, pool.map(run, modules)):
            print(module.name, flush=True)
            sys.stdout.buffer.write(result.stdout)
            failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
