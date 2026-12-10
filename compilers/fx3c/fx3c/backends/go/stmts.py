"""Statements for the Go backend (a mixin of GoEmitter).

Control codes: a try body, or a block with `defer`, runs as a Go closure `func() int`. Leaving it early returns
a code that the code after the closure acts on: 1 = return (the value is in fxRet), 2 + 2k = break loop k,
3 + 2k = continue loop k. Outside every closure the jump is an ordinary labelled break / continue / return.
"""

from __future__ import annotations

from typing import Optional

from ... import fxtypes as T
from ...ir import nodes as I
from .base import GoBase
from .names import mangle


class Statements(GoBase):
    # ------------------------------------------------------------------ blocks
    def stmts(self, stmts: list[I.Stmt], func_body: bool = False) -> None:
        for s in stmts:
            self.stmt(s)

    def stmt(self, s: I.Stmt) -> None:
        self.directive(s.line)
        m = getattr(self, "st_" + type(s).__name__, None)
        if m is None:
            raise self.unsupported(f"the statement {type(s).__name__}")
        m(s)

    def unsupported(self, what: str):
        from .emitter import GoUnsupported
        return GoUnsupported(f"{what} isn't supported by the Go backend yet")

    def block(self, b: Optional[I.Block]) -> None:
        """A nested block. One with `defer` runs as a closure, so the deferred code runs when the block ends."""
        if b is None:
            return
        if any(isinstance(s, I.Defer) for s in b.stmts):
            self.closure_block(lambda: self.stmts(b.stmts))
            return
        self.ind += 1
        self.stmts(b.stmts)
        self.ind -= 1

    def open_closure(self) -> None:
        self.fn.closures.append(set())

    def close_closure(self) -> set:
        return self.fn.closures.pop()

    def closure_block(self, body, before: str = "") -> None:
        """{ c := func() int { body; return 0 }(); dispatch(c) }"""
        c = self.new_tmp("fxc")
        self.ind += 1
        self.line(f"{c} := func() int {{")
        self.open_closure()
        self.ind += 1
        if before:
            self.line(before)
        body()
        self.line("return 0")
        self.ind -= 1
        codes = self.close_closure()
        self.line("}()")
        self.dispatch(c, codes)
        self.ind -= 1

    def dispatch(self, var: str, codes: set) -> None:
        if not codes:
            self.line(f"_ = {var}")
            return
        self.line(f"switch {var} {{")
        depth = len(self.fn.closures)
        for code in sorted(codes):
            self.line(f"case {code}:")
            self.ind += 1
            if code == 1:
                if depth:
                    self.fn.closures[-1].add(1)
                    self.line("return 1")
                elif self.fn.ret.kind == "void":
                    self.line("return")
                else:
                    self.line("return fxRet")
            else:
                k, kind = (code - 2) // 2, ("break" if code % 2 == 0 else "continue")
                loop = self.fn.loops[k] if k < len(self.fn.loops) else None
                loop = next((lp for lp in self.all_loops if lp.k == k), loop)
                if loop is not None and loop.depth == depth:
                    loop.used = True
                    self.line(f"{kind} L{k}")
                else:
                    self.fn.closures[-1].add(code)
                    self.line(f"return {code}")
            self.ind -= 1
        self.line("}")

    @property
    def all_loops(self):
        return getattr(self.fn, "_all", [])

    # ------------------------------------------------------------------ simple statements
    def st_Block(self, s: I.Block) -> None:
        self.line("{")
        self.block(s)
        self.line("}")

    def st_Let(self, s: I.Let) -> None:
        name = self.local(s.local)
        ty = self.gt(s.local.ty)
        if s.init is None:
            self.line(f"var {name} {ty}")
        else:
            self.line(f"var {name} {ty} = {self.conv(s.init, s.local.ty)}")
        if id(s.local) not in self.reads:
            self.line(f"_ = {name}")

    def st_Assign(self, s: I.Assign) -> None:
        t = s.target
        if isinstance(t, I.Intrinsic) and t.op == "map.getOr":      # m[k] on a map with @default
            mt = self.need(t.recv).ty
            self.line(f"{self.x(self.need(t.recv))}.Put({self.conv(t.args['key'], mt.args[0])}, {self.conv(s.value, mt.args[1])})")
            return
        if isinstance(t, I.Index):
            obj = self.x(t.obj)
            k = t.obj.ty.kind
            if k == "map":
                self.line(f"{obj}.Put({self.conv(t.index, t.obj.ty.args[0])}, {self.conv(s.value, t.obj.ty.args[1])})")
                return
            if T.is_seq(t.obj.ty):
                self.line(f"{obj}.Set({self.conv(t.index, T.INT)}, {self.conv(s.value, T.elem(t.obj.ty))})")
                return
            raise self.unsupported(f"assigning into a {k}")
        self.line(f"{self.x(t)} = {self.conv(s.value, t.ty)}")

    def st_ExprStmt(self, s: I.ExprStmt) -> None:
        code = self.x(s.expr)
        if s.expr.ty.kind == "void":
            self.line(code)
        else:
            self.line(f"_ = {code}")

    def st_Unpack(self, s: I.Unpack) -> None:
        v = self.new_tmp("fxu")
        vt = s.value.ty
        self.line(f"{v} := {self.x(s.value)}")
        if vt.kind in ("tuple", "multi"):
            for k, loc in enumerate(s.targets):
                if loc is not None:
                    self.line(f"var {self.local(loc)} {self.gt(loc.ty)} = {v}.{'ABCDE'[k]}")
                    self.line(f"_ = {self.local(loc)}")
            return
        n = len(s.targets)
        items = self.new_tmp("fxi")
        self.line(f"{items} := fxUnpack({v}, {n}, {'true' if s.rest is not None else 'false'})")
        for k, loc in enumerate(s.targets):
            if loc is not None:
                self.line(f"var {self.local(loc)} {self.gt(loc.ty)} = {items}[{k}]")
                self.line(f"_ = {self.local(loc)}")
        if s.rest is not None:
            self.line(f"var {self.local(s.rest)} {self.gt(s.rest.ty)} = fxListFrom(append({items}[:0:0], {items}[{n}:]...))")
            self.line(f"_ = {self.local(s.rest)}")

    def st_Return(self, s: I.Return) -> None:
        val = self.conv(s.value, self.fn.ret) if s.value is not None else ""
        if not self.fn.closures:
            self.line(f"return {val}".rstrip())
            return
        if s.value is not None:
            self.fn.needs_ret = True
            self.line(f"fxRet = {val}")
        self.fn.closures[-1].add(1)
        self.line("return 1")

    def st_Fail(self, s: I.Fail) -> None:
        self.line(f"panic({self.x(s.error)})")

    def st_Defer(self, s: I.Defer) -> None:
        self.line("defer func() {")
        saved = self.fn.closures
        self.fn.closures = []            # the deferred code can't jump out
        self.block(s.body)
        self.fn.closures = saved
        self.line("}()")

    # ------------------------------------------------------------------ if / loops
    def st_If(self, s: I.If) -> None:
        self.line(f"if {self.x(s.cond)} {{")
        self.block(s.then)
        e = s.else_
        while e is not None:
            if len(e.stmts) == 1 and isinstance(e.stmts[0], I.If) and not any(
                    isinstance(x, I.Defer) for x in e.stmts):
                inner = e.stmts[0]
                self.line(f"}} else if {self.x(inner.cond)} {{")
                self.block(inner.then)
                e = inner.else_
                continue
            self.line("} else {")
            self.block(e)
            break
        self.line("}")

    def new_loop(self, label: str):
        from .emitter import Loop
        k = self.fn.loop_count
        self.fn.loop_count += 1
        lp = Loop(k, label, len(self.fn.closures))
        if not hasattr(self.fn, "_all"):
            self.fn._all = []  # type: ignore[attr-defined]
        self.fn._all.append(lp)  # type: ignore[attr-defined]
        self.fn.loops.append(lp)
        return lp

    def loop(self, label: str, header: str, body: I.Block, prelude: list[str] = ()) -> None:  # type: ignore[assignment]
        lp = self.new_loop(label)
        pos = len(self.out)
        self.line(header)
        self.ind += 1
        for p in prelude:
            self.line(p)
        self.ind -= 1
        self.block(body)
        self.line("}")
        self.fn.loops.pop()
        if lp.used:
            self.out.insert(pos, "\t" * self.ind + f"L{lp.k}:")

    def st_While(self, s: I.While) -> None:
        if s.at_least_once:
            f = self.new_tmp("fxFirst")
            self.loop(s.label, f"for {f} := true; {f} || {self.x(s.cond)}; {f} = false {{", s.body)
        else:
            self.loop(s.label, f"for {self.x(s.cond)} {{", s.body)

    def st_Loop(self, s: I.Loop) -> None:
        self.loop(s.label, "for {", s.body)

    def st_ForRange(self, s: I.ForRange) -> None:
        var = self.local(s.var) if s.var is not None else self.new_tmp("fxi")
        vt = s.var.ty if s.var is not None else T.INT
        g = self.gt(vt)
        start, end = self.conv(s.start, vt), self.conv(s.end, vt)
        step = s.step
        lit = step.value if isinstance(step, I.Lit) and isinstance(step.value, int) else (1 if step is None else None)
        if isinstance(step, I.Unary) and step.op == "neg" and isinstance(step.operand, I.Lit):
            lit = -step.operand.value
        if lit is None or lit == 0:
            r = f"fxRangeOf(int64({start}), int64({end}), {'true' if s.inclusive else 'false'}, {self.conv(step, T.INT)})"
            v = self.new_tmp("fxv")
            self.loop(s.label, f"for _, {v} := range {r}.Values() {{", s.body, [f"{var} := {g}({v})", f"_ = {var}"])
            return
        e = self.new_tmp("fxEnd")
        op = ("<=" if s.inclusive else "<") if lit > 0 else (">=" if s.inclusive else ">")
        inc = f"{var}++" if lit == 1 else f"{var} += {lit}"
        if s.inclusive:   # i <= MaxInt64 would never end; overflow-safe: stop after the last value
            self.loop(s.label, f"for {var}, {e} := {g}({start}), {g}({end}); {var} {op} {e}; {inc} {{", s.body,
                      [f"_ = {var}"])
        else:
            self.loop(s.label, f"for {var}, {e} := {g}({start}), {g}({end}); {var} {op} {e}; {inc} {{", s.body,
                      [f"_ = {var}"])

    def st_ForEach(self, s: I.ForEach) -> None:
        it = self.x(s.iterable)
        vars_ = [self.local(v) if v is not None and id(v) in self.reads else "_" for v in s.vars]
        kind = s.kind
        ity = s.iterable.ty
        if kind == "map":
            k = vars_[0]
            idx = self.new_tmp("fxi")
            m = self.new_tmp("fxm")
            self.line(f"{m} := {it}")
            pre = [f"{vars_[1]} := {m}.Vals()[{idx}]"] if len(vars_) > 1 and vars_[1] != "_" else []
            if k == "_" and pre:
                self.loop(s.label, f"for {idx} := range {m}.Keys() {{", s.body, pre)
            elif pre:
                self.loop(s.label, f"for {idx}, {k} := range {m}.Keys() {{", s.body, pre)
            else:
                self.loop(s.label, f"for _, {k} := range {m}.Keys() {{", s.body)
            return
        if kind == "string":
            r = self.new_tmp("fxr")
            pre = [f"{vars_[0]} := FxChar({r})"] if vars_[0] != "_" else []
            self.loop(s.label, f"for _, {r} := range {it} {{", s.body, pre or [f"_ = {r}"])
            return
        if kind == "channel":
            v = vars_[0] if vars_[0] != "_" else self.new_tmp("fxv")
            ok = self.new_tmp("fxok")
            lbl = None
            self.loop(s.label, "for {", s.body, [f"{v}, {ok} := {it}.Recv()", f"if !{ok} {{ break }}", f"_ = {v}"])
            return lbl
        src = f"{it}.Items()" if kind in ("list", "set") else f"{it}.Values()"
        if len(vars_) == 1:
            self.loop(s.label, f"for _, {vars_[0]} := range {src} {{", s.body)
            return
        t = self.new_tmp("fxt")
        pre = [f"{n} := {t}.{'ABCDE'[k]}" for k, n in enumerate(vars_) if n != "_"]
        self.loop(s.label, f"for _, {t} := range {src} {{", s.body, pre or [f"_ = {t}"])
        _ = ity

    def st_CFor(self, s: I.CFor) -> None:
        self.line("{")
        self.ind += 1
        self.stmts(s.init)
        cond = self.x(s.cond) if s.cond is not None else ""
        post = ""
        if len(s.step) == 1 and isinstance(s.step[0], I.Assign) and not isinstance(s.step[0].target, I.Index):
            post = f"{self.x(s.step[0].target)} = {self.conv(s.step[0].value, s.step[0].target.ty)}"
        elif s.step:
            saved = self.out
            self.out = []
            ind = self.ind
            self.ind = 0
            self.stmts(s.step)
            body = "; ".join(x for x in self.out if not x.startswith("//line"))
            self.out, self.ind = saved, ind
            post = f"func() {{ {body} }}()"
        self.loop(s.label, f"for ; {cond}; {post} {{", s.body)
        self.ind -= 1
        self.line("}")

    def find_loop(self, label: str):
        for lp in reversed(self.fn.loops):
            if not label or lp.label == label:
                return lp
        raise self.unsupported("a break / continue outside a loop")

    def jump(self, label: str, kind: str) -> None:
        lp = self.find_loop(label)
        if lp.depth == len(self.fn.closures):
            lp.used = True
            self.line(f"{kind} L{lp.k}")
            return
        code = 2 + 2 * lp.k + (0 if kind == "break" else 1)
        self.fn.closures[-1].add(code)
        self.line(f"return {code}")

    def st_Break(self, s: I.Break) -> None:
        self.jump(s.label, "break")

    def st_Continue(self, s: I.Continue) -> None:
        self.jump(s.label, "continue")

    # ------------------------------------------------------------------ switch
    def st_Match(self, s: I.Match) -> None:
        first = True
        default = None
        for arm in s.arms:
            if arm.pattern is None and arm.guard is None:
                default = arm
                continue
            parts = []
            if arm.pattern is not None:
                parts.append(self.x(arm.pattern))
            if arm.guard is not None:
                parts.append(self.x(arm.guard))
            cond = " && ".join(f"({p})" for p in parts) if len(parts) > 1 else parts[0]
            self.line(f"{'if' if first else '} else if'} {cond} {{")
            self.block(arm.body)
            first = False
        if default is not None:
            if first:
                self.line("{")
            else:
                self.line("} else {")
            self.block(default.body)
        if not first or default is not None:
            self.line("}")

    # ------------------------------------------------------------------ failures
    def catch_type(self, name: str) -> str:
        if name == "Error":
            return "Error_I"
        return self.class_type(T.class_ty(name))

    def st_Try(self, s: I.Try) -> None:
        if s.finally_ is not None:
            def inner():
                self.line("defer func() {")
                saved = self.fn.closures
                self.fn.closures = []
                self.block(s.finally_)
                self.fn.closures = saved
                self.line("}()")
                self.try_catch(s)
            self.line("{")
            self.closure_block(inner)
            self.line("}")
            return
        self.try_catch(s)

    def try_catch(self, s: I.Try) -> None:
        if not s.catches:
            self.line("{")
            self.block(s.body)
            self.line("}")
            return
        c, e = self.new_tmp("fxc"), self.new_tmp("fxe")
        self.line(f"{c}, {e} := fxTry(func() int {{")
        self.open_closure()
        self.ind += 1
        self.stmts(s.body.stmts)
        self.line("return 0")
        self.ind -= 1
        codes = self.close_closure()
        self.line("})")
        self.line(f"if {e} != nil {{")
        self.ind += 1
        for k, cat in enumerate(s.catches):
            var = self.local(cat.var) if cat.var is not None and id(cat.var) in self.reads else "_"
            kw = "if" if k == 0 else "} else if"
            self.line(f"{kw} {var}, ok := {e}.({self.catch_type(cat.error)}); ok {{")
            self.block(cat.body)
        self.line("} else {")
        self.line(f"\tpanic({e})")
        self.line("}")
        self.ind -= 1
        self.line("}")
        self.dispatch(c, codes)
        _ = mangle
