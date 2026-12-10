"""IR -> Go (ROADMAP E-33 Phase 5). One Go file, package main, next to the runtime in rt/.

How fx3 maps to Go (plans/E-33-targets.md section 4):
- int is int64 with checked arithmetic (fxAdd, ...); `~/` and `%` floor (fxFloorDiv, fxMod).
- vector / map / set are *FxList[T] / *FxMap[K, V] / *FxSet[T] (maps and sets keep insertion order); the IR's
  Copy nodes give value semantics. maybe<T> is FxMaybe[T]; tuples are FxTuple2..5.
- A class is a struct. A class with subclasses is used through the interface C_I, and its objects keep a
  pointer to themselves (fxSelf) so `this.m()` reaches the override. Built-in errors are generated the same way.
- Failures are Go panics carrying the error object; try/catch is fxTry + recover. Leaving a try body (or a
  block with `defer`) with return / break / continue goes through a small control code.
- //line directives point Go's stack frames at the .fx3 source, so a panic names the .fx3 line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ... import fxtypes as T
from ...fxtypes import Ty
from ...ir import nodes as I
from ...ir.lower import walk
from .exprs import Expressions
from .intrinsics import Intrinsics
from .names import mangle
from .stmts import Statements
from .tasks import Tasks

INT_GO = {"int": "int64", "i8": "int8", "i16": "int16", "i32": "int32", "u8": "uint8", "u16": "uint16",
          "u32": "uint32", "u64": "uint64"}
BUILTIN_ERRORS = ["Error", "ValueError", "ParseError", "ValidationError", "IOError", "FileNotFound",
                  "PermissionDenied", "NetworkError", "TimeoutError", "ConnectionError", "FormatError", "DbError",
                  "AiError", "TaskPanicked"]


class GoUnsupported(Exception):
    """Something this version of the Go backend can't express (reported as FX10xx, never silent)."""


@dataclass
class Loop:
    k: int
    label: str            # the fx3 label, "" if none
    depth: int            # closure depth it lives at
    used: bool = False


@dataclass
class FuncCtx:
    ret: Ty
    loops: list[Loop] = field(default_factory=list)
    closures: list[set] = field(default_factory=list)   # control codes each open closure may return
    needs_ret: bool = False
    loop_count: int = 0


