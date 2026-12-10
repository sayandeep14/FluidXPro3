"""The conformance suite: every backend must give exactly the same results (ROADMAP E-17, E-33 Phase 4).

    python tools/conformance.py                      all cases, Python
    python tools/conformance.py --target all         every target (one without a backend yet is skipped)
    python tools/conformance.py -k numbers --target go
    python tools/conformance.py --list

A case is conformance/<area>/<name>.fx3 with:
    <name>.out     the exact stdout
    <name>.json    optional: {"exit": 101, "stderr": ["lines it must contain"], "mode": "test", "args": [...],
                   "pending": {"go": "why"}} (default: exit 0, stderr not checked, run the program normally)

A target listed in "pending" doesn't support the case yet, for the reason given: it is reported as pending
(not a failure). When it starts passing, the runner says so, so the entry gets removed.

Expected outputs are written from the spec (Syntax/targets.fx3 section 2), not copied from one backend's output,
so a difference means a bug in the backend. `--update` rewrites .out files from a target's output: only for new
cases, after checking the output by hand.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "conformance"
sys.path.insert(0, str(ROOT / "compilers" / "fx3c"))

from fx3c.backends import BACKENDS, TARGETS  # noqa: E402
from fx3c.driver import compile_source, write_output  # noqa: E402


@dataclass
class Case:
    path: Path
    expect_out: str
    exit: int = 0
    stderr: list[str] = field(default_factory=list)
    mode: str = "run"                 # run | test (--fx3-test)
    args: list[str] = field(default_factory=list)
    pending: dict[str, str] = field(default_factory=dict)     # target -> why it can't pass yet

    @property
    def name(self) -> str:
        return f"{self.path.parent.name}/{self.path.stem}"


@dataclass
class Result:
    case: Case
    target: str
    status: str                       # pass | fail | skip | pending
    detail: str = ""


def cases(pattern: str = "") -> list[Case]:
    out = []
    for p in sorted(SUITE.glob("*/*.fx3")):
        meta_path = p.with_suffix(".json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        out_path = p.with_suffix(".out")
        c = Case(p, out_path.read_text(encoding="utf-8") if out_path.exists() else "", meta.get("exit", 0),
                 list(meta.get("stderr", [])), meta.get("mode", "run"), list(meta.get("args", [])),
                 dict(meta.get("pending", {})))
        if pattern in c.name:
            out.append(c)
    return out


def run_case(case: Case, target: str, timeout: float = 120.0) -> tuple[Result, str]:
    """(result, actual stdout)."""
    if target not in BACKENDS:
        return Result(case, target, "skip", f"no {target} backend yet"), ""
    res = compile_source(case.path.read_text(encoding="utf-8"), case.path.name, target=target)
    if not res.ok or res.output is None:
        return Result(case, target, "fail", "doesn't compile:\n" + res.report()), ""
    with tempfile.TemporaryDirectory(prefix="fx3conf-") as tmp:
        write_output(res.output, Path(tmp))
        cmd = list(res.output.run_command) or [sys.executable, res.output.entry_file]
        if cmd and cmd[0] in ("python", "python3"):
            cmd[0] = sys.executable
        elif cmd and cmd[0].startswith("."):     # a built program: absolute (Windows ignores cwd for this)
            cmd[0] = str(Path(tmp) / cmd[0])
        cmd += (["--fx3-test"] if case.mode == "test" else []) + case.args
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1", "GOTOOLCHAIN": "local"}
        if res.output.build_command:
            try:
                built = subprocess.run(res.output.build_command, cwd=tmp, capture_output=True, text=True,
                                       encoding="utf-8", timeout=timeout, env=env)
            except FileNotFoundError:
                return Result(case, target, "skip", f"{res.output.build_command[0]} isn't installed"), ""
            except subprocess.TimeoutExpired:
                return Result(case, target, "fail", f"the build timed out after {timeout:.0f}s"), ""
            if built.returncode != 0:
                return Result(case, target, "fail", "doesn't build:\n" + (built.stdout + built.stderr)[-4000:]), ""
        try:
            proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, encoding="utf-8",
                                  timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            return Result(case, target, "fail", f"timed out after {timeout:.0f}s"), ""
    problems = []
    if proc.stdout != case.expect_out:
        problems.append("stdout differs:\n" + _diff(case.expect_out, proc.stdout))
    if proc.returncode != case.exit:
        problems.append(f"exit code {proc.returncode}, expected {case.exit}")
    for line in case.stderr:
        if line not in proc.stderr:
            problems.append(f"stderr doesn't contain {line!r}")
    if problems and proc.stderr.strip() and not case.stderr:
        problems.append("stderr:\n" + proc.stderr.strip()[-2000:])
    return Result(case, target, "fail" if problems else "pass", "\n".join(problems)), proc.stdout


def _diff(expected: str, actual: str) -> str:
    import difflib
    lines = difflib.unified_diff(expected.splitlines(), actual.splitlines(), "expected", "actual", lineterm="")
    return "\n".join(list(lines)[:60])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="conformance", description="Run the conformance suite for a target.")
    p.add_argument("--target", default="python", help=f"one of {', '.join(TARGETS)}, or all")
    p.add_argument("-k", default="", help="only cases whose name contains this")
    p.add_argument("--list", action="store_true", help="list the cases")
    p.add_argument("--update", action="store_true", help="write the actual output to .out (check it first!)")
    args = p.parse_args(argv)
    selected = cases(args.k)
    if args.list:
        for c in selected:
            print(c.name)
        return 0
    targets = list(TARGETS) if args.target == "all" else [args.target]
    failed = 0
    for target in targets:
        counts = {"pass": 0, "fail": 0, "skip": 0, "pending": 0}
        for c in selected:
            r, actual = run_case(c, target)
            if target in c.pending:
                if r.status == "pass":
                    print(f"NOTE  {target:6} {c.name} passes now: remove \"{target}\" from its \"pending\"")
                elif r.status == "fail":
                    r.status = "pending"
            counts[r.status] += 1
            if r.status == "fail":
                failed += 1
                print(f"FAIL  {target:6} {c.name}\n" + "\n".join("      " + x for x in r.detail.splitlines()))
                if args.update and actual:
                    c.path.with_suffix(".out").write_text(actual, encoding="utf-8")
                    print(f"      (updated {c.path.with_suffix('.out').relative_to(ROOT)})")
        if counts["skip"] == len(selected) and selected:
            print(f"{target:6} skipped: no {target} backend yet")
        else:
            print(f"{target:6} {counts['pass']} passed, {counts['fail']} failed"
                  + (f", {counts['pending']} pending" if counts["pending"] else "")
                  + (f", {counts['skip']} skipped" if counts["skip"] else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
