"""Expressions for the Go backend (a mixin of GoEmitter)."""

from __future__ import annotations

import re
from typing import Optional

from ... import fxtypes as T
from ...fxtypes import Ty
from ...ir import nodes as I
from .base import GoBase
from .names import go_float, go_rune, go_str, mangle

_NATIVE_EQ = {"int", "i8", "i16", "i32", "u8", "u16", "u32", "u64", "float", "f32", "string", "char", "bool",
              "duration"}
_INT_KIND = {"int": "int", "i8": "i8", "i16": "i16", "i32": "i32", "u8": "u8", "u16": "u16", "u32": "u32",
             "u64": "u64"}
_ARITH = {"add": "+", "sub": "-", "mul": "*", "floordiv": "~/", "mod": "%", "pow": "**"}
_CMP = {"eq": "==", "ne": "!=", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}


class Expressions(GoBase):
    # ------------------------------------------------------------------ entry points
    def x(self, e: I.Expr) -> str:
        m = getattr(self, "ex_" + type(e).__name__, None)
        if m is None:
            raise self.unsupported(f"the expression {type(e).__name__}")
        return m(e)

    def conv(self, e: Optional[I.Expr], want: Optional[Ty]) -> str:
        """e's value in a slot of type `want`: wraps maybe values, widens ints to floats, types literals."""
        if e is None:
            return self.zero(want) if want is not None else "nil"
        if isinstance(e, I.New) and want is not None and want.kind == "class" and want.args \
                and want.name == e.cls and not self.concrete(e.ty):
            return self.ex_New(e, want)
        have = e.ty
        if want is None or want.kind in ("unknown",):
            return self.x(e)
        if want.kind in ("atomic", "locked") and have.kind != want.kind:
            inner = want.args[0]
            return f"fxNew{want.kind.capitalize()}[{self.gt(inner)}]({self.conv(e, inner)})"
        if want.kind == "maybe":
            inner = want.args[0]
            if isinstance(e, I.Lit) and e.value is None or have.kind == "none":
                return f"{self.gt(want)}{{}}"
            if have.kind == "maybe":
                if have != want and have.args[0].kind != inner.kind:
                    v = self.new_tmp("fxm")
                    return (f"fxSafe({self.x(e)}, func({v} {self.gt(have.args[0])}) {self.gt(inner)} "
                            f"{{ return {self.conv(I.Var(have.args[0], I.Local(v, have.args[0])), inner)} }})")
                return self.x(e)
            return f"fxSome[{self.gt(inner)}]({self.conv(e, inner)})"
        if want.kind in ("any", "typevar") or (want.kind == "list" and False):
            if isinstance(e, I.Lit):
                return self.typed_lit(e)
            if have.kind == "void":
                return self.x(e)
            return self.x(e)
        if T.is_float(want) and T.is_int(have):
            if isinstance(e, I.Lit) and isinstance(e.value, int):
                return go_float(float(e.value))
            return f"{self.gt(want)}({self.x(e)})"
        if want.kind == "string" and have.kind == "char":
            return f"string(rune({self.x(e)}))"
        if T.is_int(want) and T.is_int(have) and want.kind != have.kind and not isinstance(e, I.Lit):
            return f"{self.gt(want)}({self.x(e)})"
        if want.kind == "duration" and have.kind != "duration":
            return f"FxDuration({self.x(e)})"
        if isinstance(e, I.Lit) and e.value is None and want.kind not in ("maybe",):
            return self.zero(want) if want.kind != "class" else "nil"
        return self.x(e)

    def typed_lit(self, e: I.Lit) -> str:
        v = e.value
        if v is None:
            return "nil"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, int) and e.ty.kind != "duration":
            return f"{self.gt(e.ty) if T.is_int(e.ty) else 'int64'}({v})"
        if isinstance(v, float) and e.ty.kind != "duration":
            return go_float(v)
        return self.x(e)

    # ------------------------------------------------------------------ atoms
    def ex_Lit(self, e: I.Lit) -> str:
        v, k = e.value, e.ty.kind
        if v is None:
            if k == "maybe":
                return f"{self.gt(e.ty)}{{}}"
            return "nil"
        if k == "duration":
            return f"FxDuration({go_float(float(v))})"
        if isinstance(v, bool):
            return "true" if v else "false"
        if k == "char":
            return go_rune(v)
        if isinstance(v, str):
            return go_str(v)
        if isinstance(v, float) or T.is_float(e.ty):
            return go_float(float(v))
        return str(v)

    def ex_Var(self, e: I.Var) -> str:
        return self.local(e.local)

    def ex_GlobalRef(self, e: I.GlobalRef) -> str:
        return self.global_name(e.module, e.name)

    def ex_FuncRef(self, e: I.FuncRef) -> str:
        if e.owner:
            return f"{e.owner}_{e.name}"
        return self.func_name(e.module, e.name)

    def ex_TypeRef(self, e: I.TypeRef) -> str:
        return e.name

    def this_code(self) -> str:
        if self.cls is not None and self.cls in self.classes and self.has_subs(self.cls):
            return f"this.fxSelf.({self.cls}_I)"
        return "this"

    def ex_This(self, e: I.This) -> str:
        return self.this_code()

    def field_of(self, obj: I.Expr, name: str, owner: str = "") -> str:
        f = mangle(name)
        if isinstance(obj, I.This):
            return f"this.{f}"
        code = self.x(obj)
        t = obj.ty
        if t.kind == "class" and t.name in self.classes and self.has_subs(t.name):
            own = owner if owner and owner in self.classes and "builtin" not in self.classes[owner].flags \
                else t.name
            return f"{code}.fx{own}().{f}"
        if t.kind == "class" and t.name in STD_FIELD_CLASSES:
            return f"{code}.{f}"
        return f"{code}.{f}"

    def ex_Field(self, e: I.Field) -> str:
        return self.field_of(e.obj, e.name, e.owner)

    def ex_StaticField(self, e: I.StaticField) -> str:
        return f"{e.cls}_{e.name}"

    def ex_Index(self, e: I.Index) -> str:
        t = e.obj.ty
        obj = self.x(e.obj)
        if T.is_seq(t):
            return f"{obj}.At({self.conv(e.index, T.INT)})"
        if t.kind == "map":
            return f"{obj}.Get({self.conv(e.index, t.args[0])})"
        if t.kind == "string":
            return f"fxStrAt({obj}, {self.conv(e.index, T.INT)})"
        if t.kind in ("tuple", "multi") and isinstance(e.index, I.Lit):
            return f"{obj}.{'ABCDE'[e.index.value]}"
        raise self.unsupported(f"indexing a {t}")

    def maybe_int(self, e: Optional[I.Expr]) -> str:
        if e is None:
            return "FxMaybe[int64]{}"
        return f"fxSome[int64]({self.conv(e, T.INT)})"

    def ex_Slice(self, e: I.Slice) -> str:
        args = (f"{self.maybe_int(e.start)}, {self.maybe_int(e.end)}, {'true' if e.inclusive else 'false'}, "
                f"{self.conv(e.step, T.INT) if e.step is not None else '1'}")
        if e.obj.ty.kind == "string":
            return f"fx_string_slice({self.x(e.obj)}, {args})"
        return f"fx_seq_slice({self.x(e.obj)}, {args})"

    # ------------------------------------------------------------------ operators
    def ex_Unary(self, e: I.Unary) -> str:
        v = self.x(e.operand)
        if e.op == "not":
            return f"(!{v})"
        if e.op == "bitnot":
            return f"(^{v})"
        if T.is_int(e.ty):
            if isinstance(e.operand, I.Lit):
                return f"(-{v})"
            if e.ty.kind == "int":
                return f"fxNeg({v})"
            return f"fxArith(\"-\", {self.gt(e.ty)}(0), {v}, \"{e.ty.kind}\")"
        return f"(-{v})"

    def ex_Binary(self, e: I.Binary) -> str:
        op, lt, rt, t = e.op, e.left.ty, e.right.ty, e.ty
        if op in ("union", "intersect", "difference", "symdiff"):
            return f"fx_set_{op}({self.x(e.left)}, {self.x(e.right)})"
        if op == "concat":
            if t.kind == "string":
                return f"({self.conv(e.left, T.STRING)} + {self.conv(e.right, T.STRING)})"
            return f"fx_seq_concat({self.x(e.left)}, {self.x(e.right)})"
        if op == "repeat":
            if lt.kind == "string":
                return f"fx_string_repeat({self.x(e.left)}, {self.conv(e.right, T.INT)})"
            return f"fx_seq_repeat({self.x(e.left)}, {self.conv(e.right, T.INT)})"
        if t.kind == "duration" or (lt.kind == "duration" and op == "div"):
            sym = {"add": "+", "sub": "-", "mul": "*", "div": "/"}.get(op, "+")
            if lt.kind == "duration" and rt.kind == "duration" and op == "div":
                return f"(float64({self.x(e.left)}) / float64({self.x(e.right)}))"
            return f"({self.conv(e.left, T.DURATION)} {sym} {self.conv(e.right, T.DURATION)})"
        if op == "div":
            if T.is_int(lt) and T.is_int(rt):
                return f"fxDivInt(int64({self.x(e.left)}), int64({self.x(e.right)}))"
            return f"fxDivFloat({self.conv(e.left, T.FLOAT)}, {self.conv(e.right, T.FLOAT)})"
        if op in ("bitand", "bitor", "bitxor", "shl", "shr"):
            sym = {"bitand": "&", "bitor": "|", "bitxor": "^", "shl": "<<", "shr": ">>"}[op]
            return f"({self.conv(e.left, t)} {sym} {self.conv(e.right, t)})"
        if T.is_int(t):
            a, b = self.conv(e.left, t), self.conv(e.right, t)
            if t.kind == "int":
                fn = {"add": "fxAdd", "sub": "fxSub", "mul": "fxMul", "floordiv": "fxFloorDiv", "mod": "fxMod",
                      "pow": "fxPowInt"}.get(op)
                if fn is None:
                    raise self.unsupported(f"the operator {op} on ints")
                return f"{fn}({a}, {b})"
            return f"fxArith(\"{_ARITH[op]}\", {self.gt(t)}({a}), {self.gt(t)}({b}), \"{_INT_KIND[t.kind]}\")"
        if T.is_float(t):
            a, b = self.conv(e.left, t), self.conv(e.right, t)
            if op == "floordiv":
                return f"fxFloorDivFloat({a}, {b})"
            if op == "mod":
                return f"fxModFloat({a}, {b})"
            if op == "pow":
                return f"fxPow({a}, {b})"
            return f"({a} {_ARITH[op]} {b})"
        if t.kind in ("typevar", "any"):          # a generic number: worked out at run time
            return f"fxArithAny({go_str(_ARITH.get(op, op))}, {self.x(e.left)}, {self.x(e.right)})"
        raise self.unsupported(f"the operator {op} on {lt} and {rt}")

    def ex_Compare(self, e: I.Compare) -> str:
        op, left, right = e.op, e.left, e.right
        if op in ("in", "notin"):
            code = self.contains(right, left)
            return code if op == "in" else f"(!{code})"
        if op == "same":
            return f"({self.x(left)} == {self.x(right)})"
        if op in ("eq", "ne"):
            for a, b in ((left, right), (right, left)):
                if isinstance(b, I.Lit) and b.value is None and a.ty.kind == "maybe":
                    return f"({'!' if op == 'eq' else ''}{self.x(a)}.Ok)"
        lk, rk = left.ty.kind, right.ty.kind
        if lk in _NATIVE_EQ and rk in _NATIVE_EQ or self.plain_enum(left.ty) and self.plain_enum(right.ty):
            if T.is_numeric(left.ty) and T.is_numeric(right.ty) and (T.is_float(left.ty) or T.is_float(right.ty)):
                a, b = self.conv(left, T.FLOAT), self.conv(right, T.FLOAT)
            elif T.is_int(left.ty) and T.is_int(right.ty) and lk != rk:
                a, b = f"int64({self.x(left)})", f"int64({self.x(right)})"
            else:
                a, b = self.x(left), self.x(right)
            return f"({a} {_CMP[op]} {b})"
        if op in ("eq", "ne"):
            code = f"fxEq({self.conv(left, T.ANY)}, {self.conv(right, T.ANY)})"
            return code if op == "eq" else f"(!{code})"
        return f"(fxCmp({self.conv(left, T.ANY)}, {self.conv(right, T.ANY)}) {_CMP[op]} 0)"

    def plain_enum(self, t: Ty) -> bool:
        return t.kind == "class" and t.name in self.enums and not self.is_payload_enum(t.name)

    def contains(self, coll: I.Expr, item: I.Expr) -> str:
        t = coll.ty
        if isinstance(coll, I.Range):
            return f"{self.x(coll)}.Contains({self.conv(item, T.INT)})"
        if T.is_seq(t):
            return f"fx_seq_contains({self.x(coll)}, {self.conv(item, T.elem(t))})"
        if t.kind == "set":
            return f"{self.x(coll)}.Has({self.conv(item, T.elem(t))})"
        if t.kind == "map":
            return f"{self.x(coll)}.Has({self.conv(item, t.args[0])})"
        if t.kind == "string":
            return f"fx_string_contains({self.x(coll)}, {self.conv(item, T.STRING)})"
        if t.kind == "range":
            return f"{self.x(coll)}.Contains({self.conv(item, T.INT)})"
        raise self.unsupported(f"`in` on a {t}")

    def ex_Logical(self, e: I.Logical) -> str:
        return f"({self.x(e.left)} {'&&' if e.op == 'and' else '||'} {self.x(e.right)})"

    def simple(self, e: I.Expr) -> bool:
        return isinstance(e, (I.Lit, I.Var, I.GlobalRef, I.This)) or (
            isinstance(e, I.Field) and self.simple(e.obj))

    def ex_Cond(self, e: I.Cond) -> str:
        g = self.gt(e.ty)
        if self.simple(e.then) and self.simple(e.else_):
            return f"fxIf[{g}]({self.x(e.cond)}, {self.conv(e.then, e.ty)}, {self.conv(e.else_, e.ty)})"
        return (f"func() {g} {{ if {self.x(e.cond)} {{ return {self.conv(e.then, e.ty)} }}; "
                f"return {self.conv(e.else_, e.ty)} }}()")

    def ex_Range(self, e: I.Range) -> str:
        step = self.conv(e.step, T.INT) if e.step is not None else "1"
        return (f"fxRangeOf({self.conv(e.start, T.INT)}, {self.conv(e.end, T.INT)}, "
                f"{'true' if e.inclusive else 'false'}, {step})")

    def ex_Copy(self, e: I.Copy) -> str:
        return f"fxCopy({self.x(e.value)})"

    def ex_Unwrap(self, e: I.Unwrap) -> str:
        if e.value.ty.kind != "maybe":
            return self.x(e.value)
        return f"{self.x(e.value)}.V"

    def ex_Coalesce(self, e: I.Coalesce) -> str:
        v = self.x(e.value)
        if e.value.ty.kind == "result":
            return f"{v}.Or({self.conv(e.default, e.ty)})"
        if e.value.ty.kind != "maybe":
            return v
        if e.ty.kind == "maybe":
            return f"fxMaybeOr({v}, func() {self.gt(e.ty)} {{ return {self.conv(e.default, e.ty)} }})"
        if self.simple(e.default):
            return f"{v}.Or({self.conv(e.default, e.ty)})"
        return f"{v}.OrElse(func() {self.gt(e.ty)} {{ return {self.conv(e.default, e.ty)} }})"

    def ex_SafeField(self, e: I.SafeField) -> str:
        inner = e.obj.ty.args[0] if e.obj.ty.kind == "maybe" else e.obj.ty
        v = self.new_tmp("fxo")
        loc = I.Local(v, inner)
        self.names[id(loc)] = v
        access = self.field_of(I.Var(inner, loc), e.name)
        field_ty = e.ty.args[0] if e.ty.kind == "maybe" else e.ty
        ci = self.classes.get(inner.name)
        fd = next((f for f in self.all_fields(inner.name) if f.name == e.name), None) if ci is not None else None
        if fd is not None and fd.ty.kind == "maybe":
            return f"fxSafeFlat({self.x(e.obj)}, func({v} {self.gt(inner)}) {self.gt(e.ty)} {{ return {access} }})"
        return f"fxSafe({self.x(e.obj)}, func({v} {self.gt(inner)}) {self.gt(field_ty)} {{ return {access} }})"

    # ------------------------------------------------------------------ making values
    def ex_ListMake(self, e: I.ListMake) -> str:
        el = T.elem(e.ty)
        return f"fxListOf[{self.gt(el)}]({', '.join(self.conv(i, el) for i in e.items)})"

    def ex_SetMake(self, e: I.SetMake) -> str:
        el = T.elem(e.ty)
        code = f"fxSetOf[{self.gt(el)}]({', '.join(self.conv(i, el) for i in e.items)})"
        return f"fxUnorderedSet({code})" if e.unordered else code

    def ex_MapMake(self, e: I.MapMake) -> str:
        kt, vt = e.ty.args[0], e.ty.args[1]
        ks = ", ".join(self.conv(k, kt) for k, _ in e.items)
        vs = ", ".join(self.conv(v, vt) for _, v in e.items)
        return f"fxMapOf([]{self.gt(kt)}{{{ks}}}, []{self.gt(vt)}{{{vs}}})"

    def ex_TupleMake(self, e: I.TupleMake) -> str:
        return f"{self.gt(e.ty)}{{{', '.join(self.conv(i, t) for i, t in zip(e.items, e.ty.args))}}}"

    def ex_Format(self, e: I.Format) -> str:
        parts = []
        for value, text, spec in e.parts:
            if value is None:
                if text:
                    parts.append(go_str(text))
                continue
            if text:                       # f"{name=}": the expression's text, then =
                parts.append(go_str(text if text.endswith("=") else text + "="))
            parts.append(self.fmt_value(value, spec))
        return "(" + " + ".join(parts or ['""']) + ")"

    def fmt_value(self, v: I.Expr, spec: str) -> str:
        if not spec:
            if v.ty.kind == "string":
                return self.x(v)
            return f"fxShow({self.conv(v, T.ANY)})"
        if spec == "%":
            return f"fxPercent({self.conv(v, T.FLOAT)})"
        if re.fullmatch(r"[<>^=]?\+?0?\d*,?\.\d+", spec) and not T.is_int(v.ty):
            spec += "f"
        return f"fxFmt({self.conv(v, T.ANY)}, {go_str(spec)})"

    # ---- generics: binding type variables
    def concrete(self, t: Ty) -> bool:
        return t.kind != "typevar" and all(self.concrete(a) for a in t.args)

    def bind(self, pattern: Ty, actual: Optional[Ty], m: dict) -> None:
        if actual is None or actual.kind in ("unknown", "none", "any"):
            return
        if pattern.kind == "typevar":
            if pattern.name not in m and actual.kind != "typevar":
                m[pattern.name] = actual
            return
        if actual.kind == "maybe" and pattern.kind != "maybe":
            return
        for p, a in zip(pattern.args, actual.args):
            self.bind(p, a, m)

    def subst_ty(self, t: Ty, m: dict) -> Ty:
        if t.kind == "typevar":
            return m.get(t.name, t)
        if not t.args:
            return t
        return Ty(t.kind, tuple(self.subst_ty(a, m) for a in t.args), t.name, t.strict)

    def ex_New(self, e: I.New, want: Optional[Ty] = None) -> str:
        name = e.cls
        c = self.classes.get(name)
        cty = want if want is not None else e.ty
        tnames = [tp[0] if isinstance(tp, (tuple, list)) else str(tp) for tp in (c.type_params if c else [])]
        m = dict(zip(tnames, cty.args))
        targs = f"[{', '.join(self.gt(a) for a in cty.args)}]" if cty.args else ""
        if c is not None and c.ctors:
            ctor = next((f for f in c.ctors if f.name == e.ctor), c.ctors[0])
            suffix = "" if len(c.ctors) == 1 else f"_{ctor.name}"
            args = self.call_args(e.args, ctor.params, ctor.defaults, m)
            return f"fxNew_{name}{suffix}{targs}({args})"
        params = self.ctor_params(name)
        defaults = {f.name: f.default for f in self.all_fields(name) if f.default is not None}
        vals = []
        for (pname, pty), a in zip(params, list(e.args) + [None] * (len(params) - len(e.args))):
            pty = self.subst_ty(pty, m)
            if a is None:
                d = defaults.get(pname)
                vals.append(self.conv(d, pty) if d is not None else self.zero(pty))
            else:
                vals.append(self.conv(a, pty))
        return f"fxNew_{name}{targs}({', '.join(vals)})"

    def ex_VariantMake(self, e: I.VariantMake) -> str:
        if not self.is_payload_enum(e.enum):
            return f"{e.enum}_{e.variant}"
        en = self.enums[e.enum]
        v = next(x for x in en.variants if x.name == e.variant)
        args = ", ".join(self.conv(a, t) for a, (_, t) in zip(e.args, v.fields))
        return f"{e.enum}_{e.variant}_new({args})"

    def ex_VariantTest(self, e: I.VariantTest) -> str:
        val = self.x(e.value)
        if not self.is_payload_enum(e.enum):
            return f"({val} == {e.enum}_{e.variant})"
        en = self.enums[e.enum]
        v = next(x for x in en.variants if x.name == e.variant)
        for loc, k in e.binds:
            self.subst[id(loc)] = f"{val}.{v.name}_{v.fields[k][0]}"
        return f"({val}.tag == {v.index})"

    # ------------------------------------------------------------------ functions
    def ex_Lambda(self, e: I.Lambda) -> str:
        ret = e.ty.args[1] if e.ty.kind == "func" and len(e.ty.args) == 2 else T.VOID
        return self.func_lit(e.params, ret, e.body)

    def func_lit(self, params: list, ret: Ty, body: I.Block, names: Optional[list[str]] = None) -> str:
        """A Go func literal. `names` overrides parameter names ("_" for unused ones)."""
        saved_out, saved_ind = self.out, self.ind
        self.out, self.ind = [], 0
        plist = ", ".join(f"{(names[k] if names else self.local(p))} {self.gt(p.ty)}" for k, p in enumerate(params))
        rt = "" if ret.kind == "void" else " " + self.gt(ret)
        self.func_body(ret, body)
        body_lines = [ln for ln in self.out]
        self.out, self.ind = saved_out, saved_ind
        pad = "\t" * self.ind
        inner = "\n".join((pad + ln) if ln and not ln.startswith("//line") else ln for ln in body_lines)
        return f"func({plist}){rt} {{\n{inner}\n{chr(9) * self.ind}}}"

    def call_args(self, args: list, params: list, defaults: dict, m: Optional[dict] = None) -> str:
        out = []
        for k, p in enumerate(params):
            a = args[k] if k < len(args) else None
            pty = self.subst_ty(p.ty, m) if m else p.ty
            if a is None:
                d = defaults.get(p.name)
                out.append(self.conv(d, pty) if d is not None else self.zero(pty))
            else:
                out.append(self.conv(a, pty))
        return ", ".join(out)

    def find_func(self, module: str, owner: str, name: str) -> Optional[I.Func]:
        f = self.funcs.get((module, owner, name))
        if f is None and owner:
            c = self.classes.get(owner)
            while c is not None and f is None:
                f = self.funcs.get((module, c.name, name))
                c = self.classes.get(c.parent) if c.parent else None
            if f is None:
                for (_m, o, n), fn in self.funcs.items():
                    if o == owner and n == name:
                        return fn
        return f

    def ex_Call(self, e: I.Call) -> str:
        if e.std:
            return self.std_call(e)
        if e.kind == "value":
            ft = self.need(e.recv).ty
            ptys = list(ft.args[0].args) if ft.kind == "func" and len(ft.args) == 2 else [None] * len(e.args)
            args = ", ".join(self.conv(a, t) for a, t in zip(e.args, ptys))
            return f"({self.x(self.need(e.recv))})({args})"
        f = self.find_func(e.module, e.owner, e.target)
        if f is None:
            for mod in self.modules:
                f = self.find_func(mod.name, e.owner, e.target)
                if f is not None:
                    break
        params = f.params if f is not None else []
        targs = ""
        m: dict = {}
        if f is not None and f.type_params and e.kind == "func":
            # generic: the type arguments from the result and the arguments (larger(2, 2.5): T is float)
            self.bind(f.ret, e.ty, m)
            for a, p in zip(e.args, params):
                if a is not None:
                    self.bind(p.ty, a.ty, m)
            names = [tp[0] if isinstance(tp, (tuple, list)) else str(tp) for tp in f.type_params]
            if all(n in m for n in names):
                targs = "[" + ", ".join(self.gt(m[n]) for n in names) + "]"
        args = self.call_args(e.args, params, f.defaults if f is not None else {}, m) if f is not None else \
            ", ".join(self.conv(a, None) for a in e.args)
        if e.kind == "func":
            return f"{self.func_name(e.module, e.target)}{targs}({args})"
        if e.kind == "static":
            if e.owner in self.enums or e.owner in self.classes:
                return f"{e.owner}_{e.target}({args})"
            return f"{self.func_name(e.module, e.target)}({args})"
        if e.kind == "super":
            return f"this.{e.owner}.{mangle(e.target)}({args})"
        recv = e.recv
        assert recv is not None
        if isinstance(recv, I.This):
            return f"{self.this_code()}.{mangle(e.target)}({args})"
        return f"{self.x(recv)}.{mangle(e.target)}({args})"

    def ex_Propagate(self, e: I.Propagate) -> str:
        return self.x(e.value)

    def ex_OrElse(self, e: I.OrElse) -> str:
        g = self.gt(e.ty)
        return (f"fxOrElse(func() {g} {{ return {self.conv(e.value, e.ty)} }}, "
                f"func() {g} {{ return {self.conv(e.default, e.ty)} }})")

    def ex_Capture(self, e: I.Capture) -> str:
        inner = e.ty.args[0]
        return f"fxCapture(func() {self.gt(inner)} {{ return {self.conv(e.value, inner)} }})"

    def ex_Cast(self, e: I.Cast) -> str:
        if e.mode == "as?":
            inner = e.ty.args[0] if e.ty.kind == "maybe" else e.ty
            return f"fxTryCast(func() {self.gt(inner)} {{ return {self.cast(e.value, inner, 'as')} }})"
        return self.cast(e.value, e.ty, e.mode)

    def cast(self, v: I.Expr, to: Ty, mode: str) -> str:
        frm = v.ty
        code = self.x(v)
        g = self.gt(to)
        if T.is_int(to):
            if T.is_float(frm):
                if mode == "as!":
                    return f"fxWrap[{g}](int64({code}))"
                return f"{g}(fxFloatToInt(float64({code}), \"{to.kind}\"))"
            if frm.kind == "char" or T.is_int(frm):
                if mode == "as!":
                    return f"fxWrap[{g}](int64({code}))"
                if to.kind == "int" and frm.kind != "u64":
                    return f"{g}({code})"
                return f"{g}(fxFitInt(int64({code}), \"{to.kind}\"))"
        if T.is_float(to):
            return f"{g}({code})"
        if to.kind == "char":
            return f"FxChar({code})"
        if to.kind == "string":
            return f"fxStr({self.conv(v, T.ANY)})"
        if to.kind == "class" and frm.kind == "class":
            return f"{code}.({g})"
        return code

    def std_call(self, e: I.Call) -> str:
        """The standard library: <Owner>_<name>(receiver, args) in the runtime (fx3rt_std.go, fx3rt_json.go).
        Parameter types come from the checker's signatures; a left-out argument is the type's zero value,
        which the runtime reads as "not given"."""
        ci = self.ck.classes.get(e.owner)
        fi = ci.methods.get(e.target) if ci is not None else None
        if fi is None or e.owner in GO_STEP2:
            raise self.unsupported(f"{e.owner}.{e.target}() (Phase 5 step 2)")
        vals = [self.x(self.need(e.recv))] if e.recv is not None and not isinstance(e.recv, I.TypeRef) else []
        args = list(e.args) + [None] * (len(fi.params) - len(e.args))
        for a, p in zip(args, fi.params):
            if p.ty.kind == "any":
                vals.append("nil" if a is None else self.conv(a, T.ANY))
            else:
                vals.append(self.zero(p.ty) if a is None else self.conv(a, p.ty))
        code = f"{e.owner}_{e.target}({', '.join(vals)})"
        if fi.return_ty.kind == "any" and e.ty.kind not in ("any", "unknown", "void"):
            code = f"{code}.({self.gt(e.ty)})"
        return code

    # ------------------------------------------------------------------ concurrency, services
    def ex_ServiceGet(self, e: I.ServiceGet) -> str:
        return f"fxGetService({go_str(e.cls)}).({self.gt(e.ty)})"


# Standard modules the Go runtime doesn't have yet (Phase 5 step 2)
GO_STEP2 = {"Http", "HttpResponse", "Server", "Request", "Response", "Db", "Schedule", "Process", "ProcessResult",
            "Email", "Ai"}

# std classes whose fields are plain Go fields
STD_FIELD_CLASSES = {"HttpResponse", "Request", "Response", "ProcessResult", "Server"}
