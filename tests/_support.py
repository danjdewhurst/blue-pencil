"""Shared helpers for the unit tests."""

import io
import os
import subprocess
import sys
from unittest import mock

import _paths  # noqa: F401
import bluepencil as bp


def sample_size(full):
    """Exercise the same cases at full scale in the release gate."""
    return max(1, full // 20) if os.environ.get("BLUE_PENCIL_STRESS") == "0" else full


def run_cli(*args, stdin=b""):
    """Run the argument parser with byte streams, without a new interpreter."""
    streams = [io.TextIOWrapper(io.BytesIO(data), encoding="cp1252", write_through=True)
               for data in (stdin, b"", b"")]
    streams[2].reconfigure(errors="backslashreplace")
    with mock.patch.multiple(sys, stdin=streams[0], stdout=streams[1], stderr=streams[2]):
        try:
            code = bp.main([str(arg) for arg in args])
        except SystemExit as exc:
            code = exc.code
        return subprocess.CompletedProcess(args, code, streams[1].buffer.getvalue(), streams[2].buffer.getvalue())
