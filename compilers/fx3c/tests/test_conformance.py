"""The conformance suite (conformance/, tools/conformance.py) on the Python backend: the reference every
other backend must match (ROADMAP E-17, E-33 Phase 4)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from helpers import run_fx3

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import conformance  # noqa: E402

CASES = conformance.cases()


@pytest.mark.parametrize("case", CASES, ids=[c.name for c in CASES])
def test_python_conforms(case):
    result, _ = conformance.run_case(case, "python")
    assert result.status == "pass", result.detail


def test_the_suite_is_complete():
    assert len(CASES) >= 17
    for c in CASES:
        assert c.path.with_suffix(".out").exists(), f"{c.name} has no .out"


def test_failing_example_is_reported():
    src = 'function[<int>|<int>] @example(2 -> 5) double = Function(int x) => x * 2;\n'
    proc = run_fx3(src, ["--fx3-test"])
    assert proc.returncode == 1
    assert "FAIL" in proc.stdout and "expected 5, got 4" in proc.stdout
