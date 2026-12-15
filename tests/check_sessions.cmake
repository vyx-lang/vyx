set(work "${CMAKE_CURRENT_BINARY_DIR}/test-output/sessions")
file(MAKE_DIRECTORY "${work}")
file(WRITE "${work}/left.vyx" [[fn left() -> i32 { var n = 40; { n += 2; } return step(n, true); }
fn step(n:i32, ok:bool) -> i32 { if (ok) { return n; } return 0; }
fn indirect(f:cfn(i32)->i32, n:i32) -> i32 { return f(n); }
fn widen(n:i32) -> i64 { return n as i64; }
fn nth(p:*i32, i:usize) -> i32 { return p[i]; }
fn skip() -> i32 { var x = 0; for (;; x = 50 + 1) { break; } return x; }
fn bare() -> i32 { var x = 0; for (;;) { break; } return x; }
fn width_id(n:i32) -> i32 { return n; }
fn width_id(n:i64) -> i64 { return n; }
trait Diamond: BranchA + BranchB {}
trait BranchA: Base {}
trait BranchB: Base {}
trait Base { fn id(&self) -> i32; }
]])
file(MAKE_DIRECTORY "${work}/left.vyx.link")
file(WRITE "${work}/left.vyx.link/keep" "existing")
file(WRITE "${work}/right.vyx" "fn right(x: i32) -> i32 { let r = &x; return *r; }\n")
set(program "${CMAKE_CURRENT_BINARY_DIR}/test-sessions${EXE}")
execute_process(COMMAND "${COMPILER}" ${INPUTS} "${ROOT}/tests/compiler_sessions.vyx" --emit=exe -o "${program}"
                COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" "${work}/left.vyx" "${work}/right.vyx"
                COMMAND_ERROR_IS_FATAL ANY)
file(READ "${work}/left.vyx.link/keep" marker)
if(NOT marker STREQUAL "existing")
    message(FATAL_ERROR "Link staging changed an existing directory")
endif()

# Keep the type error in the first input so failure cannot be confused
# with an unrelated diagnostic later in the compiler sources.
function(expect_mixed_symbols name expected actual source)
    file(WRITE "${work}/${name}.vyx" "${source}")
    execute_process(COMMAND "${COMPILER}" "${work}/${name}.vyx" ${INPUTS} --stop-after-sema
                    RESULT_VARIABLE status ERROR_VARIABLE message OUTPUT_QUIET)
    if(NOT status STREQUAL "1" OR NOT message MATCHES "${name}[.]vyx:4:.*E0301" OR
            NOT message MATCHES "${expected}" OR NOT message MATCHES "${actual}")
        message(FATAL_ERROR "Expected incompatible ${expected} and ${actual} IDs, got ${status} ${message}")
    endif()
endfunction()

expect_mixed_symbols(mixed-id TypeAlias FunctionInfo [[module vyxc.core;
use vyxc.buffers;
fn wrong_scope(ids: SymbolTable<TypeAlias>, function: SymbolId<FunctionInfo>) -> void {
    ids.insert(function);
}
]])

# IDs must also remain distinct after a successful lookup, outside insert().
expect_mixed_symbols(mixed-lookup TraitInfo TraitMember [[module vyxc.core;
use vyxc.buffers;
fn wrong_member(info: TraitInfo, name: i32) -> SymbolId<TraitInfo> {
    return info.members.named(name);
}
]])

# A compile-time place cannot be loaded as a runtime local, even in a probe.
expect_mixed_symbols(mixed-binding LocalBinding CtBinding [[module vyxc.core;
use vyxc.buffers;
fn wrong_local(source: SymbolId<CtBinding>, cx: &mut CompilerSession) -> i32 {
    return load_local(source, cx);
}
]])

# A selected overload is a signature, not the group's declaration.
expect_mixed_symbols(mixed-overload OverloadGroup OverloadSignature [[module vyxc.core;
use vyxc.buffers;
fn wrong_overload(group: OverloadGroup) -> SymbolId<OverloadGroup> {
    return group.entries.get(0);
}
]])

# A parameter has an identity distinct from the local slot bound for its body.
expect_mixed_symbols(mixed-parameter FunctionParameter LocalBinding [[module vyxc.core;
use vyxc.buffers;
fn wrong_parameter(params: SymbolTable<FunctionParameter>, slot: SymbolId<LocalBinding>) -> void {
    params.insert(slot);
}
]])

# Metadata read by a backend must keep its own identity across the API.
expect_mixed_symbols(mixed-layout DciLayout DciCallNode [[module vyxc.core;
use vyxc.buffers;
fn wrong_layout(graph: SymbolTable<DciCallNode>, key: i32) -> SymbolId<DciLayout> {
    return graph.named(key);
}
]])

expect_mixed_symbols(mixed-generic GenericParameter LifetimeParameter [[module vyxc.core;
use vyxc.buffers;
fn wrong_bound(life: SymbolId<LifetimeParameter>) -> GenericBound {
    return GenericBound { parameter: life, protocol: 0, slot: 0 };
}
]])

expect_mixed_symbols(mixed-field FieldSyntax VariantField [[module vyxc.core;
use vyxc.buffers;
fn wrong_field(fields: SymbolTable<FieldSyntax>, payload: SymbolId<VariantField>) -> void {
    fields.insert(payload);
}
]])

expect_mixed_symbols(mixed-import DciRecordBinding RecordDeclaration [[module vyxc.core;
use vyxc.buffers;
fn wrong_import(decl: SymbolId<RecordDeclaration>, cx: &mut CompilerSession) -> void {
    dci_read_record_import(decl, cx);
}
]])

expect_mixed_symbols(mixed-method-plan CtMethodPlan MethodInfo [[module vyxc.core;
use vyxc.buffers;
fn wrong_plan(row: SymbolId<CtBinding>, method: SymbolId<MethodInfo>, cx: &mut CompilerSession) -> i32 {
    return ct_run_receiver(row, method, cx);
}
]])
