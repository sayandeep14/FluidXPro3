"""Go names and literals for the Go backend."""

from __future__ import annotations

import json
import re
from pathlib import Path

GO_KEYWORDS = {
    "break", "case", "chan", "const", "continue", "default", "defer", "else", "fallthrough", "for", "func", "go",
    "goto", "if", "import", "interface", "map", "package", "range", "return", "select", "struct", "switch", "type",
    "var",
}
GO_PREDECLARED = {
    "any", "append", "bool", "byte", "cap", "clear", "close", "complex", "complex64", "complex128", "copy",
    "delete", "error", "false", "float32", "float64", "imag", "int", "int8", "int16", "int32", "int64", "iota",
    "len", "make", "max", "min", "new", "nil", "panic", "print", "println", "real", "recover", "rune", "string",
    "true", "uint", "uint8", "uint16", "uint32", "uint64", "uintptr", "comparable", "main", "init", "this",
    "strings", "fmt", "math", "os", "sort", "strconv", "sync", "time", "runtime",
}


def _runtime_imports() -> set[str]:
    """The packages the runtime files import: a package-level Go name can't be one of them (csv, time, ...)."""
    out: set[str] = set()
    for f in (Path(__file__).with_name("rt")).glob("*.go"):
        text = f.read_text(encoding="utf-8")
        for block in re.findall(r"import \(([^)]*)\)|import (\"[^\"]+\")", text):
            for path in re.findall(r'"([^"]+)"', " ".join(block)):
                out.add(path.rsplit("/", 1)[-1])
    return out


GO_PREDECLARED |= _runtime_imports()


def mangle(name: str) -> str:
    """An fx3 name as a Go name: keywords, predeclared names and the runtime's fx prefix get a `_`."""
    if name in GO_KEYWORDS or name in GO_PREDECLARED or name.lower().startswith("fx"):
        return name + "_"
    return name


def go_str(s: str) -> str:
    """A Go string literal (JSON's escapes are all valid Go escapes)."""
    return json.dumps(s, ensure_ascii=False)


def go_rune(c: str) -> str:
    """A char literal: FxChar, never a Go constant that folds into an int."""
    return f"FxChar({ord(c)})"


def go_float(v: float) -> str:
    if v != v:
        return "fxNaN()"
    if v in (float("inf"), float("-inf")):
        return "fxInf(1)" if v > 0 else "fxInf(-1)"
    r = repr(float(v))
    r = r if any(ch in r for ch in ".e") else r + ".0"
    return f"float64({r})"          # typed: Go must not fold 0.1 + 0.2 into exactly 0.3


_IMPLICIT = re.compile(r"^(currVal|index|prevVal|nextVal|key|acc)(_\d+)?$")


def implicit_name(local_name: str) -> str | None:
    """The implicit-function parameter a lowered local stands for (currVal_3 -> currVal), if any."""
    m = _IMPLICIT.match(local_name)
    return m.group(1) if m else None
