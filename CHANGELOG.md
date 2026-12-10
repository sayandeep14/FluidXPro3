# Changelog

All notable changes are listed here. Versions follow [VERSIONING.md](VERSIONING.md); the format follows [Keep a Changelog](https://keepachangelog.com).

## [Unreleased]

Milestones M1, "Safe & shippable", and M2, "Real projects" (see [ROADMAP.md](ROADMAP.md)).

### Added
- **Go backend (E-33 Phase 5, step 1):**
  - `fx3c build --target go` / `fx3c run --target go` turn the IR into a Go module, with the runtime in `fx3c/backends/go/rt/`.
  - It covers the core language, concurrency (tasks, groups, channels, select, atomic / locked), and Math, Random, Time, Json, `@derive(json)` with validation, File, Path, Csv, Env and Log.
  - 60 of the 63 conformance cases pass on Go. The 3 that use Db / Http / Server are marked pending (step 2).
  - Backends can now have a build step (`Output.build_command`), and a conformance case can list targets it's `"pending"` on, with the reason.
- **Conformance suite (E-33 Phase 4, E-17):**
  - `conformance/` holds 63 programs with exact expected output, exit codes and stderr; every backend must match them. Run it with `tools/conformance.py --target <lang>|all`.
  - CI runs it for Python in every job, and for every target in a job with the Go / Java / Rust / C++ toolchains.
- **Phases 0–3 gaps closed:**
  - **`TaskPanicked`:** awaiting a task that panicked raises it, and only `catch (TaskPanicked e)` catches it.
  - **`service` blocks in `.fluid` files:** fluidc now accepts them.
  - **Service parameters:** handlers and other functions passed as values can take `@service` parameters, which the program fills in.
  - **`fluid review`:** lists target-specific code under its block.
  - **IR:** lowers loop conditions and `case`s that need statements first.
  - **Prompt:** the model is no longer told that enums and `async` are missing.
- **The IR (E-33, Phase 3):**
  - `fx3c ir file.fx3` prints the typed, desugared form every future backend reads. Copies, failure handling, maybe unwrapping and closure captures are explicit, and built-ins come from a fixed catalogue.
  - A validator checks its invariants.
- **Target-specific code (E-33, Phase 2):**
  - `@native(java = "...")` adds text for one target as written.
  - `@extern name = Native(params) { python = "native/x.py:f"; rust = "..."; }` gives a body per target.
  - `fx3c check --native` lists every use. fluidc rejects model-written native code that the `.fluid` text didn't ask for.
- **Sets keep insertion order, and function values have fixed capture rules (E-33, Phase 2):**
  - `set<T>` prints and loops in the order values were added, on every target. `@unordered` gives the plain, fastest set.
  - A function value made inside `repeat(x in ...)` keeps that step's value (before, in Python, every one saw the last value).
  - `function[<int>|<bool>]` can be written as a parameter or return type, and inside collections.
- **Services, field constraints, JSON and transactions in fx3c (E-33, Phase 2):**
  - `@service` classes are made once, before `main`, with their fields handed over from other services or `@provides` functions. `service(T)` gets one.
  - Field constraints `@range`, `@min`, `@max`, `@length`, `@notEmpty`, `@pattern` and `@email`.
  - `@derive(json)` now works: `X.fromJson(json)` reports every bad field at once as a `ValidationError`, and `x.toJson()`.
  - `@transactional` functions run as one database transaction.
- **Concurrency in fx3c (E-33, Phase 2):**
  - `spawn`, `@async` / `await`, `run(task)`, `all` / `any`, `channel<T>`, `atomic<T>`, and `locked<T>` with `with`.
  - `group { }` (structured concurrency, with `@limit`) and `select { }`.
  - Data races are compile errors: a task may not change a variable it captured unless it is atomic or locked, and can't get `@ref` access to a local. A task's failure must be handled where it is awaited, or where its group ends.
  - In Python each task is a real thread, and tasks get copies of the collections they're given.
- **Generics in fx3c (E-33, Phase 2):**
  - `@generic(T: comparable)` on functions, methods and classes. Built-in constraints (`comparable`, `equatable`, `hashable`, `numeric`, ...) or an interface.
  - Types are worked out from the arguments or the expected type; FX0751 asks for a type when they can't be.
  - `Registry<string, int>` generic classes. Inside a generic body, a `T` value allows only what its constraints give (FX0753, FX0754).
- **Interfaces in fx3c (E-33, Phase 2):**
  - `interface Drawable = Interface { function[<>|<string>] draw; ... }` with required and default methods.
  - `class X = Class(Parent, implements = [Drawable])` must provide every required method with the same signature (FX0746, FX0747).
  - Interface types accept any class that implements them.
- **Enums and patterns in fx3c (E-33, Phase 2):**
  - `enum Color = Enum { Red, Green }`; raw values with `enum<int>` / `enum<string>`; variants that carry fields (`Circle(float radius)`); methods after `;`; `@ordered`.
  - `Color.all()`, `Color.from(...)`, `.name()`, `.index()`, `.value()`.
  - `switch` patterns bind fields (`case(Circle(r) where r > 10)`, `_`). A switch on an enum must cover every variant (FX0514 names the missing ones).
  - Values print as `Shape.Circle(radius=2.0)`. The fluidc reference teaches enums, so the model can use them.
- **fx3 is target-neutral (E-33, Phase 1):**
  - The model no longer sees the target language or its settings, and they are no longer part of `fluid.lock` keys. Changing the target never calls the model, and locks made before this change stay valid.
  - `--target` on `fluid`, `fluidc` and `fx3c` builds for another language for one run; spellings like `golang`, `c++` and `rs` work.
  - Until a language's backend exists, the `.fx3` is still built and checked (FL0210). An unknown target is FL0211.
- **Spec for more target languages (E-33, Phase 0):**
  - `Syntax/targets.fx3`: what is the same on every target and how Go, Java, C++ and Rust express each feature.
  - New constructs in the spec (not compiled yet): `group`, `select`, `@service` / `@provides`, field constraints, `@transactional`, `@native` / `@extern`.
  - `fluid.config.schema.json` accepts `go`, `java` and `rust` and their settings.
  - Changed locks: maps and sets keep insertion order on every target (`@unordered` opts out); references never escape; resources, not memory, are released at a known point.
- **OpenAI and Google models (E-32):**
  - `llm.model` can be a Claude, OpenAI (`gpt-5`, `o3`, ...) or Gemini (`gemini-2.5-pro`, ...) model. The provider is worked out from the name, or set with `llm.provider`. Keys go in `secrets.env`: `OPENAI_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`).
  - Replies are streamed (OpenAI Responses API, Gemini `streamGenerateContent`). A model can think for minutes before writing, and networks cut silent connections. `llm.baseUrl` reaches OpenAI-compatible servers and proxies, through Chat Completions.
  - `fluid model` shows the model in use and which model wrote each block; `fluid model <name>` switches it, keeping the comments in `fluid.config`.
  - `fluid doctor` checks the key of the provider the project uses.
