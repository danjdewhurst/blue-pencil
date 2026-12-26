"""Run the quick suite, reference checks and README smoke test offline."""

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    for command in (
        ["scripts/test.py"],
        ["evals/check.py", "--all", "evals/examples"],
        ["skills/blue-pencil/scripts/bluepencil.py", "scan", "README.md", "--fail-on", "artefacts"],
    ):
        print("+", sys.executable, *command, flush=True)
        status = subprocess.call([sys.executable, *command], cwd=ROOT)
        if status:
            return status
    return 0


if __name__ == "__main__":
    sys.exit(main())