class GoEmitter(Statements, Expressions, Intrinsics, Tasks):
    def __init__(self, modules: list[I.Module], checker, source_file: str):
        self.modules = modules
        self.ck = checker
        self.file = source_file
        self.out: list[str] = []
        self.ind = 0
        self.tmp = 0
        self.fn: Optional[FuncCtx] = None
        self.cls: Optional[str] = None          # class whose method is being emitted
        self.subst: dict[int, str] = {}         # local -> Go expression (variant payload binds)
        self.reads: set[int] = set()
        self.names: dict[int, str] = {}
        self.classes: dict[str, I.ClassDecl] = {}
        self.enums: dict[str, I.EnumDecl] = {}
        self.funcs: dict[tuple[str, str, str], I.Func] = {}
        self.subs: dict[str, list[str]] = {}
        self.top_names: set[str] = set()
        self._index()

    # ------------------------------------------------------------------ setup
    def _index(self) -> None:
        for name in BUILTIN_ERRORS:
            ci = self.ck.classes.get(name)
            parent = ci.parent if ci is not None and ci.parent else ""
            fields = []
            if name in ("Error", "TaskPanicked"):
                fields.append(I.FieldDecl("message", T.STRING, I.Lit(T.STRING, "")))
            if name == "ValidationError":
                mt = T.map_of(T.STRING, T.STRING)
                fields.append(I.FieldDecl("fields", mt, I.Intrinsic(mt, "zero", None)))
            self.classes[name] = I.ClassDecl(name, parent, fields=fields, flags={"error", "builtin"})
        for m in self.modules:
            for c in m.classes:
                self.classes[c.name] = c
            for e in m.enums:
                self.enums[e.name] = e
            for f in m.funcs:
                self.funcs[(m.name, "", f.name)] = f
                self.top_names.add(f.name)
            for c in m.classes:
                for f in c.methods + c.ctors:
                    self.funcs[(m.name, c.name, f.name)] = f
            for e in m.enums:
                for f in e.methods:
                    self.funcs[(m.name, e.name, f.name)] = f
            for g in m.globals:
                self.top_names.add(g.name)
        for c in self.classes.values():
            self.top_names.add(c.name)
            if c.parent:
                self.subs.setdefault(c.parent, []).append(c.name)
        self.top_names |= set(self.enums)

    # ------------------------------------------------------------------ output
    def line(self, text: str = "") -> None:
        self.out.append(("\t" * self.ind + text) if text else "")

    def directive(self, n: int) -> None:
        if n:
            self.out.append(f"//line {self.file}:{n}")

    def new_tmp(self, base: str = "fx") -> str:
        self.tmp += 1
        return f"{base}{self.tmp}"

    # ------------------------------------------------------------------ classes
    def is_interface(self, name: str) -> bool:
        c = self.classes.get(name)
        return c is not None and "interface" in c.flags

    def has_subs(self, name: str) -> bool:
        return bool(self.subs.get(name))

    def root(self, name: str) -> str:
        c = self.classes.get(name)
        while c is not None and c.parent and c.parent in self.classes:
            name = c.parent
            c = self.classes[name]
        return name

    def poly(self, name: str) -> bool:
        """The class's hierarchy has subclasses: objects keep fxSelf for dispatch."""
        return self.has_subs(self.root(name))

    def ancestors(self, name: str) -> list[str]:
        out = []
        c = self.classes.get(name)
        while c is not None and c.parent:
            out.append(c.parent)
            c = self.classes.get(c.parent)
        return out

    def is_payload_enum(self, name: str) -> bool:
        e = self.enums.get(name)
        return e is not None and any(v.fields for v in e.variants)

    # ------------------------------------------------------------------ types
    def gt(self, t: Optional[Ty]) -> str:
        """The Go type of an fx3 type."""
        if t is None:
            return "any"
        k = t.kind
        if k in INT_GO:
            return INT_GO[k]
        if k in ("i128", "u128"):
            raise GoUnsupported(f"{k} has no Go type yet (use int or u64)")
        if k == "float":
            return "float64"
        if k == "f32":
            return "float32"
        if k == "bool":
            return "bool"
        if k == "char":
            return "FxChar"
        if k == "string":
            return "string"
        if k == "duration":
            return "FxDuration"
        if k in ("vector", "list", "array"):
            return f"*FxList[{self.gt(T.elem(t))}]"
        if k == "set":
            return f"*FxSet[{self.gt(T.elem(t))}]"
        if k == "map":
            return f"*FxMap[{self.gt(t.args[0])}, {self.gt(t.args[1])}]"
        if k in ("tuple", "multi"):
            n = len(t.args)
            if not 1 <= n <= 5:
                raise GoUnsupported(f"a tuple of {n} values (Go supports 1 to 5)")
            return f"FxTuple{n}[{', '.join(self.gt(a) for a in t.args)}]"
        if k == "maybe":
            return f"FxMaybe[{self.gt(t.args[0])}]"
        if k == "result":
            return f"*FxResult[{self.gt(t.args[0])}]"
        if k == "range":
            return "FxRange"
        if k == "typevar":
            return t.name
        if k == "func":
            if len(t.args) == 2:
                ins = ", ".join(self.gt(a) for a in t.args[0].args)
                out = "" if t.args[1].kind == "void" else " " + self.gt(t.args[1])
                return f"func({ins}){out}"
            return "any"
        if k == "task":
            return f"*FxTask[{self.gt_void(t.args[0] if t.args else T.VOID)}]"
        if k == "channel":
            return f"*FxChan[{self.gt(t.args[0])}]"
        if k == "atomic":
            return f"*FxAtomic[{self.gt(t.args[0])}]"
        if k == "locked":
            return f"*FxLocked[{self.gt(t.args[0])}]"
        if k == "class":
            return self.class_type(t)
        if k == "void":
            return ""
        return "any"

    def gt_void(self, t: Ty) -> str:
        return "struct{}" if t.kind == "void" else self.gt(t)

    def class_type(self, t: Ty) -> str:
        name = t.name
        args = f"[{', '.join(self.gt(a) for a in t.args)}]" if t.args else ""
        if name in self.enums:
            return f"*{name}" if self.is_payload_enum(name) else name
        if name in STD_TYPES:
            return STD_TYPES[name]
        if self.is_interface(name):
            return name
        if name in self.classes and self.has_subs(name):
            return f"{name}_I"
        return f"*{name}{args}"

    def zero(self, t: Ty) -> str:
        """An empty value of a type (a new collection, none, 0)."""
        k = t.kind
        if T.is_seq(t):
            return f"fxListOf[{self.gt(T.elem(t))}]()"
        if k == "set":
            return f"fxSetOf[{self.gt(T.elem(t))}]()"
        if k == "map":
            return f"fxEmptyMap[{self.gt(t.args[0])}, {self.gt(t.args[1])}]()"
        g = self.gt(t)
        if g in ("int64", "int8", "int16", "int32", "uint8", "uint16", "uint32", "uint64", "float64", "float32",
                 "FxChar", "FxDuration"):
            return f"{g}(0)"
        if g == "string":
            return '""'
        if g == "bool":
            return "false"
        if k in ("maybe", "tuple", "multi", "range"):
            return f"{g}{{}}"
        if k == "atomic":
            return f"fxNewAtomic[{self.gt(t.args[0])}]({self.zero(t.args[0])})"
        if k == "locked":
            return f"fxNewLocked[{self.gt(t.args[0])}]({self.zero(t.args[0])})"
        if k == "channel":
            return f"fxNewChan[{self.gt(t.args[0])}](0)"
        return f"*new({g})"

    # ------------------------------------------------------------------ names
    def local(self, loc: I.Local) -> str:
        if id(loc) in self.subst:
            return self.subst[id(loc)]
        n = self.names.get(id(loc))
        if n is None:
            n = mangle(loc.name)
            if n in self.top_names:
                n += "_"
            self.names[id(loc)] = n
        return n

    def func_name(self, module: str, name: str) -> str:
        n = mangle(name)
        return f"{module.replace('.', '_')}__{n}" if module else n

    def global_name(self, module: str, name: str) -> str:
        return self.func_name(module, name)

    # ------------------------------------------------------------------ program
    def check_supported(self) -> None:
        """Features this version doesn't build: reported (FX1002), never left out quietly."""
        for m in self.modules:
            for c in m.classes:
                if "service" in c.flags or c.injected:
                    raise GoUnsupported(f"the @service class {c.name} (Phase 5 step 2)")
            for f in [*m.funcs, *(f for c in m.classes for f in c.methods)]:
                for flag in ("provides", "transactional"):
                    if flag in f.flags:
                        raise GoUnsupported(f"the @{flag} function {f.name} (Phase 5 step 2)")

    def emit(self) -> str:
        self.check_supported()
        self.line("// Generated by fx3c (the Go backend). Edit the .fx3 file, not this one.")
        self.line()
        self.line("package main")
        for name in BUILTIN_ERRORS:
            self.emit_class(self.classes[name])
        for m in self.modules:
            for e in m.enums:
                self.emit_enum(e)
            for c in m.classes:
                self.emit_class(c)
            for g in m.globals:
                self.line()
                self.line(f"var {self.global_name(m.name, g.name)} {self.gt(g.ty)}")
            for f in m.funcs:
                self.emit_func(f, m.name)
        self.emit_main()
        return "\n".join(self.out) + "\n"

    def emit_main(self) -> None:
        entry_mod = self.modules[-1]
        self.line()
        self.line("func fxInit() {")
        self.ind += 1
        for m in self.modules:
            self.begin_func(T.VOID, I.Block(m.init))
            self.stmts(m.init)
            self.fn = None
        self.ind -= 1
        self.line("}")
        self.line()
        self.line("func main() {")
        self.ind += 1
        entry = self.func_name(entry_mod.name, entry_mod.entry) if entry_mod.entry else "nil"
        self.line(f"fxRun(fxInit, {entry}, []fxTest{{")
        self.ind += 1
        for m in self.modules:
            prefix = f"{m.name}: " if m.name and m is not entry_mod else ""
            for t in m.tests:
                self.line(f"{{{_q(prefix + t)}, {self.func_name(m.name, t)}}},")
            for f in m.funcs:
                for k, (ins, out) in enumerate(f.examples, 1):
                    self.begin_func(T.VOID, I.Block([]))
                    args = ", ".join(self.conv(x, p.ty) for x, p in zip(ins, f.params))
                    call = f"{self.func_name(m.name, f.name)}({args})"
                    label = _q(f"{prefix}example {k} of {f.name}")
                    self.line(f"{{{label}, func() {{ fxExpectEqual({call}, {self.conv(out, f.ret)}, \"\") }}}},")
                    self.fn = None
        self.ind -= 1
        self.line("})")
        self.ind -= 1
        self.line("}")

    # ------------------------------------------------------------------ functions
    def begin_func(self, ret: Ty, body: Optional[I.Block], params: list[I.Local] = ()) -> None:  # type: ignore[assignment]
        self.fn = FuncCtx(ret)
        if body is not None:
            # a Var that is only the target of an assignment isn't a read (Go: "declared and not used")
            nodes = list(walk(body))
            targets = {id(n.target) for n in nodes if isinstance(n, I.Assign) and isinstance(n.target, I.Var)}
            self.reads = {id(n.local) for n in nodes if isinstance(n, I.Var) and id(n) not in targets}

    def sig(self, f: I.Func, name: str, recv: str = "") -> str:
        tparams = self.type_params(f.type_params)
        params = ", ".join(f"{self.local(p)} {self.gt(p.ty)}" for p in f.params)
        ret = "" if f.ret.kind == "void" else " " + self.gt(f.ret)
        return f"func {recv}{name}{tparams}({params}){ret}"

    def type_params(self, tps) -> str:
        if not tps:
            return ""
        parts = []
        for tp in tps:
            name, cons = (tp[0], tp[1]) if isinstance(tp, (tuple, list)) else (str(tp), ())
            c = "any"
            for x in cons or ():
                if self.is_interface(str(x)):
                    c = str(x)
            parts.append(f"{name} {c}")
        return "[" + ", ".join(parts) + "]"

    def emit_func(self, f: I.Func, module: str, recv: str = "", name: str = "") -> None:
        self.line()
        go_name = name or self.func_name(module, f.name)
        if f.body is None:
            if recv:          # abstract: a stub, so the class still has the method
                self.line(self.sig(f, go_name, recv) + " {")
                self.line(f'\tpanic(&FxPanic{{Msg: "{f.name} is abstract"}})')
                self.line("}")
            return
        if "memo" in f.flags and not recv and f.ret.kind != "void" and not f.type_params:
            # @memo: results are kept by arguments; the body is the real function
            body_name = f"{go_name}__body"
            args = ", ".join(self.local(p) for p in f.params)
            self.line(f"var {go_name}__memo FxMemo")
            self.line(self.sig(f, go_name) + " {")
            self.line(f"\tkey := fxMemoKey({args})")
            self.line(f"\tif v, ok := fxMemoGet(&{go_name}__memo, key); ok {{ return v.({self.gt(f.ret)}) }}")
            self.line(f"\tr := {body_name}({args})")
            self.line(f"\tfxMemoPut(&{go_name}__memo, key, r)")
            self.line("\treturn r")
            self.line("}")
            go_name = body_name
        self.directive(f.line)
        self.line(self.sig(f, go_name, recv) + " {")
        self.func_body(f.ret, f.body)
        self.line("}")

    def func_body(self, ret: Ty, body: I.Block) -> None:
        """A function body, with the declaration of fxRet inserted if a closure needed it."""
        saved = (self.fn, self.reads)
        self.begin_func(ret, body)
        self.ind += 1
        start = len(self.out)
        self.stmts(body.stmts, func_body=True)
        if ret.kind != "void" and not (body.stmts and isinstance(body.stmts[-1], (I.Return, I.Fail))):
            self.line('panic("unreachable")')
        assert self.fn is not None
        if self.fn.needs_ret:
            self.out.insert(start, "\t" * self.ind + f"var fxRet {self.gt(ret)}")
        self.ind -= 1
        self.fn, self.reads = saved

    # ------------------------------------------------------------------ classes
    def emit_class(self, c: I.ClassDecl) -> None:
        if "interface" in c.flags:
            self.emit_interface(c)
            return
        name = c.name
        tps = self.type_params(c.type_params)
        targs = ("[" + ", ".join(tp[0] if isinstance(tp, (tuple, list)) else str(tp) for tp in c.type_params) + "]"
                 if c.type_params else "")
        recv = f"(this *{name}{targs}) "
        inst = [f for f in c.fields if not f.static]
        self.line()
        self.line(f"type {name}{tps} struct {{")
        if c.parent:
            self.line(f"\t{c.parent}")
        elif self.poly(name):
            self.line("\tfxSelf any")
        for fd in inst:
            self.line(f"\t{mangle(fd.name)} {self.gt(fd.ty)}")
        self.line("}")
        prev = self.cls
        self.cls = name
        # static fields
        for fd in c.fields:
            if fd.static:
                self.begin_func(T.VOID, None)
                init = f" = {self.conv(fd.default, fd.ty)}" if fd.default is not None else ""
                self.line(f"var {name}_{fd.name} {self.gt(fd.ty)}{init}")
                self.fn = None
        # field defaults
        self.line(f"func {recv}fxInit_{name}() {{")
        self.ind += 1
        self.begin_func(T.VOID, None)
        if c.parent:
            self.line(f"this.{c.parent}.fxInit_{c.parent}()")
        for fd in inst:
            if fd.default is not None:
                self.line(f"this.{mangle(fd.name)} = {self.conv(fd.default, fd.ty)}")
            elif T.is_collection(fd.ty) and fd.ty.kind != "tuple":
                self.line(f"this.{mangle(fd.name)} = {self.zero(fd.ty)}")
        self.fn = None
        self.ind -= 1
        self.line("}")
        self.line(f'func {recv}fxName() string {{ return "{name}" }}')
        if self.has_subs(name):
            self.line(f"func {recv}fx{name}() *{name}{targs} {{ return this }}")
        self.emit_derived(c, recv, targs)
        self.emit_ctors(c, tps, targs)
        # methods: own, then interface defaults this class doesn't define
        own = {f.name for f in c.methods}
        for f in c.methods:
            if f.static:
                self.emit_func(f, "", name=f"{name}_{f.name}")
            else:
                self.emit_func(f, "", recv=recv, name=mangle(f.name))
        for iname in c.interfaces:
            ic = self.classes.get(iname)
            for f in ic.methods if ic is not None else []:
                if f.body is not None and f.name not in own:
                    self.emit_func(f, "", recv=recv, name=mangle(f.name))
        self.cls = prev
        if self.has_subs(name):
            self.line()
            self.line(f"type {name}_I interface {{")
            if c.parent:
                self.line(f"\t{c.parent}_I")
            self.line(f"\tfx{name}() *{name}")
            self.line("\tfxName() string")
            self.line("\tfxShow() string")
            for f in c.methods:
                if not f.static:
                    self.line("\t" + self.method_spec(f))
            self.line("}")

    def method_spec(self, f: I.Func) -> str:
        params = ", ".join(self.gt(p.ty) for p in f.params)
        ret = "" if f.ret.kind == "void" else " " + self.gt(f.ret)
        return f"{mangle(f.name)}({params}){ret}"

    def emit_interface(self, c: I.ClassDecl) -> None:
        self.line()
        self.line(f"type {c.name} interface {{")
        for p in c.interfaces:
            self.line(f"\t{p}")
        for f in c.methods:
            self.line("\t" + self.method_spec(f))
        self.line("}")

    def all_fields(self, name: str) -> list[I.FieldDecl]:
        chain = [name] + self.ancestors(name)
        out, seen = [], set()
        for cname in reversed(chain):
            for fd in self.classes[cname].fields if cname in self.classes else []:
                if not fd.static and fd.name not in seen:
                    seen.add(fd.name)
                    out.append(fd)
        return out

    def emit_derived(self, c: I.ClassDecl, recv: str, targs: str) -> None:
        name = c.name
        fields = self.all_fields(name)
        if "print" in c.derive:
            parts = ' + ", " + '.join(f'"{f.name}=" + fxRepr(this.{mangle(f.name)})' for f in fields)
            self.line(f'func {recv}fxShow() string {{ return "{name}(" + {parts or chr(34) * 2} + ")" }}')
        elif "error" in c.flags or name in BUILTIN_ERRORS:
            self.line(f"func {recv}fxShow() string {{ return fxFailureText(this) }}")
        else:
            self.line(f'func {recv}fxShow() string {{ return "<{name}>" }}')
        if "eq" in c.derive or "value" in c.flags:
            cmp = " && ".join(f"fxEq(this.{mangle(f.name)}, o.{mangle(f.name)})" for f in fields) or "true"
            self.line(f"func {recv}fxEqual(other any) bool {{")
            self.line(f"\to, ok := other.(*{name}{targs})")
            self.line(f"\treturn ok && {cmp}")
            self.line("}")
            keys = ' + "\\x00" + '.join(f"fxRepr(this.{mangle(f.name)})" for f in fields) or '""'
            self.line(f'func {recv}fxKey() any {{ return "{name}\\x00" + {keys} }}')
        names = ", ".join(_q(f.name) for f in fields)
        vals = ", ".join(f"this.{mangle(f.name)}" for f in fields)
        self.line(f"func {recv}fxJsonFields() ([]string, []any) {{ return []string{{{names}}}, []any{{{vals}}} }}")
        if "json" in c.derive:
            self.line(f"func {recv}toJson() *FxJson {{ return Json_of(this) }}")
        if "order" in c.derive:
            self.line(f"func {recv}fxCompare(other any) int {{")
            self.line(f"\to := other.(*{name}{targs})")
            for f in fields:
                self.line(f"\tif c := fxCmp(this.{mangle(f.name)}, o.{mangle(f.name)}); c != 0 {{ return c }}")
            self.line("\treturn 0")
            self.line("}")
        if "value" in c.flags:
            self.line(f"func {recv}fxCopyAny() any {{")
            self.line("\tn := *this")
            for f in fields:
                if T.is_collection(f.ty) or f.ty.kind == "class":
                    self.line(f"\tn.{mangle(f.name)} = fxCopy(this.{mangle(f.name)})")
            if self.poly(name):
                self.line("\tn.fxSelf = &n")
            self.line("\treturn &n")
            self.line("}")

    def ctor_params(self, name: str) -> list[tuple[str, Ty]]:
        ci = self.ck.classes.get(name)
        auto = [c for c in (ci.ctors if ci is not None else []) if c.decl is None]
        if auto:
            return [(p.name, p.ty) for p in auto[0].params]
        return [(f.name, f.ty) for f in self.all_fields(name)]

    def emit_ctors(self, c: I.ClassDecl, tps: str, targs: str) -> None:
        name = c.name
        if "abstract" in c.flags:
            return
        set_self = "\tthis.fxSelf = this" if self.poly(name) else ""
        if not c.ctors:
            params = self.ctor_params(name)
            plist = ", ".join(f"{mangle(p)} {self.gt(t)}" for p, t in params)
            self.line(f"func fxNew_{name}{tps}({plist}) *{name}{targs} {{")
            self.line(f"\tthis := &{name}{targs}{{}}")
            self.line(f"\tthis.fxInit_{name}()")
            if set_self:
                self.line(set_self)
            for p, _ in params:
                self.line(f"\tthis.{mangle(p)} = {mangle(p)}")
            self.emit_checks(name, "this")
            self.line("\treturn this")
            self.line("}")
            if "json" in c.derive:
                self.emit_from_json(c, tps, targs)
            return
        for f in c.ctors:
            plist = ", ".join(f"{self.local(p)} {self.gt(p.ty)}" for p in f.params)
            args = ", ".join(self.local(p) for p in f.params)
            suffix = "" if len(c.ctors) == 1 else f"_{f.name}"
            self.line(f"func fxNew_{name}{suffix}{tps}({plist}) *{name}{targs} {{")
            self.line(f"\tthis := &{name}{targs}{{}}")
            self.line(f"\tthis.fxInit_{name}()")
            if set_self:
                self.line(set_self)
            self.line(f"\tthis.{mangle(f.name)}({args})")
            self.emit_checks(name, "this")
            self.line("\treturn this")
            self.line("}")
            self.emit_func(f, "", recv=f"(this *{name}{targs}) ", name=mangle(f.name))

    def field_checks(self, name: str, obj: str, only: Optional[dict] = None) -> list[str]:
        """fxCheck values for every constrained field (parents too). `only`: field -> Go value to check."""
        out = []
        self.begin_func(T.VOID, None)
        for fd in self.all_fields(name):
            for kind, args in fd.checks:
                if only is not None and fd.name not in only:
                    continue
                value = only[fd.name] if only is not None else f"{obj}.{mangle(fd.name)}"
                a = ", ".join(self.conv(x, T.ANY) for x in args)
                out.append(f"fxCheck{{{_q(fd.name)}, {value}, {_q(kind)}, []any{{{a}}}}}")
        self.fn = None
        return out

    def emit_checks(self, name: str, obj: str) -> None:
        checks = self.field_checks(name, obj)
        if checks:
            self.line(f"\tfxCheckFields({_q(name)}, []fxCheck{{{', '.join(checks)}}})")

    def json_reader(self, t: Ty) -> str:
        """The fxJR reader that turns a JSON value into a field of type t (fx3rt_json.go)."""
        k = t.kind
        if k == "int":
            return "fxJInt"
        if k == "float":
            return "fxJFloat"
        if k in ("bool", "string", "char"):
            return "fxJ" + k.capitalize()
        if k == "any":
            return "fxJAny"
        if k == "maybe":
            return f"fxJMaybe[{self.gt(t.args[0])}]({self.json_reader(t.args[0])})"
        if T.is_seq(t):
            return f"fxJList[{self.gt(T.elem(t))}]({self.json_reader(T.elem(t))})"
        if k == "set":
            return f"fxJSet[{self.gt(T.elem(t))}]({self.json_reader(T.elem(t))})"
        if k == "map" and t.args[0].kind == "string":
            return f"fxJMap[{self.gt(t.args[1])}]({self.json_reader(t.args[1])})"
        if k == "class" and t.name == "Json":
            return "fxJJson"
        if k == "class" and t.name in self.enums:
            return f"fxJEnum[{self.gt(t)}]({t.name}_from, {t.name}_names)"
        if k == "class" and t.name in self.classes:
            return f"fxJClass[{self.gt(t)}]({t.name}_fromJson)"
        raise GoUnsupported(f"reading a {t} from JSON")

    def emit_from_json(self, c: I.ClassDecl, tps: str, targs: str) -> None:
        """C.fromJson(json): every field's type and constraints are checked, and all the problems are reported
        together as one ValidationError (fx3std.Json._fx_read)."""
        name = c.name
        params = self.ctor_params(name)
        fields = {f.name: f for f in self.all_fields(name)}
        self.line(f"func {name}_fromJson{tps}(j *FxJson) *{name}{targs} {{")
        self.ind += 1
        self.line(f"o, p := fxJBegin(j, {_q(name)})")
        got = {}
        self.begin_func(T.VOID, None)
        for k, (pname, pty) in enumerate(params):
            fd = fields.get(pname)
            optional = fd is not None and (fd.default is not None or pty.kind == "maybe" or
                                           (T.is_collection(pty) and pty.kind != "tuple"))
            v, ok = f"v{k}", f"ok{k}"
            got[pname] = (v, ok)
            self.line(f"{v}, {ok} := fxJField(o, {_q(pname)}, {'true' if optional else 'false'}, p, "
                      f"{self.json_reader(pty)})")
            default = self.conv(fd.default, pty) if fd is not None and fd.default is not None else self.zero(pty)
            self.line(f"if !{ok} {{ {v} = {default} }}")
        self.fn = None
        self.line("if p.Len() > 0 {")
        self.line("	checks := []fxCheck{}")
        for pname, (v, ok) in got.items():
            for chk in self.field_checks(name, "", {pname: v}):
                self.line(f"	if {ok} {{ checks = append(checks, {chk}) }}")
        self.line("	fxMoreProblems(p, checks)")
        self.line('	panic(fxValidation("", p))')
        self.line("}")
        args = ", ".join(v for v, _ in got.values())
        self.line(f"return fxFromOutside(func() *{name}{targs} {{ return fxNew_{name}{targs}({args}) }})")
        self.ind -= 1
        self.line("}")

    # ------------------------------------------------------------------ enums
    def emit_enum(self, e: I.EnumDecl) -> None:
        name = e.name
        self.line()
        names = ", ".join(_q(v.name) for v in e.variants)
        if not self.is_payload_enum(name):
            self.line(f"type {name} int64")
            self.line()
            self.line("const (")
            for v in e.variants:
                self.line(f"\t{name}_{v.name} {name} = {v.index}")
            self.line(")")
            self.line(f"var {name}_names = []string{{{names}}}")
            self.line(f"func (this {name}) fxShow() string {{ return \"{name}.\" + {name}_names[this] }}")
            self.line(f"func (this {name}) fxCompare(other any) int {{ return fxCmp3(this < other.({name}), "
                      f"this > other.({name})) }}")
            self.line(f"func {name}_all() *FxList[{name}] {{ return fxListOf[{name}]("
                      + ", ".join(f"{name}_{v.name}" for v in e.variants) + ") }")
            recv = f"(this {name}) "
        else:
            self.line(f"type {name} struct {{")
            self.line("\ttag int64")
            for v in e.variants:
                for fname, fty in v.fields:
                    self.line(f"\t{v.name}_{fname} {self.gt(fty)}")
            self.line("}")
            self.line(f"var {name}_names = []string{{{names}}}")
            self.line(f"func (this *{name}) fxShow() string {{")
            self.line("\tswitch this.tag {")
            for v in e.variants:
                if v.fields:
                    parts = ' + ", " + '.join(f'"{f}=" + fxRepr(this.{v.name}_{f})' for f, _ in v.fields)
                    self.line(f'\tcase {v.index}: return "{name}.{v.name}(" + {parts} + ")"')
            self.line("\t}")
            self.line(f'\treturn "{name}." + {name}_names[this.tag]')
            self.line("}")
            self.line(f"func (this *{name}) fxEqual(other any) bool {{")
            self.line(f"\to, ok := other.(*{name})")
            self.line("\tif !ok || o.tag != this.tag { return false }")
            self.line("\tswitch this.tag {")
            for v in e.variants:
                if v.fields:
                    cmp = " && ".join(f"fxEq(this.{v.name}_{f}, o.{v.name}_{f})" for f, _ in v.fields)
                    self.line(f"\tcase {v.index}: return {cmp}")
            self.line("\t}")
            self.line("\treturn true")
            self.line("}")
            self.line(f"func (this *{name}) fxKey() any {{ return this.fxShow() }}")
            self.line(f"func (this *{name}) fxJsonFields() ([]string, []any) {{")
            self.line("\tswitch this.tag {")
            for v in e.variants:
                names = "".join(f", {_q(f)}" for f, _ in v.fields)
                vals = "".join(f", this.{v.name}_{f}" for f, _ in v.fields)
                self.line(f'\tcase {v.index}: return []string{{"type"{names}}}, []any{{{_q(v.name)}{vals}}}')
            self.line("\t}")
            self.line("\treturn nil, nil")
            self.line("}")
            self.line(f"func (this *{name}) fxCompare(other any) int {{ o := other.(*{name}); "
                      "return fxCmp3(this.tag < o.tag, this.tag > o.tag) }")
            for v in e.variants:
                params = ", ".join(f"{f} {self.gt(t)}" for f, t in v.fields)
                sets = "".join(f", {v.name}_{f}: {f}" for f, _ in v.fields)
                self.line(f"func {name}_{v.name}_new({params}) *{name} {{ return &{name}{{tag: {v.index}{sets}}} }}")
            plain = [v for v in e.variants if not v.fields]
            self.line(f"func {name}_all() *FxList[*{name}] {{ return fxListOf[*{name}]("
                      + ", ".join(f"{name}_{v.name}_new()" for v in plain) + ") }")
            recv = f"(this *{name}) "
        # name / index / raw value / from
        self.line(f"func {recv}fxEnumName() string {{ return {name}_names[{self.enum_tag(name, 'this')}] }}")
        self.line(f"func {recv}fxEnumIndex() int64 {{ return int64({self.enum_tag(name, 'this')}) }}")
        if e.raw is not None:
            rt = self.gt(e.raw)
            vals = ", ".join(self.raw_lit(v.raw, e.raw) for v in e.variants)
            self.line(f"var {name}_raw = []{rt}{{{vals}}}")
            self.line(f"func {recv}fxEnumValue() {rt} {{ return {name}_raw[{self.enum_tag(name, 'this')}] }}")
        self.line(f"func {name}_from(x any) FxMaybe[{self.gt(T.class_ty(name))}] {{")
        self.line(f"\tfor _, v := range {name}_all().Items() {{")
        cond = "fxEq(v.fxEnumValue(), x) || " if e.raw is not None else ""
        self.line(f"\t\tif s, ok := x.(string); {cond}(ok && s == v.fxEnumName()) {{ return fxSome(v) }}")
        self.line("\t}")
        self.line(f"\treturn FxMaybe[{self.gt(T.class_ty(name))}]{{}}")
        self.line("}")
        prev = self.cls
        self.cls = name
        for f in e.methods:
            self.emit_func(f, "", recv=recv, name=mangle(f.name))
        self.cls = prev

    def enum_tag(self, name: str, code: str) -> str:
        return f"{code}.tag" if self.is_payload_enum(name) else code

    def raw_lit(self, v, t: Ty) -> str:
        if isinstance(v, str):
            return _q(v)
        return repr(v)


def _q(s: str) -> str:
    from .names import go_str
    return go_str(s)


# Standard-library types (fx3std) and their Go runtime types.
STD_TYPES = {"Json": "*FxJson", "HttpResponse": "*FxHttpResponse", "Request": "*FxRequest",
             "Response": "*FxResponse", "Server": "*FxServer", "Db": "*FxDb", "ProcessResult": "*FxProcessResult",
             "Time": "FxTime"}
