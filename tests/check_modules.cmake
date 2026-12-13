get_filename_component(stage "${COMPILER}" NAME_WE)
set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/modules/${stage}")
file(MAKE_DIRECTORY "${work}/distribution/artifacts")
set(provider "${SOURCE}/modules/views.vyx")
set(part "${SOURCE}/modules/weights.vyx")
set(client "${SOURCE}/modules/client.vyx")
set(interface "${work}/distribution/artifacts/unrelated-name.vyi")
function(run)
    execute_process(COMMAND ${ARGV} COMMAND_ERROR_IS_FATAL ANY)
endfunction()
function(check_program path)
    execute_process(COMMAND "${path}" RESULT_VARIABLE code)
    if(NOT code STREQUAL "42")
        message(FATAL_ERROR "${path} returned ${code}, expected 42")
    endif()
endfunction()
function(reject source diagnostic)
    file(WRITE "${work}/invalid.vyx" "use app.views;\n${source}\n")
    execute_process(COMMAND "${COMPILER}" "${work}/invalid.vyx" --interface-root "${work}/distribution"
        RESULT_VARIABLE code ERROR_VARIABLE error OUTPUT_QUIET)
    if(code STREQUAL "0" OR NOT error MATCHES "${diagnostic}")
        message(FATAL_ERROR "Expected ${diagnostic}, got ${code}: ${error}")
    endif()
endfunction()
run("${COMPILER}" "${provider}" "${part}" --emit=vyi -o "${interface}")
run("${COMPILER}" "${provider}" "${part}" --emit=obj -o "${work}/provider.o")
run("${COMPILER}" "${client}" --interface-root "${work}/distribution" --emit=obj -o "${work}/client.o")
run("${CLANG}" "${work}/provider.o" "${work}/client.o" "${RUNTIME}" -o "${work}/linked${EXE}")
check_program("${work}/linked${EXE}")
run("${COMPILER}" "${client}" --module-source "${part}" --module-source "app.views=${provider}" --emit=exe -o "${work}/whole${EXE}")
check_program("${work}/whole${EXE}")

# Only the library uses runtime text comparison. Its client has no local
# reason to pull in the runtime when the two modules are built separately.
file(WRITE "${work}/text_library.vyx"
    "module sdk.text; pub fn check(a:&str, b:&str) -> i32 { if (a == b) { return 42; } return 1; }\n")
file(WRITE "${work}/text_client.vyx"
    "module sdk.client; use sdk.text; fn main() -> i32 { return check(\"ok\", \"ok\"); }\n")
run("${COMPILER}" "${work}/text_library.vyx" --emit=vyi -o "${work}/text.vyi")
run("${COMPILER}" "${work}/text_library.vyx" --emit=obj -o "${work}/text.o")
run("${COMPILER}" "${work}/text_client.vyx" --interface "${work}/text.vyi" --link-obj "${work}/text.o"
    --emit=exe -o "${work}/text-client${EXE}")
check_program("${work}/text-client${EXE}")

# Use a separate C++ translation unit to check the module and record namespace
# components, including Itanium prefix substitution in the reference type.
set(target)
if(CMAKE_HOST_WIN32)
    execute_process(COMMAND "${CLANG}" -dumpmachine OUTPUT_VARIABLE triple OUTPUT_STRIP_TRAILING_WHITESPACE COMMAND_ERROR_IS_FATAL ANY)
    string(REGEX REPLACE "-.*$" "" arch "${triple}")
    set(target "--target=${arch}-w64-windows-gnu")
endif()
run("${CLANG}" ${target} -std=c++17 -fno-exceptions -fno-rtti -c "${SOURCE}/modules/caller.cpp" -o "${work}/cpp.o")
file(WRITE "${work}/main.c" "int module_abi_check(void); int main(void) { return module_abi_check(); }\n")
run("${CLANG}" "${work}/main.c" "${work}/provider.o" "${work}/cpp.o" "${RUNTIME}" -o "${work}/cpp${EXE}")
check_program("${work}/cpp${EXE}")

