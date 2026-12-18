# DCI tools

[简体中文](README.zh-CN.md) · [Vyx](../../README.md) · [DCI contract and implementation](../../DCI.md) · [Effect](../../Effect.md) · [Extension guide](EXTENDING.md)

This directory contains producer Adapters, a contract-to-Vyx Converter, validation and encoding,
Active Adapter sessions, and Stub backends. The unified command is
`python tools/dci/dci.py`. Vyxc reads DCIB contracts directly at compile time.

DCI follows the Fact Semantic Ownership System model: the producer owns source-language semantics; the
Consumer uses verified facts for a particular operation and target. Contracts
carry closed ABI facts. Active / Online Adapters can request new facts and
implementation artifacts during a build.

## Unified SDK architecture

SDK 1.1 organizes built-in and third-party implementations through the same
parameter model and registration API. The contract format remains independently versioned at 1.0.

```text
DCI CLI
    → declarative parameters → AdapterRequest
    → AdapterPlugin → producer facts
    → validation / encoding / Stub / artifact delivery
```

| Component | Role |
|---|---|
| `sdk_parameters.py` | Shared parameter concepts and canonical spellings |
| `OptionSpec` / `param()` | Declare shape, aliases, supported languages, and help |
| `AdapterRequest` | Shared input to `build_argv(request)`, `run(request)`, and `doctor(request)` |
| `AdapterPlugin` | Register a producer, parameters, and input rules |
| `CommandPlugin` | Register CLI commands |
| `StubBackendPlugin` | Register Stub compilation strategies |

Declarations merge by `dest`: one concept becomes one parameter. `--compiler`
is canonical; `--cxx`, `--rustc`, and `--zig` are language-specific aliases.
Option ownership also generates cross-language misuse diagnostics. New languages
contribute declarations rather than requiring new core CLI branches.

Discovery loads built-ins, local `plugins/*.py`, and installed-package entry points:
`vyx_dci.adapters`, `vyx_dci.commands`, and `vyx_dci.backends`.

```sh
python tools/dci/dci.py plugins --json
```

This reports SDK/contract versions, registered implementations, and the merged
parameter table with spellings, shapes, and language ownership.
See [EXTENDING.md (Chinese)](EXTENDING.md) for installation and extension examples.

## Requirements and entry points

Use Python 3.10 or later and the producer toolchain for the selected language.
C++ extraction uses Clang as a structured helper and the selected Clang, GCC,
or MSVC compiler as the ABI authority. Rust uses the selected rustc; Zig uses Zig.

Run commands below from the repository root:

```sh
python tools/dci/dci.py --help
python tools/dci/dci.py doctor --language cpp --toolchain clang
python tools/dci/dci.py doctor --language rust
python tools/dci/dci.py plugins
```

On Windows you can also use [dci.cmd](dci.cmd). To install the `vyx-dci` command and validation dependencies in a Python environment, run the following from the repository root. See the [extension guide (Chinese)](EXTENDING.md) for editable installs and the plugin API.

```sh
python -m pip install "./tools/dci[validate]"
vyx-dci --version
```

## Generate and inspect a contract

