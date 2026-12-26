"""Run the tests in parallel, one process per CPU, then the timing ratio alone."""

import faulthandler
import multiprocessing
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = str(ROOT / "tests")
TIMEOUT = 120  # seconds for one test
# A ratio of two timings needs a quiet machine.
ALONE = "test_speed.TestScaling."
# Start the long tests first, so that none is left to run by itself at the
# end. This sets only the order: tests in new modules follow.
LONG_FIRST = ("test_speed.", "test_fixture_facts.", "test_calibrate.")


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def start_worker():
    # A forked worker has the test modules already. A spawned one imports each
    # module when it first needs it.
    if TESTS not in sys.path:
        sys.path.insert(0, TESTS)


def run(name):
    """Run one test. Return the number run, the skips and the failures as text."""
    # Stop a test that hangs, and show where. The pool then reports the loss.
    faulthandler.dump_traceback_later(TIMEOUT, exit=True)
    result = unittest.TestResult()
    result.buffer = True  # show what a test prints only if it fails
    unittest.defaultTestLoader.loadTestsFromName(name).run(result)
    faulthandler.cancel_dump_traceback_later()
    skips = ["%s ... skipped %r" % skip for skip in result.skipped]
    failures = ["%s: %s\n%s" % (kind, test, trace)
                for kind, found in (("ERROR", result.errors), ("FAIL", result.failures)) for test, trace in found]
    failures += ["UNEXPECTED SUCCESS: %s\n" % test for test in result.unexpectedSuccesses]
    return result.testsRun, skips, failures


def main():
    # Let unittest handle filters and its other options, in one process.
    if sys.argv[1:] not in ([], ["-v"], ["--verbose"]):
        return subprocess.call([sys.executable, "-m", "unittest", "discover", "-s", "tests", *sys.argv[1:]], cwd=ROOT)

    start = time.perf_counter()
    verbose = bool(sys.argv[1:])
    os.environ.setdefault("BLUE_PENCIL_STRESS", "1" if verbose else "0")
    os.chdir(ROOT)
    loader = unittest.TestLoader()
    tests = list(flatten(loader.discover(TESTS)))
    # The loader puts a stand-in test for a module that does not import or that
    # skips itself. It has no name to load, so count it here.
    failures = list(loader.errors)
    skipped = sum(type(test).__name__ == "ModuleSkipped" for test in tests)
    names = [test.id() for test in tests if type(test).__module__ != "unittest.loader"]
    names.sort(key=lambda name: not name.startswith(LONG_FIRST))
    if not names and not failures:
        sys.exit("No tests found")

    ran = 0

    def report(name, outcome):
        nonlocal ran, skipped
        count, skips, failed = outcome
        ran += count
        skipped += len(skips)
        failures.extend(failed)
        if failed:
            print("FAILED " + name, flush=True)
        elif verbose:
            print("\n".join(skips) or name + " ... ok", flush=True)

    # Forking skips the imports. Only Linux forks safely.
    context = multiprocessing.get_context("fork" if sys.platform == "linux" else "spawn")
    with ProcessPoolExecutor(min(os.cpu_count() or 1, 61), context, start_worker) as pool:
        jobs = {pool.submit(run, name): name for name in names if not name.startswith(ALONE)}
        try:
            for job in as_completed(jobs):
                report(jobs[job], job.result())
        except BrokenProcessPool:
            sys.exit("A test process died, or a test took over %d seconds. See the traceback above." % TIMEOUT)
    for name in names:
        if name.startswith(ALONE):
            report(name, run(name))

    for text in failures:
        print("=" * 70, text, sep="\n")
    print("Ran %d tests in %.1f s: %d failed, %d skipped" % (ran, time.perf_counter() - start, len(failures), skipped))
    if ran != len(names):
        sys.exit("Found %d tests but ran %d" % (len(names), ran))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