reject([[fn bad() -> &str { let s = String::new(); let v = Slot {text: &s}; return read_slot(&v); }]] "outlives")
reject([[fn bad() -> &str { let s = String::new(); return first(&s, ""); }]] "outlives")
reject([[fn bad() -> i32 { var d = Slot { text: "" }; { let s = String::new(); save(&mut d, &s); } return str_len(d.text); }]] "outlives")
reject([[fn bad() -> i32 { var d = Slot { text: "" }; { let s = String::new(); d.replace(&s); } return str_len(d.text); }]] "outlives")
reject([[fn bad() -> i32 { let s = String::new(); var d = Slot { text: "" };
    save(&mut d, &s); let moved = s; return str_len(d.text); }]] "borrow")
reject([[fn bad() -> i32 { return offset(42); }]] "unknown")
reject([[fn bad(w: Weight) -> i32 { return 0; }]] "unknown")
reject([[static var cache: String = String::new();
fn test(p: *i32) -> i32 {
    let v = &cache; { let object = Notify { log: p }; } return str_len(v);
}]] "call conflicts with borrowed static storage")
file(READ "${interface}" good)
file(WRITE "${interface}" "module app.other;")
reject([[fn f() -> void {}]] "no interface declares module")
file(WRITE "${interface}" "module app.views; use app.views;")
reject([[fn f() -> void {}]] "cyclic module import")
file(WRITE "${interface}" "${good}")

# Check headers without any previously published dependencies.
file(WRITE "${work}/scan.vyx" "/* use fake.module; */ module sample.part;\nuse other.dep; use other.dep;")
execute_process(COMMAND "${COMPILER}" "${work}/scan.vyx" --emit=deps OUTPUT_VARIABLE deps COMMAND_ERROR_IS_FATAL ANY)
string(REPLACE "\r\n" "\n" deps "${deps}")
if(NOT deps STREQUAL "module sample.part\nuse other.dep\n")
    message(FATAL_ERROR "Unexpected dependency header: ${deps}")
endif()
execute_process(COMMAND "${COMPILER}" "${provider}" "${work}/scan.vyx" RESULT_VARIABLE code ERROR_VARIABLE error OUTPUT_QUIET)
if(code STREQUAL "0" OR NOT error MATCHES "module name mismatch")
    message(FATAL_ERROR "Expected mixed module diagnostic, got: ${error}")
endif()