- **Review workflow (E-15):**
  - `fluid review -i` accepts or rejects each model-written block. A rejected block is regenerated with your note.
  - `fluid check --require-reviewed` fails CI while code is unreviewed.
  - `fluid diff` shows hand edits since the last build.
  - `fluidc describe <block>` rewrites a block's text to match its hand edit.
- **Deployment (E-19):**
  - `fluid package` writes `build/package/`: `Dockerfile` (non-root, health check), `app.pyz`, and `.env.example` with names only.
  - Server caps connections at once (`SERVER_MAX_CONNECTIONS`, default 64); above that it answers 503.
- **Scheduling and other programs (E-27):**
  - `Schedule.every(1d, job, at = "21:00")`, `Schedule.run()` and `runPending()`, with saved last runs; `every` blocks are no longer unsupported.
  - `Process.run([program, args...])` never uses a shell, and fluidc allows it only in blocks that ask to run a program.
  - `Function() { ... }` with a body can be passed as a value.
- **Errors point at your source (E-08):** panics, failed tests and server handler crashes end with `(notes.fx3:42, block "to all notes", notes.fluid:22)` instead of pointing at generated Python.
- **Safe-by-default standard library (E-04):**
  - Server:
    - defaults: 1 MB bodies, 30s timeouts, no CORS, a JSON access log, `nosniff`, graceful shutdown on SIGTERM
    - new: `s.limits`, `s.allowOrigins`, `s.requireHeader`, `s.accessLog`; `SERVER_PORT`
  - Db:
    - FX0480: an error when SQL text is built from values
    - new: `db.transaction`, `begin` / `commit` / `rollback`, `db.migrate(folder)`
    - foreign keys are enforced
  - Secrets: values are masked as `****` in print, Log, panics and error responses.
  - Http: TLS is always verified; timeouts must be positive; GET / PUT / DELETE retry with backoff (`retries = 2`).
- **Projects with many files (E-05):**
  - `.fx3` files import each other:
    - `from ./pricing import total, Item;`, `from billing.invoice import render;`, `from ../x import y as z;`
    - fx3c writes one Python module per file, and `--fx3-test` runs every module's tests.
    - New errors FX0315–FX0323: circular imports, private or non-constant imports, statements in an imported file, duplicate class names, and others.
    - `fx3c --root` sets the project folder.
  - `.fluid` files use each other: `uses pricing.fluid`.
    - Used files are built first and share one `fluid.lock`.
    - The model sees their interfaces (signatures only), and a change to an interface regenerates the files that use it.
    - New errors FL0420–FL0424.
