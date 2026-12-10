"""Go backend: checked fx3 -> the IR -> a Go module (ROADMAP E-33 Phase 5)."""

from __future__ import annotations

import os
from pathlib import Path

from ...ir import LowerError, Lowerer
from ..base import Backend, Output
from .emitter import GoEmitter, GoUnsupported

RUNTIME_DIR = Path(__file__).with_name("rt")
GO_VERSION = "1.22"


class GoBackend(Backend):
    name = "go"

    def emit(self, program, checker, stem: str, diags, project=None) -> Output:
        assert project is not None, "the driver always passes the project"
        mods = project.order
        modules, problems = [], []
        for m in mods:
            lw = Lowerer(m.checker, m.name if m is not project.entry else "", m.path)
            modules.append(lw.lower_program(m.program))
            problems += lw.problems
        out = Output()
        if problems:
            for p in problems:
                diags.error("FX1001", f"the Go backend can't build this yet: {p}", program.span)
            return out
        try:
            code = GoEmitter(modules, checker, os.path.basename(program.file)).emit()
        except (GoUnsupported, LowerError) as e:
            diags.error("FX1002", f"the Go backend can't build this yet: {e}", program.span,
                        "build it for python, or leave this feature out")
            return out
        out.files["main.go"] = code
        for f in sorted(RUNTIME_DIR.glob("*.go")):
            out.files[f.name] = f.read_text(encoding="utf-8")
        out.files["go.mod"] = f"module {_module_name(stem)}\n\ngo {GO_VERSION}\n"
        exe = _module_name(stem) + (".exe" if os.name == "nt" else "")
        out.entry_file = "main.go"
        out.build_command = ["go", "build", "-o", exe, "."]
        out.run_command = [os.path.join(".", exe)]
        return out


def _module_name(stem: str) -> str:
    """fx3app_<stem>: never the name of one of Go's own packages (maps, errors, ...)."""
    return "fx3app_" + ("".join(c if c.isalnum() else "_" for c in stem) or "main")