# Two public APIs with the same spellings, installed under unrelated paths.
set(dist "${work}/alias packages")
file(MAKE_DIRECTORY "${dist}/one" "${dist}/elsewhere/deep")
foreach(pkg IN ITEMS north south)
    if(pkg STREQUAL "north")
        set(number 17)
        set(artifact "${dist}/one/opaque.vyi")
    else()
        set(number 25)
        set(artifact "${dist}/elsewhere/deep/moved.vyi")
    endif()
    file(WRITE "${work}/${pkg}.vyx" "module logical.${pkg};
pub const N: i32 = ${number};
pub struct Box { pub n: i32 }
fn secret() -> i32 { return 1; }
pub fn read(v: Box) -> i32 { return v.n; }")
    run("${COMPILER}" "${work}/${pkg}.vyx" --emit=vyi -o "${artifact}")
    run("${COMPILER}" "${work}/${pkg}.vyx" --emit=obj -o "${work}/${pkg}.o")
endforeach()
file(WRITE "${work}/alias.vyx" [[module bridge;
use logical.north as a;
use logical.south as b;
pub fn total<T>(unused: T) -> i32 {
    let x: a::Box = a::Box { n: a::N };
    let y: b::Box = b::Box { n: b::N };
    return a::read(x) + b::read(y);
}
]])
run("${COMPILER}" "${work}/alias.vyx" --interface-root "${dist}" --emit=vyi -o "${dist}/one/facade.vyi")
file(WRITE "${work}/consumer.vyx" [[use bridge as api;
fn main() -> i32 { return api::total(true); }]])
run("${COMPILER}" "${work}/consumer.vyx" --interface "${dist}/one/facade.vyi"
    --interface "${dist}/one/opaque.vyi" --interface "${dist}/elsewhere/deep/moved.vyi"
    --emit=obj -o "${work}/alias.o")
run("${CLANG}" "${work}/alias.o" "${work}/north.o" "${work}/south.o" "${RUNTIME}" -o "${work}/alias${EXE}")
check_program("${work}/alias${EXE}")
function(reject_alias source pattern)
    file(WRITE "${work}/bad-alias.vyx" "${source}")
    execute_process(COMMAND "${COMPILER}" "${work}/bad-alias.vyx" --interface-root "${dist}"
        OUTPUT_QUIET ERROR_VARIABLE error RESULT_VARIABLE code)
    if(code STREQUAL "0" OR NOT error MATCHES "${pattern}")
        message(FATAL_ERROR "Expected ${pattern}, got ${code}: ${error}")
    endif()
endfunction()
reject_alias("use logical.north as a; fn f() -> i32 { return a::secret(); }" "no public declaration")
reject_alias("use logical.north as a; fn f() -> i32 { return N; }" "unknown")
reject_alias("use logical.north as a; use logical.south as a;" "conflicting module alias")
configure_file("${dist}/one/opaque.vyi" "${dist}/duplicate.vyi" COPYONLY)
reject_alias("use logical.north;" "duplicate interface for logical.north")
file(REMOVE "${dist}/duplicate.vyi")

# Namespace prefixes need no interface of their own. File names are unrelated
# to both module identities, and the imported modules share the same suffix.
set(prefix_dir "${work}/prefix packages")
file(MAKE_DIRECTORY "${prefix_dir}")
foreach(prefix IN ITEMS A M)
    if(prefix STREQUAL "A")
        set(value 19)
    else()
        set(value 23)
    endif()
    file(WRITE "${work}/prefix-${prefix}.vyx"
        "module ${prefix}.B.C; pub fn take() -> i32 { return ${value}; }")
    run("${COMPILER}" "${work}/prefix-${prefix}.vyx" --emit=vyi -o "${prefix_dir}/${value}.vyi")
    run("${COMPILER}" "${work}/prefix-${prefix}.vyx" --emit=obj -o "${work}/prefix-${prefix}.o")
endforeach()
file(WRITE "${work}/prefix.vyx" [[use A; use M; use M as other;
fn main() -> i32 { return A.B.C.take() + other.B.C.take(); }]])
run("${COMPILER}" "${work}/prefix.vyx" --interface-root "${prefix_dir}" --emit=obj -o "${work}/prefix.o")
run("${CLANG}" "${work}/prefix.o" "${work}/prefix-A.o" "${work}/prefix-M.o"
    "${RUNTIME}" -o "${work}/prefix${EXE}")
check_program("${work}/prefix${EXE}")
file(WRITE "${work}/prefix.vyx" [[use A; use M; fn main() -> i32 { return B.C.take(); }]])
execute_process(COMMAND "${COMPILER}" "${work}/prefix.vyx" --interface-root "${prefix_dir}"
    RESULT_VARIABLE code ERROR_VARIABLE error OUTPUT_QUIET)
if(code STREQUAL "0" OR NOT error MATCHES "ambiguous module path")
    message(FATAL_ERROR "Expected ambiguous module path, got ${code}: ${error}")
endif()

# Version-qualified calls and declaration aliases survive separate compilation
# and publication of a generic function using the alias from its own module.
set(versions "${work}/versions")
file(MAKE_DIRECTORY "${versions}")
file(WRITE "${work}/sum1.vyx" [[@[version("1.0.0")] module math;
pub fn add(x: i32, y: i32) -> i32 { return x + y; }]])
file(WRITE "${work}/sum2.vyx" [[@[version("2.0.0")] @[variant("beta")] module math;
pub fn add(x: i32, y: i32) -> i32 { return x + y + 3; }]])
foreach(v IN ITEMS 1 2)
    run("${COMPILER}" "${work}/sum${v}.vyx" --emit=vyi -o "${versions}/sum${v}.vyi")
    run("${COMPILER}" "${work}/sum${v}.vyx" --emit=obj -o "${work}/sum${v}.o")
endforeach()
file(WRITE "${work}/versions-facade.vyx" [[module sums;
use math;
use beta = math.add@2.0.0["beta"];
pub fn total<T>(unused: T) -> i32 { return add@1.0.0(3,5) + beta(5,6) + math.add@1.0.0(10,10); }]])
run("${COMPILER}" "${work}/versions-facade.vyx" --interface-root "${versions}" --emit=vyi -o "${versions}/facade.vyi")
file(READ "${versions}/sum2.vyi" version_header)
file(READ "${versions}/facade.vyi" version_facade)
string(FIND "${version_header}" [=[@[version("2.0.0")] @[variant("beta")] module math;]=] header_pos)
string(FIND "${version_facade}" [=[use beta = math.add@2.0.0["beta"];]=] import_pos)
if(header_pos LESS 0 OR import_pos LESS 0 OR version_facade MATCHES "__vyx_v_")
    message(FATAL_ERROR "Versioned interface did not preserve source-level module and import identities")
endif()
file(WRITE "${work}/versions-main.vyx" "use sums; fn main() -> i32 { return total(true); }")
run("${COMPILER}" "${work}/versions-main.vyx" --interface-root "${versions}" --emit=obj -o "${work}/version-client.o")
run("${CLANG}" "${work}/version-client.o" "${work}/sum1.o" "${work}/sum2.o" "${RUNTIME}" -o "${work}/version-client${EXE}")
check_program("${work}/version-client${EXE}")

function(reject_version source diagnostic)
    file(WRITE "${work}/invalid-version.vyx" "${source}")
    execute_process(COMMAND "${COMPILER}" "${work}/invalid-version.vyx" --interface-root "${versions}"
        RESULT_VARIABLE code ERROR_VARIABLE error OUTPUT_QUIET)
    if(code STREQUAL "0" OR NOT error MATCHES "${diagnostic}")
        message(FATAL_ERROR "Expected ${diagnostic}, got ${code}: ${error}")
    endif()
endfunction()
reject_version("use math; fn f() -> i32 { return add(1,2); }" "ambiguous imported name")
reject_version("use a = math.add; fn f() -> i32 { return a(1,2); }" "ambiguous version")
reject_version("use a = math.absent@1.0.0;" "no public declaration")
reject_version("use a = math.add@1.0.1;" "no interface declares module")
reject_version("use a = math.add@1.0.0; fn a() -> i32 { return 1; }" "conflicts with local declaration")

reject_version("module math.__vyx_v_312E302E30_; fn fake() -> i32 { return 1; }" "reserved version identity")
# A function variant and its default can share an identical signature in a single source module.
file(WRITE "${work}/variant-functions.vyx" [=[@[version("4.0.0")] module ops;
pub fn value<T>(unused: T) -> i32 { return 2; }
@[retain] @[variant("fast")] pub fn value<T>(unused: T) -> i32 { return 10; }
@[variant("fast")] pub fn value(unused: i32, more: i32) -> i32 { return unused + more; }
pub fn both() -> i32 { return value@4.0.0(false) + value@4.0.0["fast"](false); }
]=])
file(WRITE "${work}/variant-client.vyx" [=[module variant_view;
use ops;
use fast = ops.value@4.0.0["fast"];
pub fn answer<T>(unused: T) -> i32 {
    return both() + fast(true) + ops.value@4.0.0["fast"](6,4) + value@4.0.0["fast"](true);
}
]=])
file(WRITE "${work}/variant-entry.vyx" "use variant_view; fn main() -> i32 { return answer(true); }")
set(variant_dir "${work}/per-function-variants")
file(MAKE_DIRECTORY "${variant_dir}")
run("${COMPILER}" "${work}/variant-entry.vyx" --module-source "${work}/variant-functions.vyx"
    --module-source "${work}/variant-client.vyx" --emit=exe -o "${work}/variants-source${EXE}")
check_program("${work}/variants-source${EXE}")
run("${COMPILER}" "${work}/variant-functions.vyx" --emit=vyi -o "${variant_dir}/ops.vyi")
run("${COMPILER}" "${work}/variant-functions.vyx" --emit=obj -o "${work}/variant-ops.o")
run("${COMPILER}" "${work}/variant-client.vyx" --interface-root "${variant_dir}" --emit=vyi -o "${variant_dir}/view.vyi")
run("${COMPILER}" "${work}/variant-entry.vyx" --interface-root "${variant_dir}" --emit=obj -o "${work}/variant-entry.o")
run("${CLANG}" "${work}/variant-ops.o" "${work}/variant-entry.o" "${RUNTIME}" -o "${work}/variants-linked${EXE}")
check_program("${work}/variants-linked${EXE}")
file(WRITE "${work}/invalid-variant.vyx" [=[@[version("4.0.0")] module ops;
@[variant("first")] @[variant("second")] fn value() -> i32 { return 2; }
]=])
execute_process(COMMAND "${COMPILER}" "${work}/invalid-variant.vyx" RESULT_VARIABLE invalid ERROR_VARIABLE diagnostic)
if(invalid STREQUAL "0" OR NOT diagnostic MATCHES "duplicate function variant")
    message(FATAL_ERROR "Expected duplicate function variant diagnostic: ${diagnostic}")
endif()
file(READ "${variant_dir}/view.vyi" view)
string(FIND "${view}" [=[use fast = ops.value@4.0.0["fast"];]=] pos)
if(pos LESS 0)
    message(FATAL_ERROR "Function variant alias lost its selector in published interface")
endif()
include("${SOURCE}/check_visibility.cmake")
include("${SOURCE}/check_method_variants.cmake")
include("${SOURCE}/check_reflection.cmake")
include("${SOURCE}/check_field_conversions.cmake")

include("${CMAKE_CURRENT_LIST_DIR}/check_public_contracts.cmake")

file(WRITE "${work}/super_base.vyx" [[module super.base;
pub trait Base { fn read(&self) -> i32; }
]])
file(WRITE "${work}/super_provider.vyx" [[module super.provider;
pub use super.base;
pub trait Derived: Base { fn extra(&self) -> i32 { return 2; } }
pub struct Value { pub n: i32 }
impl Base for Value { fn read(&self) -> i32 { return self.n; } }
impl Derived for Value {}
]])
file(WRITE "${work}/super_client.vyx" [[module super.client;
use super.provider;
fn base(x: &dyn Base) -> i32 { return x.read(); }
fn total(x: &dyn Derived) -> i32 { return base(x) + x.extra(); }
fn main() -> i32 { let v = Value { n: 40 }; return total(&v); }
]])
run("${COMPILER}" "${work}/super_base.vyx" --emit=vyi -o "${work}/distribution/super_base.vyi")
run("${COMPILER}" "${work}/super_provider.vyx" --interface-root "${work}/distribution" --emit=vyi -o "${work}/distribution/super_provider.vyi")
run("${COMPILER}" "${work}/super_provider.vyx" --interface-root "${work}/distribution" --emit=obj -o "${work}/super_provider.o")
run("${COMPILER}" "${work}/super_client.vyx" --interface-root "${work}/distribution" --emit=obj -o "${work}/super_client.o")
run("${CLANG}" "${work}/super_provider.o" "${work}/super_client.o" "${RUNTIME}" -o "${work}/super_linked${EXE}")
check_program("${work}/super_linked${EXE}")