- **Open-source files (E-20):**
  - Apache-2.0 `LICENSE`
  - `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `VERSIONING.md`
  - issue and PR templates
- **Sandbox for generated code (E-01):** `fx3c.sandbox`.
  - fluidc's verification runs the generated tests with no network, no secrets, no files outside their folder, no processes, and CPU / memory / time limits.
  - On macOS (`sandbox-exec`) and Linux (`bwrap`), the OS sandbox is added.
  - New settings: `verification.sandbox` and `verification.testTimeout`.
  - New flag: `--trust`.
- **Prompt-injection hardening (E-02):**
  - The system prompt now says the `.fluid` file is data.
  - New `fluidc/guard.py`:
    - Network calls are allowed only in blocks that ask for them.
    - Addresses must come from the source.
    - Secret values in generated code are always rejected.
    - Secrets in the `.fluid` file or config are never sent to the model (FL1110).
  - New setting: `verification.capabilities`.
- **Reproducible builds (E-03):** `fluid.lock` format 2.
  - It records the model and prompt version for every block, plus the toolchain and the verification status.
  - FL0403 warns when blocks were made with another prompt or model; `--refresh` regenerates them.
  - `fluidc lock migrate` upgrades a lock. A lock in a newer format is refused (FL0402).
- **The `fluid` command (E-06):** `new`, `build`, `run`, `test`, `check` (CI: is `fluid.lock` current?), `review`, `doctor`.
- **One package (E-07):**
  - The package is `fluidxpro3` and installs `fluid`, `fluidc` and `fx3c`.
  - fx3c writes a `requirements.txt` next to each generated program.
- **CI (E-21):**
  - GitHub Actions on Linux, macOS and Windows with Python 3.10–3.14
  - ruff, plus a pyright ratchet
  - a test that the generated code is valid Python 3.10
  - a smoke test that installs the wheel
  - nightly fuzzing
  - a release workflow

### Changed
- **Server errors:** a handler's `ValidationError` or `FormatError` (for example, a body that isn't JSON) now answers 400 instead of 500. Other errors answer 500 with `{"error": "internal error"}`: the details go to the log only, where before they were sent to the client.
- **Versions:** `fx3c`, `fluidc` and `fluid` now share one version, 0.3.0. `fx3c.SPEC_VERSION` is 0.2.
- **`fluidc run`** refuses code whose tests were skipped, failed (as warnings) or ran without a sandbox, unless given `--trust`.
- **FL0503** for builds from the lock now lists the actual problems.

### Fixed
- **Found by the Go backend:**
  - The IR now keeps module-level unpacking (`auto [a, b] = pair;` at the top of a file) and a map's `@default` in `modifyAt`.
  - `targets.fx3` said a negative index is an error, against `collections.fx3` (-1 is the last element); corrected.
- **Found by the conformance suite:**
  - `@value` objects are now copied on assignment (they were shared).
  - Error classes that inherit from a built-in error compile again (`message` was listed twice).
  - `await task;` on its own line is no longer read as a declaration.
  - Any expression that gives a function can be called (`adder(10)(1)`, `handlers[0](req)`).
  - `vector<vector<int> @size(3) @init(0)> @size(3)` makes a grid: the inner size was ignored.
- **Server:** when it's full, the 503 is no longer lost on Windows. The connection used to be closed with the request unread, which Windows turns into a reset. It's now closed gently, in the background, so the accept loop isn't slowed. Found by a flaky CI job (Windows, Python 3.10).
- **`--ask` no longer regenerates code.** The ask level was part of each block's lock key, so building with `--ask=soft` and then running `fluid test` called the model again. Now it only decides when to ask. A question assumed at a softer level is asked when a later build needs an answer; keeping the default records it with no model call. Locks made by 0.3.0 at any level stay valid.
- **CI:** `Math.hypot` now has an inspectable signature on Python < 3.14; `fluid doctor` falls back to ASCII marks when the terminal can't print ✓/✗ (Windows cp1252); the generated-code check looks for syntax errors and undefined names only, not style.
- `File.write` and `File.append` no longer turn `\n` into `\r\n` on Windows, so files and `File.size` are the same on every OS.
- The fx3c package now includes `fx3std.py`; before, only editable installs worked.
- The `NoReturn` annotation in the generated runtime (`fx3rt.py`) is now imported.

## [0.2.0] - 2026-10-30

The baseline before the roadmap.

### Added
- **Language spec**:
  - 16 `Syntax/*.fx3` files
  - `FLUID_SPEC.md`
  - `fluid.config` with its JSON schema
- **fx3c 0.2**: `.fx3` → Python.
  - Language and checks: the core language, alias-tolerant types and annotations, the method bank, an English condition mini-grammar, `maybe`, `result`, `@fails`, 64-bit overflow checks, `@test` and `@example`, durations.
  - 14 standard modules: Math, Random, Time, File, Path, Csv, Json, Env, Log, Http, Server, Db, Ai, Email.
- **fluidc 0.1**: `.fluid` → `.fx3` with Claude.
  - Build process: block markers, `fluid.lock`, hand-edit keeping, `pin` / `unpin`, the verify-and-fix loop with fx3c.
  - Settings and checks: ask levels, `rules` / `never` guarantees, custom config keys.
