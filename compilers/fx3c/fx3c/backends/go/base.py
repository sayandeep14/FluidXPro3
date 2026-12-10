"""What the Go emitter's parts share (stmts, exprs, intrinsics, tasks mix into GoEmitter).

The methods here are only declarations: the real ones are in the mixins and in emitter.py, which come first in
GoEmitter's method order. They let each part be type-checked on its own.
"""

from __future__ import annotations

from typing import Any, Optional
from collections.abc import Callable

from ...fxtypes import Ty
from ...ir import nodes as I


class GoBase:
    out: list[str]
    ind: int
    fn: Any
    cls: Optional[str]
    subst: dict[int, str]
    reads: set[int]
    names: dict[int, str]
    classes: dict[str, I.ClassDecl]
    enums: dict[str, I.EnumDecl]
    funcs: dict[tuple[str, str, str], I.Func]
    modules: list[I.Module]
    ck: Any

    def _todo(self) -> Any:
        raise NotImplementedError

    # output
    def line(self, text: str = "") -> None: self._todo()
    def directive(self, n: int) -> None: self._todo()
    def new_tmp(self, base: str = "fx") -> str: return self._todo()
    def unsupported(self, what: str) -> Exception: return self._todo()

    # types and names
    def gt(self, t: Optional[Ty]) -> str: return self._todo()
    def gt_void(self, t: Ty) -> str: return self._todo()
    def class_type(self, t: Ty) -> str: return self._todo()
    def zero(self, t: Ty) -> str: return self._todo()
    def local(self, loc: I.Local) -> str: return self._todo()
    def func_name(self, module: str, name: str) -> str: return self._todo()
    def global_name(self, module: str, name: str) -> str: return self._todo()
    def has_subs(self, name: str) -> bool: return self._todo()
    def is_payload_enum(self, name: str) -> bool: return self._todo()
    def all_fields(self, name: str) -> list[I.FieldDecl]: return self._todo()
    def ctor_params(self, name: str) -> list[tuple[str, Ty]]: return self._todo()

    # code
    def x(self, e: I.Expr) -> str: return self._todo()
    def conv(self, e: Optional[I.Expr], want: Optional[Ty]) -> str: return self._todo()
    def stmts(self, stmts: list[I.Stmt], func_body: bool = False) -> None: self._todo()
    def block(self, b: Optional[I.Block]) -> None: self._todo()
    def closure_block(self, body: Callable[[], None], before: str = "") -> None: self._todo()
    def func_body(self, ret: Ty, body: I.Block) -> None: self._todo()
    def func_lit(self, params: list, ret: Ty, body: I.Block, names: Optional[list[str]] = None) -> str:
        return self._todo()
    def maybe_out(self, code: str, e: I.Intrinsic) -> str: return self._todo()
    def maybe_int(self, e: Optional[I.Expr]) -> str: return self._todo()
    def task_op(self, name: str, e: I.Intrinsic) -> str: return self._todo()
    def chan_op(self, name: str, e: I.Intrinsic) -> str: return self._todo()

    @staticmethod
    def need(e: Optional[I.Expr]) -> I.Expr:
        """An expression the IR always has here (a method call's receiver)."""
        assert e is not None
        return e
