"""Built-in operations (IR Intrinsics) for the Go backend (a mixin of GoEmitter).

Implicit functions (filter(currVal > 2), modifyAt(newVal = currVal + index)) become Go func literals with the
fixed parameter list the runtime calls (fx3rt_collections.go); their parameters are bound by name.
"""

from __future__ import annotations

from typing import Optional

from ... import fxtypes as T
from ...fxtypes import Ty
from ...ir import nodes as I
from .base import GoBase
from .names import go_str, implicit_name

SHAPES = {
    "seq": ["currVal", "index", "prevVal", "nextVal"],
    "set": ["currVal"],
    "map": ["key", "currVal"],
    "reduce": ["acc", "currVal", "index"],
}


class Intrinsics(GoBase):
    # ------------------------------------------------------------------ callbacks
    def callback(self, fn: I.Expr, shape: str, types: dict[str, Ty], ret: Ty) -> str:
        """A function the runtime calls with the shape's parameters (types: name -> type)."""
        order = SHAPES[shape]
        if isinstance(fn, I.Lambda) and all(implicit_name(p.name) in order for p in fn.params):
            by_name = {implicit_name(p.name): p for p in fn.params}
            params, names = [], []
            for n in order:
                p = by_name.get(n)
                loc = p if p is not None else I.Local("_", types[n])
                loc.ty = types[n] if p is None or p.ty.kind in ("unknown", "any", "typevar") else p.ty
                params.append(loc)
                names.append(self.local(p) if p is not None else "_")
            return self.func_lit(params, ret, fn.body, names)
        # an ordinary function value: called with the value (map: key and value if it takes two)
        f = self.x(fn)
        n = len(fn.ty.args[0].args) if fn.ty.kind == "func" and len(fn.ty.args) == 2 else 1
        decl = ", ".join(f"p{k} {self.gt(types[name])}" for k, name in enumerate(order))
        if shape == "map":
            call_args = "p0, p1" if n == 2 else "p1"
        elif shape == "reduce":
            call_args = "p0, p1"
        else:
            call_args = "p0"
        rt = "" if ret.kind == "void" else " " + self.gt(ret)
        ret_kw = "" if ret.kind == "void" else "return "
        return f"func({decl}){rt} {{ {ret_kw}({f})({call_args}) }}"

    def seq_cb(self, fn: I.Expr, el: Ty, ret: Ty) -> str:
        return self.callback(fn, "seq", {"currVal": el, "index": T.INT, "prevVal": T.maybe(el),
                                         "nextVal": T.maybe(el)}, ret)

    def set_cb(self, fn: I.Expr, el: Ty, ret: Ty) -> str:
        return self.callback(fn, "set", {"currVal": el}, ret)

    def map_cb(self, fn: I.Expr, kt: Ty, vt: Ty, ret: Ty) -> str:
        return self.callback(fn, "map", {"key": kt, "currVal": vt}, ret)

    def key_cb(self, fn: Optional[I.Expr], el: Ty) -> str:
        if fn is None:
            return "nil"
        return self.callback(fn, "set", {"currVal": el}, T.ANY)

    def maybe_out(self, code: str, e: I.Intrinsic) -> str:
        """Runtime calls that return FxMaybe, where the IR says the value is there."""
        return code if e.ty.kind == "maybe" else f"{code}.Unwrap(\"\")"

    def ret_of(self, fn: I.Expr, fallback: Ty) -> Ty:
        if fn.ty.kind == "func" and len(fn.ty.args) == 2 and fn.ty.args[1].kind not in ("unknown", "any"):
            return fn.ty.args[1]
        return fallback

    # ------------------------------------------------------------------ dispatch
    def ex_Intrinsic(self, e: I.Intrinsic) -> str:
        op = e.op
        if "." not in op or op.split(".")[0] in ("range", "rangeCheck"):
            return self.prelude(e)
        kind, name = op.split(".", 1)
        m = getattr(self, f"op_{kind}", None)
        if m is None:
            raise self.unsupported(f"the built-in {op}")
        return m(name, e)

    def a(self, e: I.Intrinsic, name: str, want: Optional[Ty] = None) -> str:
        return self.conv(e.args[name], want) if want is not None else self.x(e.args[name])

    # ------------------------------------------------------------------ prelude functions
    def prelude(self, e: I.Intrinsic) -> str:
        op, ex = e.op, e.extra
        if op == "print":
            vals = ", ".join(self.conv(v, T.ANY) for v in ex)
            if "sep" in e.args or "end" in e.args:
                sep = self.a(e, "sep", T.STRING) if "sep" in e.args else '" "'
                end = self.a(e, "end", T.STRING) if "end" in e.args else '"\\n"'
                return f"fxPrintSep({sep}, {end}, {vals})".replace(", )", ")")
            return f"fxPrint({vals})"
        if op == "zero":
            return self.zero(e.ty)
        if op == "range.toList":
            return f"fxListFrom({self.x(e.args['range'])}.Values())"
        if op == "rangeCheck":
            g = self.gt(e.ty)
            return (f"fxInRange[{g}]({self.x(self.need(e.recv))}, {self.a(e, 'low', e.ty)}, {self.a(e, 'high', e.ty)}, "
                    f"{self.x(e.args['name'])})")
        if op in ("ensure", "assert"):
            msg = self.conv(ex[1], T.STRING) if len(ex) > 1 else go_str("ensure failed")
            return f"fxEnsure({self.conv(ex[0], T.BOOL)}, {msg})"
        if op == "panic":
            return f"fxPanicNow({self.conv(ex[0], T.STRING) if ex else go_str('panic')})"
        if op == "unreachable":
            return 'fxPanicNow("unreachable")'
        if op == "exit":
            return f"fxExitNow({self.conv(ex[0], T.INT) if ex else '0'})"
        if op == "sleep":
            return f"fxSleep({self.conv(ex[0], T.DURATION)})"
        if op == "input":
            return f"fxInput({self.conv(ex[0], T.STRING) if ex else go_str('')})"
        if op in ("string", "str"):
            return f"fxStr({self.conv(ex[0], T.ANY)})"
        if op == "abs":
            return f"fxAbs({self.conv(ex[0], e.ty)})"
        if op in ("floor", "ceil"):
            return f"fx{op.capitalize()}({self.conv(ex[0], T.FLOAT)})"
        if op == "round":
            if len(ex) > 1 or "digits" in e.args:
                d = ex[1] if len(ex) > 1 else e.args["digits"]
                return f"fxRoundTo({self.conv(ex[0], T.FLOAT)}, {self.conv(d, T.INT)})"
            return f"fxRound({self.conv(ex[0], T.FLOAT)})"
        if op in ("min", "max"):
            if len(ex) == 1:
                t = ex[0].ty
                src = f"{self.x(ex[0])}.Items()"
                code = f"fxMinMax({src}, {'-1' if op == 'min' else '1'})"
                return self.maybe_out(code, e) if T.elem(t) else code
            vals = [self.conv(v, e.ty) for v in ex]
            out = vals[0]
            for v in vals[1:]:
                out = f"{op}({out}, {v})"
            return out
        if op == "sum":
            return f"fxSumSlice({self.x(ex[0])}.Items())"
        if op == "len":
            return self.size(ex[0])
        if op == "sorted":
            return f"fx_seq_sorted({self.x(ex[0])}, nil, false)"
        raise self.unsupported(f"the built-in {op}()")

    def size(self, v: I.Expr) -> str:
        if v.ty.kind == "string":
            return f"fxStrLen({self.x(v)})"
        return f"{self.x(v)}.Len()"

    # ------------------------------------------------------------------ lists
    def op_seq(self, name: str, e: I.Intrinsic) -> str:
        if name == "filled":
            return self.op_seq_filled(e)
        r = self.x(self.need(e.recv))
        lt = self.need(e.recv).ty if self.need(e.recv).ty.kind != "maybe" else self.need(e.recv).ty.args[0]
        el = T.elem(lt)
        args = e.args
        if name == "size":
            return f"{r}.Len()"
        if name == "isEmpty":
            return f"({r}.Len() == 0)"
        if name == "add":
            if "index" in args:
                return f"fx_seq_insert({r}, {self.a(e, 'index', T.INT)}, {self.a(e, 'value', el)})"
            return f"{r}.Add({self.a(e, 'value', el)})"
        if name == "addAll":
            vals = args["values"]
            src = self.x(vals) if T.is_seq(vals.ty) else f"fxListOf({self.x(vals)}.Items()...)"
            return f"fx_seq_addAll({r}, {src})"
        if name == "set":
            return f"{r}.Set({self.a(e, 'index', T.INT)}, {self.a(e, 'value', el)})"
        if name in ("get", "slice"):
            idx = args["index"]
            if isinstance(idx, I.Range):
                return (f"fx_seq_slice({r}, {self.maybe_int(idx.start)}, {self.maybe_int(idx.end)}, "
                        f"{'true' if idx.inclusive else 'false'}, 1)")
            return f"{r}.At({self.conv(idx, T.INT)})"
        if name == "getOr":
            return f"fx_seq_getOr({r}, {self.a(e, 'index', T.INT)}, {self.a(e, 'default', el)})"
        if name in ("first", "last", "pop", "popFront", "min", "max"):
            return self.maybe_out(f"fx_seq_{name}({r})", e)
        if name == "removeAt":
            idx = args["index"]
            if isinstance(idx, I.Range):
                end = self.conv(idx.end, T.INT) + (" + 1" if idx.inclusive else "")
                return f"fx_seq_removeRange({r}, {self.conv(idx.start, T.INT)}, {end})"
            return f"fx_seq_removeAt({r}, {self.conv(idx, T.INT)})"
        if name == "remove":
            all_ = self.a(e, "all", T.BOOL) if "all" in args else "false"
            return f"fx_seq_remove({r}, {self.a(e, 'value', el)}, {all_})"
        if name == "removeWhere":
            return f"fx_seq_removeWhere({r}, {self.seq_cb(args['condition'], el, T.BOOL)})"
        if name == "clear":
            return f"fx_seq_clear({r})"
        if name == "modifyAt":
            idx = args.get("index")
            if idx is None:
                indexes = "nil"
            elif isinstance(idx, I.Range):
                indexes = f"{self.x(idx)}.Values()"
            elif T.is_seq(idx.ty):
                indexes = f"{self.x(idx)}.Items()"
            else:
                indexes = f"[]int64{{{self.conv(idx, T.INT)}}}"
            cond = self.seq_cb(args["condition"], el, T.BOOL) if "condition" in args else "nil"
            return f"fx_seq_modifyAt({r}, {indexes}, {cond}, {self.seq_cb(args['newVal'], el, el)})"
        if name == "replace":
            return f"fx_seq_replace({r}, {self.a(e, 'old', el)}, {self.a(e, 'newVal', el)})"
        if name == "fill":
            return f"fx_seq_fill({r}, {self.a(e, 'value', el)})"
        if name == "swap":
            return f"fx_seq_swap({r}, {self.a(e, 'index', T.INT)}, {self.a(e, 'other', T.INT)})"
        if name in ("sort", "sorted"):
            desc = self.a(e, "desc", T.BOOL) if "desc" in args else "false"
            return f"fx_seq_{name}({r}, {self.key_cb(args.get('by'), el)}, {desc})"
        if name in ("reverse", "reversed", "dedupe", "enumerate", "toSet"):
            return f"fx_seq_{name}({r})"
        if name == "contains":
            if "condition" in args:
                return f"fx_seq_any({r}, {self.seq_cb(args['condition'], el, T.BOOL)})"
            return f"fx_seq_contains({r}, {self.a(e, 'value', el)})"
        if name == "indexOf":
            if "condition" in args:
                code = f"fx_seq_indexWhere({r}, {self.seq_cb(args['condition'], el, T.BOOL)})"
            else:
                code = f"fx_seq_indexOf({r}, {self.a(e, 'value', el)})"
            return self.maybe_out(code, e)
        if name == "find":
            return self.maybe_out(f"fx_seq_find({r}, {self.seq_cb(args['condition'], el, T.BOOL)})", e)
        if name == "count":
            if "condition" in args:
                return f"fx_seq_count({r}, {self.seq_cb(args['condition'], el, T.BOOL)})"
            return f"fx_seq_countValue({r}, {self.a(e, 'value', el)})"
        if name in ("any", "all", "filter"):
            return f"fx_seq_{name}({r}, {self.seq_cb(args['condition'], el, T.BOOL)})"
        if name in ("sum", "average"):
            return f"fx_seq_{name}({r})"
        if name == "map":
            out_el = T.elem(e.ty)
            return f"fx_seq_map({r}, {self.seq_cb(args['newVal'], el, out_el)})"
        if name == "reduce":
            acc = e.ty
            start = f"fxSome[{self.gt(acc)}]({self.a(e, 'start', acc)})" if "start" in args \
                else f"FxMaybe[{self.gt(acc)}]{{}}"
            cb = self.callback(args["newVal"], "reduce", {"acc": acc, "currVal": el, "index": T.INT}, acc)
            return f"fx_seq_reduce({r}, {cb}, {start})"
        if name in ("take", "skip"):
            return f"fx_seq_{name}({r}, {self.a(e, 'count', T.INT)})"
        if name == "join":
            sep = self.a(e, "sep", T.STRING) if "sep" in args else go_str(", ")
            return f"fx_seq_join({r}, {sep})"
        if name in ("copy", "toVector", "toList"):
            return f"fxCopy({r})"
        raise self.unsupported(f"the list method {name}()")

    # ------------------------------------------------------------------ maps
    def op_map(self, name: str, e: I.Intrinsic) -> str:
        r = self.x(self.need(e.recv))
        mt = self.need(e.recv).ty
        kt, vt = mt.args[0], mt.args[1]
        args = e.args
        key = args.get("key", args.get("index", args.get("value")))
        if name == "size":
            return f"{r}.Len()"
        if name == "isEmpty":
            return f"({r}.Len() == 0)"
        if name == "get":
            return f"{r}.Get({self.conv(key, kt)})"
        if name == "getOr":
            return f"{r}.GetOr({self.conv(key, kt)}, {self.a(e, 'default', vt)})"
        if name in ("keys", "values", "items", "clear", "toSet"):
            return f"fx_map_{name}({r})"
        if name == "toVector":
            return f"fx_map_items({r})"
        if name == "set":
            return f"{r}.Put({self.conv(key, kt)}, {self.a(e, 'value', vt)})"
        if name == "remove":
            return f"{r}.Remove({self.conv(key, kt)})"
        if name == "contains":
            if "condition" in args:
                return f"fx_map_any({r}, {self.map_cb(args['condition'], kt, vt, T.BOOL)})"
            return f"{r}.Has({self.conv(key, kt)})"
        if name == "removeWhere":
            return f"fx_map_removeWhere({r}, {self.map_cb(args['condition'], kt, vt, T.BOOL)})"
        if name == "modifyAt":
            k = f"fxSome[{self.gt(kt)}]({self.a(e, 'key', kt)})" if "key" in args else f"FxMaybe[{self.gt(kt)}]{{}}"
            d = f"fxSome[{self.gt(vt)}]({self.a(e, 'default', vt)})" if "default" in args \
                else f"FxMaybe[{self.gt(vt)}]{{}}"
            cond = self.map_cb(args["condition"], kt, vt, T.BOOL) if "condition" in args else "nil"
            return f"fx_map_modifyAt({r}, {k}, {d}, {cond}, {self.map_cb(args['newVal'], kt, vt, vt)})"
        if name == "count":
            if "condition" in args:
                return f"fx_map_count({r}, {self.map_cb(args['condition'], kt, vt, T.BOOL)})"
            return f"fx_map_countValue({r}, {self.a(e, 'value', vt)})"
        if name in ("any", "all", "filter"):
            return f"fx_map_{name}({r}, {self.map_cb(args['condition'], kt, vt, T.BOOL)})"
        if name == "map":
            return f"fx_map_map({r}, {self.map_cb(args['newVal'], kt, vt, e.ty.args[1])})"
        if name == "copy":
            return f"fxCopy({r})"
        raise self.unsupported(f"the map method {name}()")

    # ------------------------------------------------------------------ sets
    def op_set(self, name: str, e: I.Intrinsic) -> str:
        if e.recv is None:
            if name == "unordered":
                return f"fxUnorderedSet({self.x(e.args['value'])})"
            raise self.unsupported(f"set.{name}")
        r = self.x(self.need(e.recv))
        el = T.elem(self.need(e.recv).ty)
        args = e.args
        if name == "size":
            return f"{r}.Len()"
        if name == "isEmpty":
            return f"({r}.Len() == 0)"
        if name == "add":
            return f"{r}.Add({self.a(e, 'value', el)})"
        if name == "addAll":
            return f"fx_set_addAll({r}, {self.x(args['values'])}.Items())"
        if name == "remove":
            return f"{r}.Remove({self.a(e, 'value', el)})"
        if name == "contains":
            if "condition" in args:
                return f"fx_set_any({r}, {self.set_cb(args['condition'], el, T.BOOL)})"
            return f"{r}.Has({self.a(e, 'value', el)})"
        if name in ("union", "intersect", "difference", "isSubset"):
            return f"fx_set_{name}({r}, {self.x(args['other'])})"
        if name == "removeWhere":
            return f"fx_set_removeWhere({r}, {self.set_cb(args['condition'], el, T.BOOL)})"
        if name == "clear":
            return f"fx_set_clear({r})"
        if name in ("any", "all", "filter"):
            return f"fx_set_{name}({r}, {self.set_cb(args['condition'], el, T.BOOL)})"
        if name == "find":
            return self.maybe_out(f"fx_set_find({r}, {self.set_cb(args['condition'], el, T.BOOL)})", e)
        if name == "count":
            if "condition" in args:
                return f"fx_set_count({r}, {self.set_cb(args['condition'], el, T.BOOL)})"
            return f"fxIf[int64]({r}.Has({self.a(e, 'value', el)}), 1, 0)"
        if name == "map":
            return f"fx_set_map({r}, {self.set_cb(args['newVal'], el, T.elem(e.ty))})"
        if name == "sorted":
            desc = self.a(e, "desc", T.BOOL) if "desc" in args else "false"
            return f"fx_set_sorted({r}, {self.key_cb(args.get('by'), el)}, {desc})"
        if name in ("min", "max"):
            return self.maybe_out(f"fxMinMax({r}.Items(), {'-1' if name == 'min' else '1'})", e)
        if name == "sum":
            return f"fxSumSlice({r}.Items())"
        if name == "average":
            return f"fxAverage({r}.Items())"
        if name in ("toVector", "toList"):
            return f"fxListOf({r}.Items()...)"
        if name in ("copy", "toSet"):
            return f"fxCopy({r})"
        if name == "reduce":
            acc = e.ty
            start = f"fxSome[{self.gt(acc)}]({self.a(e, 'start', acc)})" if "start" in args \
                else f"FxMaybe[{self.gt(acc)}]{{}}"
            cb = self.callback(args["newVal"], "reduce", {"acc": acc, "currVal": el, "index": T.INT}, acc)
            return f"fx_set_reduce({r}, {cb}, {start})"
        raise self.unsupported(f"the set method {name}()")

    # ------------------------------------------------------------------ strings
    def op_string(self, name: str, e: I.Intrinsic) -> str:
        r = self.conv(e.recv, T.STRING)
        args = e.args
        S = T.STRING
        if name == "size":
            return f"fxStrLen({r})"
        if name == "isEmpty":
            return f"({r} == \"\")"
        if name in ("upper", "lower", "capitalize", "trim", "lines", "words", "chars", "isNumber", "isAlpha"):
            return f"fx_string_{name}({r})"
        if name in ("reverse", "reversed"):
            return f"fx_string_reverse({r})"
        if name in ("toInt", "toFloat", "toBool"):
            return self.maybe_out(f"fx_string_{name}({r})", e)
        if name == "split":
            return f"fx_string_split({r}, {self.a(e, 'sep', S) if 'sep' in args else chr(34) * 2})"
        if name in ("startsWith", "endsWith", "contains", "equalsIgnoreCase", "count"):
            return f"fx_string_{name}({r}, {self.a(e, 'value', S)})"
        if name == "indexOf":
            return self.maybe_out(f"fx_string_indexOf({r}, {self.a(e, 'value', S)})", e)
        if name == "replace":
            return f"fx_string_replace({r}, {self.a(e, 'old', S)}, {self.a(e, 'newVal', S)})"
        if name == "repeat":
            return f"fx_string_repeat({r}, {self.a(e, 'count', T.INT)})"
        if name in ("padLeft", "padRight"):
            ch = self.a(e, "ch", S) if "ch" in args else '" "'
            return f"fx_string_{name}({r}, {self.a(e, 'count', T.INT)}, {ch})"
        if name == "join":
            vals = args.get("values") or args.get("value")
            return f"fx_seq_join({self.x(self.need(vals))}, {r})"
        if name in ("get", "slice"):
            idx = args["index"]
            if isinstance(idx, I.Range):
                return (f"fx_string_slice({r}, {self.maybe_int(idx.start)}, {self.maybe_int(idx.end)}, "
                        f"{'true' if idx.inclusive else 'false'}, 1)")
            return f"fxStrAt({r}, {self.conv(idx, T.INT)})"
        if name == "toString":
            return r
        raise self.unsupported(f"the string method {name}()")

    # ------------------------------------------------------------------ numbers, maybe, result, misc
    def op_number(self, name: str, e: I.Intrinsic) -> str:
        if self.need(e.recv).ty.kind == "maybe":
            return self.op_maybe(name, e)
        if name == "toString":
            return f"fxStr({self.conv(e.recv, T.ANY)})"
        raise self.unsupported(f"the number method {name}()")

    def op_maybe(self, name: str, e: I.Intrinsic) -> str:
        r = self.x(self.need(e.recv))
        inner = self.need(e.recv).ty.args[0] if self.need(e.recv).ty.kind == "maybe" else self.need(e.recv).ty
        if name == "isNone":
            return f"(!{r}.Ok)"
        if name == "isSome":
            return f"{r}.Ok"
        if name == "getOr":
            return f"{r}.Or({self.a(e, 'default', inner)})"
        if name == "unwrap":
            msg = self.a(e, "msg", T.STRING) if "msg" in e.args else '""'
            return f"{r}.Unwrap({msg})"
        if name == "value":
            return f"{r}.Unwrap(\"\")"
        if name == "toString":
            return f"fxStr({r})"
        raise self.unsupported(f"the maybe method {name}()")

    op_bool = op_char = op_number

    def op_result(self, name: str, e: I.Intrinsic) -> str:
        r = self.x(self.need(e.recv))
        inner = self.need(e.recv).ty.args[0]
        if name in ("isOk", "isError"):
            return f"{r}.{name}()"
        if name == "value":
            return f"{r}.Value()"
        if name == "error":
            return f"{r}.Err()"
        if name == "getOr":
            return f"{r}.Or({self.a(e, 'default', inner)})"
        if name == "unwrap":
            msg = self.a(e, "msg", T.STRING) if "msg" in e.args else '""'
            return f"{r}.Unwrap({msg})"
        raise self.unsupported(f"the result method {name}()")

    def op_duration(self, name: str, e: I.Intrinsic) -> str:
        r = f"float64({self.x(self.need(e.recv))})"
        scale = {"seconds": "", "millis": " * 1000", "minutes": " / 60", "hours": " / 3600"}.get(name)
        if scale is not None:
            return f"({r}{scale})"
        if name == "toString":
            return f"fxStr({self.x(self.need(e.recv))})"
        raise self.unsupported(f"the duration method {name}()")

    def op_task(self, name: str, e: I.Intrinsic) -> str:
        return self.task_op(name, e)

    def op_channel(self, name: str, e: I.Intrinsic) -> str:
        return self.chan_op(name, e)

    def op_tuple(self, name: str, e: I.Intrinsic) -> str:
        if name == "size":
            return str(len(self.need(e.recv).ty.args))
        raise self.unsupported(f"the tuple method {name}()")

    def op_enum(self, name: str, e: I.Intrinsic) -> str:
        if name == "all":
            return f"{e.args['enum'].name}_all()"  # type: ignore[attr-defined]
        if name == "from":
            en = e.args["enum"].name  # type: ignore[attr-defined]
            return self.maybe_out(f"{en}_from({self.conv(e.args['value'], T.ANY)})", e)
        r = self.x(self.need(e.recv))
        meth = {"name": "fxEnumName", "index": "fxEnumIndex", "value": "fxEnumValue"}.get(name)
        if meth is None:
            raise self.unsupported(f"the enum method {name}()")
        return f"{r}.{meth}()"

    def op_seq_filled(self, e: I.Intrinsic) -> str:
        el = T.elem(e.ty)
        n = self.conv(e.args["size"], T.INT)
        if "value" in e.args:
            return f"fxFilled[{self.gt(el)}]({n}, {self.conv(e.args['value'], el)})"
        if "each" in e.args:
            return f"fxFilledEach({n}, func() {self.gt(el)} {{ return {self.x(e.args['each'])} }})"
        return f"fxFilled[{self.gt(el)}]({n}, {self.zero(el)})"
