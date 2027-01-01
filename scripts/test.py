"""Run the tests in parallel, one process per CPU, then the timing ratio alone."""

import faulthandler
import multiprocessing
import os
import sys
import threading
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
LONG_FIRST = ("test_speed.", "test_fixture_facts.", "test_calibrate.", "test_runners.TestRunCli.")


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
    """Run one test. Return its skips and failures as text."""
    # Stop a test that hangs, and show where. The pool then reports the loss.
    faulthandler.dump_traceback_later(TIMEOUT, exit=True)
    result = unittest.TestResult()
    result.buffer = True  # show what a test prints only if it fails
    failures = []
    try:
        unittest.defaultTestLoader.loadTestsFromName(name).run(result)
    except SystemExit as exc:
        # unittest lets this out of a class or module fixture. Do not let it
        # end the whole run, perhaps with exit code 0.
        failures.append("EXIT: %s called sys.exit(%r)\n" % (name, exc.code))
    # The process cannot end before these threads do, so they count as part
    # of the test.
    for thread in threading.enumerate():
        if thread is not threading.main_thread() and not thread.daemon:
            thread.join()
    faulthandler.cancel_dump_traceback_later()
    skips = ["%s ... skipped %r" % skip for skip in result.skipped]
    failures += ["%s: %s\n%s" % (kind, test, trace)
                 for kind, found in (("ERROR", result.errors), ("FAIL", result.failures)) for test, trace in found]
    failures += ["UNEXPECTED SUCCESS: %s\n" % test for test in result.unexpectedSuccesses]
    if not (result.testsRun or skips or failures):
        failures.append("NOT RUN: %s\n" % name)
    return skips, failures


class FilteredTests(unittest.TestProgram):
    def runTests(self):
        # Older unittest versions print OK and exit 0 for an empty selection.
        if not self.test.countTestCases():
            print("No tests matched. Check the pattern or filter.", file=sys.stderr)
            sys.exit(5)
        super().runTests()


def main():
    # Let unittest handle filters and its other options, in one process.
    if sys.argv[1:] not in ([], ["-v"], ["--verbose"]):
        os.chdir(ROOT)
        FilteredTests(module=None, argv=[sys.argv[0], "discover", "-s", "tests", *sys.argv[1:]])

    start = time.perf_counter()
    verbose = bool(sys.argv[1:])
    os.environ.setdefault("BLUE_PENCIL_STRESS", "1" if verbose else "0")
    os.chdir(ROOT)
    loader = unittest.TestLoader()
    # This imports every test module, and an import can hang too.
    faulthandler.dump_traceback_later(TIMEOUT, exit=True)
    try:
        tests = list(flatten(loader.discover(TESTS)))
    except SystemExit as exc:
        raise RuntimeError("A test module called sys.exit(%r)" % exc.code) from exc
    faulthandler.cancel_dump_traceback_later()
    # The loader puts a stand-in test for a module that does not import or that
    # skips itself. It has no name to load, so count it here.
    failures = list(loader.errors)
    skipped = sum(type(test).__name__ == "ModuleSkipped" for test in tests)
    names = [test.id() for test in tests if type(test).__module__ != "unittest.loader"]
    names.sort(key=lambda name: not name.startswith(LONG_FIRST))
    alone = [name for name in names if name.startswith(ALONE)]
    # A module without tests, or a renamed ALONE class, would otherwise pass.
    found = {test.id().split(".")[-1 if type(test).__module__ == "unittest.loader" else 0] for test in tests}
    empty = sorted({path.stem for path in Path(TESTS).glob("test*.py")} - found)
    if not alone:
        empty.append(ALONE.rstrip("."))
    failures += ["NO TESTS: %s\n" % name for name in empty]

    def report(name, outcome):
        nonlocal skipped
        skips, failed = outcome
        skipped += len(skips)
        failures.extend(failed)
        if failed:
            print("FAILED " + name, flush=True)
        elif verbose:
            print("\n".join(skips) or name + " ... ok", flush=True)

    # Forking skips the imports. Only Linux forks safely.
    context = multiprocessing.get_context("fork" if sys.platform == "linux" else "spawn")
    with ProcessPoolExecutor(min(os.cpu_count() or 1, 61), context, start_worker) as pool:
        jobs = {pool.submit(run, name): name for name in names if name not in alone}
        try:
            for job in as_completed(jobs):
                report(jobs[job], job.result())
            # The other workers are idle now.
            for name in alone:
                report(name, pool.submit(run, name).result())
        except BrokenProcessPool:
            failures.append("A test process died, or a test took over %d seconds. See the traceback above." % TIMEOUT)

    for text in failures:
        print("=" * 70, text, sep="\n")
    print("Ran %d tests on Python %s in %.1f s: %d failed, %d skipped" % (
        len(names), sys.version.split()[0], time.perf_counter() - start, len(failures), skipped))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