Start at the repository root with [vyxc](../../README.md#安装-sdk) on your PATH. If you skipped the installation above, run `python -m pip install "jsonschema>=4.18"` for strict validation. Python 3.10 also needs `tomli`. Save the following source as `answer.vyx`. Use fresh names for the generated files.

```vyx
module demo;
export "dci" {
    pub fn answer() -> i32 { return 42; }
}
```

```sh
vyxc answer.vyx --emit=dcib -o answer.dcib
python tools/dci/dci.py validate --strict answer.dcib
python tools/dci/dci.py inspect answer.dcib
python tools/dci/dci.py decode answer.dcib answer.json
python tools/dci/dci.py encode answer.json roundtrip.dcib
python tools/dci/dci.py convert answer.dcib --module native.demo -o binding.vyx
vyxc binding.vyx --emit=vyi -o demo.vyi
vyxc answer.vyx --emit=obj -o answer.o
```

`answer.dcib` describes the ABI. `answer.o` provides the code. The Converter writes a Vyx module with `@[dcib_import(...)]` and `extern "dci"` declarations. Vyxc checks those declarations against the contract when compiling the module. JSON is for inspection and explicit conversion. See the [end-to-end example](../../DCI.md#2-用-vyx-导出并调用两个函数) for linking a client.

### One parameter set

`vyx-dci adapter` has one parameter per concept. The canonical spelling and the
per-language alias select the same value within that language. Use canonical
names for shared concepts; language-specific aliases and options require their
owning language:

| Canonical | Per-language aliases | Meaning |
|---|---|---|
| `--compiler` | `--cxx` (cpp) · `--rustc` (rust) · `--zig` (zig) | producer compiler to run |
| `--compiler-arg` | `--cxx-arg`/`--frontend-arg` (cpp) · `--rustc-arg` (rust) · `--zig-arg` (zig) | one extra argument for it; repeatable |
| `--extractor` | `--clang` (cpp) | structured fact extractor (clang++/clang-cl) |
| `--extractor-arg` | `--clang-arg` (cpp) | one extra argument for the extractor; repeatable |
| `--namespace` | `--crate-name` (rust, zig) | DCI namespace recorded in the contract |
| `-o`/`--output`, `--triplet`/`--target`, `--debug-json`, `--stub-out`, `--artifact` | — | accepted by every language |

Each language also declares what only it understands: C++ adds `--toolchain`,
`--std`, `-j`, `--include`, `-I`, `--project-root`, `--scan-public-root`,
`--cmake-build-path`, `--compile-flags`, `--boundary`; Rust adds `--edition`,
`--deny-rejected`, `--export-active-requests`, `--export-instance`; Zig adds
`--deny-rejected`. Using a parameter that belongs to another language is an
error that names its owner instead of being silently ignored:

```console
$ vyx-dci adapter --language rust tests/dci/ownership.rs --extractor clang++
dci: error: adapter option(s) belong to another language adapter: --extractor (--language cpp); this run is --language rust
```

`vyx-dci plugins --json` prints the merged table (`parameters`), which is exactly
what a plugin declares — see [EXTENDING.md](EXTENDING.md).

### C++ configuration

#### Standalone Adapter and Converter

Substitute your own public headers and output paths in the commands below. The [complete C++ example](../../DCI.md#31-提取普通函数) includes source files, extraction, linking and execution.

```sh
vyx-dci adapter --language cpp include/Api.hpp --toolchain clang -o contracts/Api.dcib
vyx-dci convert contracts/Api.dcib --module native.api --header Api.hpp -o src/native_api.vyx
```

`python tools/dci/dci.py` supplies the same commands without installation.
`converter` and `convertor` are aliases of `convert`. The result is an ordinary
module with `@[dcib_import(...)]` and `extern "dci"`: class identities, public
bases, constructors, destructors, methods, const and virtual signatures remain
visible. Vyx subclasses use these signatures with `override`. The Consumer
cross-checks authored declarations against the original measured contract.
Conversion neither measures nor modifies ABI, ownership or lifecycle facts.
Existing files are preserved unless an explicit conversion uses `--force`.
`--report` records unsupported declarations; `--deny-rejected` makes them fail
conversion. The current automatic declaration surface covers global C++ class
names and representable method/free-function signatures, not every C++ syntax.

Ownership extraction and normalization belong to the Adapter. Scalars, references
and measured lifecycle operations provide some facts automatically. Raw-pointer
retention, transfer and release need authoritative producer semantics or a library
protocol. The Adapter rejects missing facts; the Converter consumes the contract
and never invents ownership. The Qt protocol lives in the Adapter's SDK profile.
Native layout, base adjustments, vtables and ABI symbols are measured from the
producer compiler. Export scope belongs to the author: `--export-type` and
`--export-function` select exact entities; an unfiltered Adapter invocation
explicitly selects the supplied public-header scope. Consumer usage and inline
definitions never select or expand it. Within that scope, representable entities
are emitted with diagnostics for rejected entities. Layout/base dependencies
are measured to validate the selected API.

#### C++ operators

```sh
vyx-dci class-stub contracts/Api.dcib --header include/Api.hpp --class math::Number --compiler clang++ --module native.numbers --output-dir build/numbers
```

The generated module exposes the existing Vyx operator methods for fixed
`noexcept` signatures. Import `native.numbers`, construct values with
`new_Number(...)`, and write `a + b`, `a += b` or `a == b`. The Stub binds
free operators to the left operand, including friends found through ADL. When
selecting Adapter exports explicitly, list free operators with
`--export-function`, for example `math::operator-`. Link the generated object
with the Vyx caller and the original C++ implementation.

An object returned by value is owned and destroyed by its Vyx wrapper.
Assignment methods update the native left operand and return `void`. Describe
the source ownership in the contract when the C++ assignment returns a reference.
A borrowed scalar result such as `operator[]` or `operator*` can carry the
following producer guarantee. If the mutable overload is the only one, both
reads and writes use it with an exclusive receiver.
C++23 static subscripts and calls also use `a[i]` and `a(...)`.

```cpp
/* dci-ownership
{"math::Number::operator[](int) const":{"return":"borrow","borrow_from":"receiver"}}
dci-ownership-end */
```

Plain `convert` directs operator bindings to `class-stub`. C++-specific
forms use explicit methods. For example, `pre_increment()` and
`post_increment()` invoke the two increment overloads. `logical_and`,
`logical_or`, `comma`, `address_of`, `arrow`, `member_pointer`, and
`await_operand` invoke their native operators. Conversion methods use names
such as `to_bool()`, and C++23 subscripts with multiple arguments use
`index_at` or `index_at_mut`. Calls to `logical_and` and `logical_or`
evaluate both operands. Vyx logical operators retain short-circuit evaluation.

`compare_three_way` preserves standard C++ comparison categories as
`CppOrdering`, including `Unordered`. Relational operators use synthesized
methods when the corresponding native overload is absent.

Scalar/null default arguments are declaration facts on the original signature.
The Converter emits supported defaults in Vyx; the Consumer supplies them at
the call site and still calls the original native symbol. Built-in constant
expressions and enum constants are evaluated by the producer compiler. Unknown
or dynamic defaults require an explicit argument, with a diagnostic; they never
create a shortened-signature wrapper. `cpp_include` names original API headers.
Defaults expanded by a different frontend or configuration are also rejected
as call-site defaults; the native signature remains available with explicit arguments.

#### Preparing a library during a project build

Use [project hooks](../../docs/projects.md#包构建脚本与缓存) to run the Adapter with the target headers, flags and libraries. A checked-in binding can be compiled directly against the resulting contract. Rerun the Converter when updating declarations.

- [std:logger](../../stdlib/logger/README.md) ships [its declarations](../../stdlib/logger/native/bindings.vyx) and [prepares the spdlog contract and template instances](../../stdlib/logger/build/prepare.vyx) at build time.
- [std:cacao](../../stdlib/cacao/README.md) selects native classes and operations in [member tables](../../stdlib/cacao/build/device.toml). Its [bindings](../../stdlib/cacao/native/bindings.vyx) use `dci_feature` for SDK-specific declarations.

The standalone [`cpp-import` tool](cpp_auto_import.py) reads its own `[target.app]`, `dci_imports` and `[dci.import.name]` configuration. Run `python tools/dci/dci.py cpp-import --help` for its inputs. The Vyx project driver reads `[targets.app]` and invokes declared build hooks. It does not automatically run `cpp-import`.

| Option | Purpose |
|---|---|
| `--toolchain clang\|gcc\|msvc` | Select the compiler that determines ABI facts |
| `--compiler` (`--cxx`) | Select its executable |
| `--extractor` (`--clang`) | Select the structured extraction helper |
| `--triplet` | Select the target; `--target` is a compatibility alias |
| `-I`, `--std` | Include paths and language standard |
| `--extractor-arg`, `--compiler-arg` | Extra helper or selected-compiler arguments |
| `--cmake-build-path` | Read build flags from `compile_commands.json` |
| `--compile-flags` | Read a flag file or append an inline flag |

Example for a Linux GCC producer, replacing the header and build paths with
those of the library being adapted:

```sh
python tools/dci/dci.py adapter --language cpp include/Api.hpp --toolchain gcc --compiler g++ --triplet linux_x64 --cmake-build-path cmake-build-release -o contracts/Api.dcib
```

Use `--compile-flags=-DFEATURE_ON=1` for an inline flag that begins with `-`.
The underscore forms `--cmake_build_path` and `--compile_flags` are also accepted.

Layout, symbol identity, and aggregate lowering must describe the selected
producer and artifact. Compiler version strings record provenance; they are
not a requirement that the consuming compiler have the same version.

### Rust configuration

The [ownership fixture](../../tests/dci/ownership.rs) targets x86-64 Linux and Windows MSVC. Use rustc with its standard library and a Clang that can read its LLVM bitcode. On Windows the output archive can also be named `owners.lib`.

```sh
python tools/dci/dci.py adapter --language rust tests/dci/ownership.rs --namespace owners --compiler rustc --native-lib-out owners.a --deny-rejected -o owners.dcib
python tools/dci/dci.py validate --strict owners.dcib
python tools/dci/dci.py convert owners.dcib --module test.owners -o owners.vyx
```

The Adapter measures native calls and public records with rustc. [Rust owners](../../DCI.md#rust-所有者) covers `Drop`, `Box<T>`, `Arc<T>` and `MaybeUninit<T>`. Regenerate the contract and matching archive when changing the target or producer ABI.

For a [Cargo dependency in Vyx.toml](../../DCI.md#vyx-项目导入-cargo-库), `vyxc build` selects the package, extracts the contract, generates bindings and links the archive. For explicit builds, pass `--manifest-path`, `--package` and `--item`. Cargo handles `--features`, `--no-default-features`, `--locked` and `--offline`. `--cargo-build-info` records build inputs, environment and native link requirements. Keep the adjacent `cargo-target/` cache separate for each target and dependency.

For `&mut MaybeUninit<T>` outputs the Adapter finds writers in the resolved Cargo graph. Inspect `source.cargo.output_writers` in the debug JSON. Standalone rustc builds may pass `--helper-rlib`. See [cross-crate writes](../../tests/dci_rust_outputs.py) and [incremental builds](../../tests/project_cargo.py).

The Converter generates DCI records for representable Rust structs with public
fields and trivial destruction. It follows measured field offsets for default
Rust layout. A Vyx module can add inherent methods with `impl Reading { ... }`
or implement a Vyx trait with `impl Rank for Reading { ... }`. These extensions
work across `.vyi` interfaces. The imported contract governs layout and
destruction.

Unclosed generic definitions are not concrete ABI exports. Data-carrying enums,
missing lifecycle evidence for `Drop`, and signatures the Adapter cannot verify
remain subject to rejection. Open-generic requests use the separate build-time
path below.

## Direct native members

For x86-64 Windows MSVC, x86-64 Linux or Android arm64, pass the original headers and one or more
`--member-api selection.toml` options to the Clang C++ Adapter. See the
[independent C++ test](../../tests/dci_members.py) and the
[Cacao selection](../../stdlib/cacao/build/device.toml). The adapter compiles
selected member expressions against the headers. Review selections as trusted
producer source. An empty expression calls the named member directly.

`[shared]` selects shared owners and `[values]` selects native values.
Use `Type::method` for static calls, `Type.method` to borrow a receiver and
`Type!method` to borrow it exclusively. A class parameter defaults to a
shared loan. Use `out:&mut Type` for a mutable loan. Returned class values
own their storage. Moves transfer destruction and an explicit `clone()`
of a shared owner acquires a new reference.

The [schema](schema/dci-1.0.schema.json) shares `parameterOwnership` and
`returnOwnership` across functions and members. The validator also checks
the selected profile. The adapter emits `owned` for class results
whose destruction passes to the caller. Readers accept the legacy spelling
`own` only for these results. Scalars and void results use `copy`.

In `native-members-v1`, `item:move Ticket` consumes a Vyx owner even if
the native call throws. `peer:share Host` accepts `&Host` for a `[shared]`
type and acquires a separate strong reference. The default call forwards
both as rvalues. A custom expression can use `std::move(item)` explicitly.

Omit `dst:out Ticket` from the Vyx arguments. The adapter zero-initializes
scalars and default-constructs native owners when possible. For a type
without a default constructor, the C++ method receives an empty
`std::optional<T>&` in the final allocation and calls `emplace`. Once every
output is present, the adapter transfers only the owner pointers. The native
address stays stable even when Vyx moves the owner. This also works when
both the copy and move constructors are deleted. A missing output yields
`Err(-5)`.

For an API taking a live `T&` or `T*`, set an initializer for each class
output that needs one. For example, use
`"Host::Fill(dst:out Parcel, n:i32)" = { out_init = { dst = "test::Parcel(n)" } }`.
Initializers run in parameter order and may refer to inputs. The optional
`expr` entry selects a custom call, such as `test::Host::Fill(&dst,n)`.
For immovable objects, use a prvalue of the same type, as in
`"Host::Init(item:out Pinned, n:i32)" = { out_init = { item = "test::Pinned(n)" } }`.

The success payload contains the non-void return first, then all outputs in declaration order.
Zero results yield `()`, a single result is unwrapped and multiple results form
a tuple. All results are delivered together. Exceptions produce `Err(-3)`
and empty shared results produce `Err(-4)`. Each output tracks its own
construction state. Failure releases the completed results, even if the
method populated the outputs out of order. Rebuild the contract, bitcode
and consumer together when updating an existing binding.
See the [selection](../../tests/dci/ownership.toml)
and [client](../../tests/dci/ownership.vyx).

For a native API that performs placement new through `T*` or `void*`, select
uninitialized, aligned storage for the named `[values]` outputs:

```toml
"Host::Place(first:out Pinned, second:out Pinned, third:out Pinned, mode:i32) -> i32" = { out_place = ["first", "second", "third"] }
```

Pass `--placement-source` once per translation unit, including separately
compiled helpers. The adapter uses Clang and the matching libclang to locate
construction sites after preprocessing. When producing `api.dcib`, compile
each listed source with Clang and `-ivfsoverlay dci-api.placement.json`.
The linker checks that every listed object used the overlay. Keep the generated
`.placement.*.cpp` files private to the build directory. They contain producer
source and expanded headers. Regenerate them after source, header or
preprocessing changes. Native method signatures stay intact.

Each completed construction is matched to the current call by address and
native type. The [fixture](../../tests/dci/placement.cpp) uses pointer aliases,
a [template helper in a different file](../../tests/dci/placement_helper.cpp),
nested macros and qualified `std::construct_at` calls. If the helper throws
after construction, cleanup runs in reverse completion order. Tracking
requires a unique entry definition and single-object construction on the
calling thread. Construct each output at most once and leave its destruction
to the owner. Code in unlisted objects cannot be observed.

For prebuilt objects, `out_place = { dst = "flag" }`
exposes an initially false `dci_live_dst` in `expr` for the library's own
completion flag. Use `{ dst = "success" }` only if normal return guarantees a
live object and an exception leaves none. Raw bytes cannot reveal whether a
constructor completed. See the [independent compilation test](../../tests/dci_member_ownership.py).

Keep the generated bitcode alongside the DCIB during compilation. Validate the
contract and run the Converter to generate typed member declarations. Vyxc
expands the expressions before object emission, including at `-O0`. Link the
original library and its C++ runtime. The executable requires neither the
contract nor the bitcode at runtime.

To check in one binding for several SDK configurations, place optional class or
method declarations inside `@[dci_feature("read")] { ... }` within the DCI block.
Pass `--member-feature read=on` or `--member-feature read=off` to the Adapter
alongside the selections for that SDK. Vyxc checks all active signatures and
rejects undeclared feature names. See the [Cacao binding](../../stdlib/cacao/native/bindings.vyx).

## C++ shared objects and native values

Use `project-cpp --header demo.hpp --namespace demo --prefix demo_instances --output-dir out demo.toml` to instantiate selected C++ operations. Review the TOML expressions as trusted producer source. The command writes `api.hpp` and `instances.cpp`. Compile the latter as C++20, then measure the header with the C++ Adapter and `--artifact` pointing to the object or archive. Run strict validation and the Converter on the resulting DCIB. Link the object or archive along with the original library.

Each `[calls.name]` specifies an expression in `call`, optional `args` such as `["object:Base"]`, and an optional `result`. The producer stores `Base` as `std::shared_ptr<demo::Base>`. An argument of type `Base?` accepts a null handle. A `[values]` entry such as `Numbers = "std::vector<int>"` selects native value storage. Use `init` and `fields` for value-initialized descriptors and member assignments.

Operations return zero on success and write results through the final output argument. Copy the thread-local `last_dci_error()` message on failure. Keep raw handles internal and call the corresponding `release_Type` once for each successful object or value result. The [standalone test](../../tests/dci_projection.py) covers virtual dispatch, exceptions, shared lifetime and use after removing the contract.

Repeat `--header` to include multiple headers in order. Locals declared in `init` can use types defined in `[values]`. The optional `before` array runs expressions after field assignments and before `call`, for example to check native status codes or populate output parameters.

## Open generics and Active Adapters

An Active / Online Adapter is a fact-production mode of the Adapter.
“Online” means callable during a build, not a network service.

```text
Vyx call site → closed request → producer constraint checking / instantiation
             → verified facts + implementation artifact → native link
```

The producer performs overload selection, trait/concept checking, template
instantiation, or monomorphization. Vyx does not reproduce those language rules.
Representation-compatible types can be admitted for supported operations;
the path does not perform a universal object-layout conversion.

### Function requests and record layouts

1. Declare the complete fields, methods and generic signatures inside `extern "dci"`.
2. Use `vyxc ... --emit=dci-requests -o calls.tsv` to collect instantiated signatures, native symbols and record layouts at the Vyx call sites. Consumer-defined `@[repr(C)]` types must meet the [layout requirements](../../DCI.md#33-谁完成实例化).
3. Run `python tools/dci/dci.py close-functions --help` for the required arguments. The producer compiler checks constraints, instantiates the implementations and verifies the measured layouts.
4. Link the resulting object or static library with the client and the producer runtime.

The [Pair example](../../DCI.md#32-在-vyx-中声明记录和方法) shows the full command sequence. [Open-function tests](../../tests/dci_open_functions.py) cover C++ and Rust, type packs and invalid layouts. `dci_close_instances.py` is a separate utility. The current driver emits the explicit `dci-requests` format.

### Protocol and artifact APIs

| Module | Responsibility |
|---|---|
| `active_protocol.py` | Queries, resolutions, environment identity, entity/request/bundle keys |
| `active_cpp.py`, `active_rust.py` | Producer sessions and semantic checks |
| `artifact_bundle.py` | Content validation, deterministic manifests, atomic publication |
| `stub_backend.py` | External `emit` / `compile` command protocol |

The Active Adapter modules are Python APIs, not additional CLI subcommands.
Bundles bind facts to implementation artifacts and dependencies. A failed
materialization must not publish partial output.

## Lifecycle, failure, and Stub behavior

See [direct native members](#direct-native-members) for transfer, sharing and output rules. The [C++ override tests](../../tests/dci_classes.py) use `class-stub` to create a native subclass. The [multilanguage tests](../../tests/dci_multilanguage.py) use `rust-trait-stub` to route trait calls back to Vyx. Build the Stub with the producer toolchain and link its implementation.

The default boundary forbids unwinding. Shared C++ unwinding requires compatible contract facts and a matching `--dci-unwind` ABI on x86-64 Windows MSVC or Linux. See [exception handling and cleanup](../../DCI.md#56-异常与非本地控制流). The independent validator can check cross-module obligation graphs. Direct consumption rejects nonempty graphs and profiles requiring graph validation.

## Tools and validation

The [schema](schema/dci-1.0.schema.json) describes the contract structure. [dcib.py](dcib.py) encodes and decodes the container. [dci_validate.py](dci_validate.py) validates producer facts. [Vyxc](../../compiler/dci) checks the specific target, signature, layout and lifecycle used by the program. Verify the linked result against an independently compiled producer.

After [configuring a build](../../docs/build.md), list the tests available for the host and run the DCI and Cargo suites.

```sh
ctest --test-dir build -N -R '^(language[.]dci_|build[.](cargo|logger|cacao)$)'
ctest --test-dir build --output-on-failure -R '^(language[.]dci_|build[.]cargo$)'
```

The [regression map](../../DCI.md#7-排错与回归) describes the fixtures. See [Cacao](../../stdlib/cacao/README.md) and [logger](../../stdlib/logger/README.md) for optional hardware and source dependencies.
