"""Concurrency for the Go backend (a mixin of GoEmitter): spawn / await, group, channels, select,
atomic<T> and locked<T> (Syntax/concurrency.fx3)."""

from __future__ import annotations

from ... import fxtypes as T
from ...fxtypes import Ty
from ...ir import nodes as I
from .base import GoBase


class Tasks(GoBase):
    groups: list[str]

    def group_var(self) -> str:
        stack = getattr(self, "groups", None)
        return stack[-1] if stack else "nil"

    def inner_ty(self, t: Ty) -> Ty:
        return t.args[0] if t.args else T.VOID

    def ex_Spawn(self, e: I.Spawn) -> str:
        inner = self.inner_ty(e.ty)
        g = self.gt_void(inner)
        work = e.work
        pre: list[str] = []
        if isinstance(work, I.Call):
            # the arguments (and the object) are evaluated now, in the spawning code (concurrency.fx3 1)
            args = []
            for a in work.args:
                if a is None or isinstance(a, I.Lit):
                    args.append(a)
                    continue
                tmp = self.new_tmp("fxa")
                loc = I.Local(tmp, a.ty)
                self.names[id(loc)] = tmp
                pre.append(f"{tmp} := {self.x(a)}")
                args.append(I.Var(a.ty, loc))
            recv = work.recv
            if recv is not None and not isinstance(recv, (I.This, I.TypeRef)) and work.kind != "value":
                tmp = self.new_tmp("fxr")
                loc = I.Local(tmp, recv.ty)
                self.names[id(loc)] = tmp
                pre.append(f"{tmp} := {self.x(recv)}")
                recv = I.Var(recv.ty, loc)
            call = I.Call(work.ty, work.target, args, work.module, work.owner, recv, work.fails, work.kind, work.std)
            code = self.x(call)
        else:
            code = f"({self.x(work)})()"
        body = f"{code}; return struct{{}}{{}}" if inner.kind == "void" else f"return {code}"
        spawn = f"fxSpawn({self.group_var()}, func() {g} {{ {body} }})"
        if not pre:
            return spawn
        return f"func() *FxTask[{g}] {{ {'; '.join(pre)}; return {spawn} }}()"

    def ex_Await(self, e: I.Await) -> str:
        return f"{self.x(e.task)}.Await()"

    def st_Group(self, s: I.Group) -> None:
        g = self.new_tmp("fxg")
        limit = self.conv(s.limit, T.INT) if s.limit is not None else "0"
        self.line("{")
        self.ind += 1
        self.line(f"{g} := fxNewGroup({limit})")
        self.ind -= 1
        if not hasattr(self, "groups"):
            self.groups = []
        self.groups.append(g)
        self.closure_block(lambda: self.stmts(s.body.stmts), before=f"defer fxGroupWait({g})")
        self.groups.pop()
        self.line("}")

    def task_op(self, name: str, e: I.Intrinsic) -> str:
        if name in ("all", "any"):
            inner = self.inner_ty(e.ty)
            g = self.gt_void(inner)
            tasks = [self.x(t) for t in e.extra]
            ts = self.new_tmp("fxts")
            if name == "all":
                if inner.kind in ("tuple", "multi"):
                    value = f"{g}{{{', '.join(f'{ts}[{k}].Await()' for k in range(len(tasks)))}}}"
                    decl = f"{ts} := []*FxTask[{self.gt(inner.args[0])}]{{{', '.join(tasks)}}}" \
                        if len(set(inner.args)) == 1 else ""
                    if not decl:
                        value = f"{g}{{{', '.join(f'{t}.Await()' for t in tasks)}}}"
                        return f"fxSpawn(nil, func() {g} {{ return {value} }})"
                    return f"fxSpawn(nil, func() {g} {{ {decl}; return {value} }})"
                return f"fxSpawn(nil, func() {g} {{ fxAwaitAll({', '.join(tasks)}); return {self.zero(inner)} }})"
            decl = f"{ts} := []*FxTask[{g}]{{{', '.join(tasks)}}}"
            return (f"fxSpawn(nil, func() {g} {{ {decl}; ws := make([]fxWaiter, len({ts})); "
                    f"for i, t := range {ts} {{ ws[i] = t }}; return {ts}[fxFirstDone(ws...)].Await() }})")
        r = self.x(self.need(e.recv))
        if name == "cancel":
            return f"{r}.Cancel()"
        if name == "isDone":
            return f"{r}.IsDone()"
        raise self.unsupported(f"the task method {name}()")

    def chan_op(self, name: str, e: I.Intrinsic) -> str:
        if name == "make":
            cap = self.conv(e.args["capacity"], T.INT) if "capacity" in e.args else "0"
            return f"fxNewChan[{self.gt(e.ty.args[0])}]({cap})"
        r = self.x(self.need(e.recv))
        el = self.need(e.recv).ty.args[0]
        if name == "send":
            return f"{r}.Send({self.conv(e.args['value'], el)})"
        if name == "receive":
            return self.maybe_out(f"{r}.Receive()", e)
        if name == "close":
            return f"{r}.Close()"
        if name in ("isClosed", "closed"):
            return f"{r}.IsClosed()"
        raise self.unsupported(f"the channel method {name}()")

    def holder_code(self, h: I.Expr) -> str:
        return self.x(h)

    def ex_SharedGet(self, e: I.SharedGet) -> str:
        h = self.holder_code(e.holder)
        if e.holder.ty.kind == "locked":
            return f"{h}.v"
        return f"{h}.Get()"

    def st_SharedSet(self, s: I.SharedSet) -> None:
        h = self.holder_code(s.holder)
        inner = s.holder.ty.args[0]
        locked = s.holder.ty.kind == "locked"
        if s.op == "=":
            v = self.conv(s.value, inner)
            self.line(f"{h}.v = {v}" if locked else f"{h}.Set({v})")
            return
        tmp = self.new_tmp("fxx")
        loc = I.Local(tmp, inner)
        self.names[id(loc)] = tmp
        new = self.x(I.Binary(inner, s.op, I.Var(inner, loc), s.value))
        if locked:
            self.line(f"{h}.v = func({tmp} {self.gt(inner)}) {self.gt(inner)} {{ return {new} }}({h}.v)")
        else:
            self.line(f"{h}.Update(func({tmp} {self.gt(inner)}) {self.gt(inner)} {{ return {new} }})")

    def st_With(self, s: I.With) -> None:
        h = self.holder_code(s.holder)
        self.line("{")
        self.closure_block(lambda: self.stmts(s.body.stmts), before=f"{h}.mu.Lock(); defer {h}.mu.Unlock()")
        self.line("}")

    def st_Select(self, s: I.Select) -> None:
        self.line("{")
        self.ind += 1
        cases, got = [], {}
        has_default = any(c.kind == "default" for c in s.cases)
        real = [c for c in s.cases if c.kind != "default"]
        for k, c in enumerate(real):
            if c.kind == "recv":
                el = self.need(c.channel).ty.args[0]
                v = self.new_tmp("fxgot")
                got[k] = v
                self.line(f"var {v} FxMaybe[{self.gt(el)}]")
                cases.append(f"fxRecvCase({self.x(self.need(c.channel))}, {'true' if c.skip_closed else 'false'}, &{v})")
            elif c.kind == "send":
                el = self.need(c.channel).ty.args[0]
                cases.append(f"fxSendCase({self.x(self.need(c.channel))}, {self.conv(c.value, el)})")
            elif c.kind == "after":
                cases.append(f"fxAfterCase({self.conv(c.value, T.DURATION)})")
        self.line(f"switch fxSelect({'true' if has_default else 'false'}, {', '.join(cases)}) {{")
        for k, c in enumerate(real):
            self.line(f"case {k}:")
            if c.bind is not None and k in got:
                b = self.local(c.bind)
                val = f"{got[k]}" if c.bind.ty.kind == "maybe" else f"{got[k]}.V"
                self.line(f"\tvar {b} {self.gt(c.bind.ty)} = {val}")
                self.line(f"\t_ = {b}")
            self.block(c.body)
        for c in s.cases:
            if c.kind == "default":
                self.line("default:")
                self.block(c.body)
        self.line("}")
        self.ind -= 1
        self.line("}")
