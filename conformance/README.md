# Conformance suite

Every backend must give exactly the same results on these programs: the same output, the same failures and the
same exit code (`Syntax/targets.fx3`, the portability contract). A backend isn't released until it passes all of
them (ROADMAP E-17, E-33 Phase 4).

```sh
python tools/conformance.py                    # Python, every case
python tools/conformance.py --target all       # every target; one without a backend yet is skipped
python tools/conformance.py -k numbers --target go
python tools/conformance.py --list
```

CI runs the suite for Python in every test job (`compilers/fx3c/tests/test_conformance.py`). A separate
`conformance` job installs Go, a JDK, Rust and CMake and runs `--target all` (today: Python and Go; Go builds each
case with `go build`).

## A case

`conformance/<area>/<name>.fx3`, plus:

| File | Holds |
|---|---|
| `<name>.out` | the exact stdout (required) |
| `<name>.json` | optional: `{"exit": 101, "stderr": ["lines it must contain"], "mode": "test", "args": [...], "pending": {"go": "why"}}`. The default is exit 0, stderr not checked, and running the program normally. `"mode": "test"` runs it with `--fx3-test`. |

`"pending"` lists targets that can't pass the case yet, with the reason (today: Go, for Db / Http / Server). They are
reported as pending, not as failures; once a pending case passes, the runner says so, so the entry gets removed.

## Rules

- **Write the expected output from the spec, not from a backend.** Work it out by hand from `Syntax/`, then run
  the case. A difference is a bug to investigate: in the backend, in the spec (then fix the spec and say so in the
  case), or in the case. Use `--update` only for a new case, after checking its output line by line.
- **One rule per case,** with a comment saying which part of the spec it pins down.
- **Deterministic.** No clock, no randomness, no network, and no output that depends on how tasks are scheduled.
  Files only in the current folder (each case runs in its own temporary folder).
- **Panics and exits** say so in `.json`: `{"exit": 101, "stderr": ["panic: ..."]}`.

## Areas

| Area | Pins down |
|---|---|
| `numbers` | 64-bit ints, overflow panics, floor division / modulo, casts, float printing |
| `strings` | characters (not bytes), Unicode, methods, escapes, f-string specs, the print format |
| `collections` | copies vs sharing, insertion order of maps and sets, slices, queries vs actions, sized vectors |
| `maybe` | none-safety, `?.`, `??`, if-bind, unwrapping none (a panic) |
| `errors` | `@fails` / catch order / finally / defer order / `?` / `result<T>`, panics, exit codes |
| `control`, `functions` | loops, switch, defaults and named arguments, closures, captures, examples and tests |
| `classes`, `generics`, `enums` | inheritance, interfaces, `@value` classes, generics and constraints, enums and patterns |
| `concurrency` | results that don't depend on scheduling, channels, groups, select, `TaskPanicked` |
| `services`, `stdlib` | services, JSON, validation, transactions, Math, files |
