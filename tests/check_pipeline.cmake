set(dir "${CMAKE_CURRENT_BINARY_DIR}/test-output/pipeline")
file(MAKE_DIRECTORY "${dir}")
file(WRITE "${dir}/orders.vyx" [[
export fn memory_orders(p: *i64, ptr: **i32, v: *i32) -> i64 {
    ptr_atomic_store(p, 1, "release");
    let n = ptr_atomic_load(p, "acquire");
    ptr_atomic_fetch_add(p, 1, "relaxed");
    ptr_atomic_exchange(ptr, v, "acq_rel");
    ptr_atomic_compare_exchange(p, 2, 3, "release");
    ptr_atomic_compare_exchange(ptr, v, null, "acq_rel", "acquire");
    ptr_atomic_fence("acquire");
    ptr_atomic_fence("release");
    ptr_atomic_fence("acq_rel");
    ptr_atomic_fence();
    return n + ptr_atomic_load(p);
}
]])
execute_process(COMMAND "${COMPILER}" "${dir}/orders.vyx" --emit=llvm -O0 -o "${dir}/orders.ll"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${dir}/orders.ll" atomic_ir)
foreach(pattern IN ITEMS "store atomic i64[^\n]* release" "load atomic i64[^\n]* acquire"
        "atomicrmw add[^\n]* monotonic" "atomicrmw xchg[^\n]*ptr [^\n]* acq_rel"
        "cmpxchg [^\n]* release monotonic" "cmpxchg [^\n]* acq_rel acquire"
        "fence acquire" "fence release" "fence acq_rel" "fence seq_cst" "load atomic i64[^\n]* seq_cst")
    if(NOT atomic_ir MATCHES "${pattern}")
        message(FATAL_ERROR "Missing atomic ordering '${pattern}' in ${atomic_ir}")
    endif()
endforeach()
file(CONFIGURE OUTPUT "${dir}/syntax.vyx" CONTENT "/// 文\nfn f(){/** doc */ /* /* nested */ */}" NEWLINE_STYLE LF)
execute_process(COMMAND "${COMPILER}" "${dir}/syntax.vyx" --emit=syntax
    OUTPUT_VARIABLE tree COMMAND_ERROR_IS_FATAL ANY)
foreach(fragment IN ITEMS "doc\t0\t7" "group\t12\t14" "doc\t15\t25" "comment\t26\t44")
    string(FIND "${tree}" "${fragment}" offset)
    if(offset LESS 0)
        message(FATAL_ERROR "Missing syntax span '${fragment}' in ${tree}")
    endif()
endforeach()
set(ast_input [[/// 文
use unresolved.module;
@[platform(windows)] async fn compute(n: i32) -> i32 {
    let v = obj.add(n + 2 * 3);
    return v;
}
]])
file(CONFIGURE OUTPUT "${dir}/ast.vyx" CONTENT "${ast_input}" NEWLINE_STYLE LF)
file(WRITE "${dir}/partial.vyx" "fn missing_close(\n")
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_MLIR_LIBRARY=${dir}/missing-sdk"
    "${COMPILER}" "${dir}/ast.vyx" "${dir}/partial.vyx" --stop-after-parse
    OUTPUT_VARIABLE ast COMMAND_ERROR_IS_FATAL ANY)
string(FIND "${ast_input}" "compute" ast_name)
string(FIND "${ast_input}" "@[platform" ast_start)
string(FIND "${ast_input}" "}" ast_end)
math(EXPR ast_end "${ast_end} + 1")
string(FIND "${ast_input}" "+" ast_plus)
string(FIND "${ast_input}" "*" ast_times)
foreach(fragment IN ITEMS "VYX-AST\t1" "function\t${ast_start}\t${ast_end}\t${ast_name}"
        "parameter\t" "attribute\t" "binding\t" "call\t" "member\t" "return\t" "file\t1\t" "error\t")
    string(FIND "${ast}" "${fragment}" offset)
    if(offset LESS 0)
        message(FATAL_ERROR "Missing AST structure '${fragment}' in ${ast}")
    endif()
endforeach()
if(NOT ast MATCHES "([0-9]+)\t[0-9]+\tbinary\t[0-9]+\t[0-9]+\t${ast_plus}\n")
    message(FATAL_ERROR "Missing addition node with its own source anchor: ${ast}")
endif()
set(ast_addition "${CMAKE_MATCH_1}")
if(NOT ast MATCHES "[0-9]+\t${ast_addition}\tbinary\t[0-9]+\t[0-9]+\t${ast_times}\n")
    message(FATAL_ERROR "Multiplication did not bind more tightly than addition: ${ast}")
endif()
# Retain type syntax even when none of these names can be resolved.
file(WRITE "${dir}/type-tree.vyx" [[
fn choose<'a,T,const N:usize,Ts...>(a:&'a T, args:Ts...) -> [T; N] where T: api.Read + Copy, Ts: Copy;
type Operation = fn_once<'static>(&'static str, *Record<Box<i32>>, [i32; 9 + 2 * 3]) -> (bool, i64);
struct Holder { cb: cfn(*i32) -> i32, flag: bool }
trait Printable: api.View + Copy { type Key = *u8; const Count: i32 = 2 + 1; fn show(&self) -> i32; }
enum Payload<T> { Empty, Pair(fn(T, i32) -> T, [T; 2]), Record { item: *T } }
class Derived<T>: api.Base<([T; 2], T)>, Marker where T: Copy {
    type Item = (T, i32);
    struct Inner<U> { first: T, second: U }
    static var count: i32 = 3;
    virtual fn read(&self) -> i32 { return 1; }
}
struct Wire { @[serde(rename="id")] pub key: *i32 }
extern "dci" { public math.Pair<T> { pub x:T, pub y:T, pub fn get(&self) -> T; } }
impl<T> api.Read for api.Boxed<[T; 2]> {}
impl<T> api.Base<([T; 2], T)> {}
fn apply<Ts...>(v: Ts..., values: (Ts...), item: &dyn Read) -> Ts[0] { let x: matrix<f32,2,3> = data_zeros::<matrix<f32,2,3>>(); return v[0] as Ts[0]; }
fn reflect() { let meta = Type.of(fn([u8; 4]) -> *api.Value); }
fn closure() { let f = [&mut base, offset](n: &i64) -> bool { return true; }; }
parallel async fn shape(x: api.model.Pair<i32, i64>) -> [i32; 2] { return [0, 0]; }
]])
execute_process(COMMAND "${COMPILER}" "${dir}/type-tree.vyx" --emit=ast
    OUTPUT_VARIABLE types COMMAND_ERROR_IS_FATAL ANY)
foreach(kind IN ITEMS type_fn_once lifetime type_borrow type_str type_pointer type_arguments
        type_name type_scalar type_array type_tuple type_cfn type_dyn type_value type_spread)
    if(NOT types MATCHES "\t${kind}\t")
        message(FATAL_ERROR "Missing type node ${kind}")
    endif()
endforeach()
foreach(edge IN ITEMS "function,generics" "generics,lifetime_parameter" "generics,type_parameter"
        "generics,const_parameter" "const_parameter,type_scalar" "type_parameter,type_spread"
        "trait,supertrait" "supertrait,type_name" "function,where" "where,constraint" "constraint,type_name" "impl,generics"
        "record,where" "block,record" "block,type" "type,type_tuple" "member,attribute" "member,type_cfn" "member,type_pointer"
        "record,type_name" "impl,type_name" "type_array,binary" "type_fn_once,type_tuple" "type_borrow,type_dyn"
        "binary,type_name" "function,type_array" "expression,type_arguments" "call,type_fn" "binding,type_name" "lambda,captures" "captures,capture"
        "block,variant" "variant,variant_field" "variant_field,type_fn" "variant_field,type_array" "variant_field,type_pointer"
        "lambda,parameters" "parameters,parameter" "parameter,type_spread" "lambda,type_scalar")
    string(REPLACE "," ";" path "${edge}")
    list(GET path 0 parent)
    list(GET path 1 child)
    string(REGEX MATCHALL "\n[0-9]+\t[0-9]+\t${parent}\t" matches "${types}")
    set(found FALSE)
    foreach(row IN LISTS matches)
        string(REGEX MATCH "[0-9]+" id "${row}")
        if(types MATCHES "\n[0-9]+\t${id}\t${child}\t")
            set(found TRUE)
        endif()
    endforeach()
    if(NOT found)
        message(FATAL_ERROR "Missing type edge ${edge} in ${types}")
    endif()
endforeach()
# The async rewrite must diagnose an invalid return type in the original file.
file(WRITE "${dir}/bad-async-result.vyx" [[module malformed;
async fn wrong(x: i32) -> [i32; ] { return [x, x]; }
]])
execute_process(COMMAND "${COMPILER}" "${dir}/bad-async-result.vyx" --stop-after-sema
    RESULT_VARIABLE status ERROR_VARIABLE diagnostic OUTPUT_QUIET)
if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "bad-async-result[.]vyx:2:33:.*E0101" OR
        NOT diagnostic MATCHES "expected a constant expression")
    message(FATAL_ERROR "Unexpected diagnostic for async result type ${diagnostic}")
endif()
# Long left spines must not be cut off by the nesting guard for groups.
string(REPEAT " - 1" 320 chain)
file(WRITE "${dir}/chain.vyx"
    "const K = 362${chain};\nfn long(n:i32) -> i32 { static_assert(K == 42); return n${chain}; }\n")
execute_process(COMMAND "${COMPILER}" "${dir}/chain.vyx" --stop-after-sema
    OUTPUT_QUIET COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" "${SOURCE}/ast_expressions.vyx" --emit=ast
    OUTPUT_VARIABLE structured COMMAND_ERROR_IS_FATAL ANY)
foreach(kind IN ITEMS match arm argument lambda conditional index array)
    if(NOT structured MATCHES "\t${kind}\t")
        message(FATAL_ERROR "Missing expression node ${kind}")
    endif()
endforeach()
file(WRITE "${dir}/bad-sema.vyx" "fn f()->i32 { return missing(); }\n")
execute_process(COMMAND "${COMPILER}" "${dir}/bad-sema.vyx" --emit=ast
    OUTPUT_QUIET COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" "${dir}/bad-sema.vyx" --stop-after-sema
    RESULT_VARIABLE sema_status ERROR_VARIABLE sema_error)
if(NOT sema_status STREQUAL "1" OR NOT sema_error MATCHES "missing")
    message(FATAL_ERROR "Semantic phase accepted an unresolved call: ${sema_status}, ${sema_error}")
endif()
file(MAKE_DIRECTORY "${dir}/tool paths")
file(WRITE "${dir}/fail-stage.c" "int main(void) { return 7; }\n")
set(failed_tool "${dir}/tool paths/failed-stage.exe")
execute_process(COMMAND "${CLANG}" "${dir}/fail-stage.c" -o "${failed_tool}" COMMAND_ERROR_IS_FATAL ANY)
foreach(tool IN ITEMS VYX_MLIR_LIBRARY VYX_CLANG)
    file(WRITE "${dir}/existing.o" "previous artifact")
    execute_process(COMMAND "${CMAKE_COMMAND}" -E env "${tool}=${failed_tool}"
        "${COMPILER}" "${SOURCE}/native.vyx" -O2 --emit=obj -o "${dir}/existing.o"
        RESULT_VARIABLE status ERROR_VARIABLE diagnostic TIMEOUT 20)
    file(READ "${dir}/existing.o" existing)
    if(NOT status STREQUAL "1" OR NOT diagnostic MATCHES "vyxc:" OR NOT existing STREQUAL "previous artifact")
        message(FATAL_ERROR "Pipeline error in ${tool}: ${status}, ${diagnostic}")
    endif()
    if(tool STREQUAL "VYX_CLANG" AND NOT diagnostic MATCHES "error\\[E0004\\].*exited with status 7")
        message(FATAL_ERROR "Expected a coded tool diagnostic: ${diagnostic}")
    endif()
endforeach()
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_MLIR_OPT=${failed_tool}" "VYX_MLIR_TRANSLATE=${failed_tool}"
    "${COMPILER}" "${SOURCE}/interpolation.vyx" -O2 --emit=exe -o "${dir}/embedded-sdk.exe"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${dir}/embedded-sdk.exe" RESULT_VARIABLE sdk_status)
if(NOT sdk_status STREQUAL "42")
    message(FATAL_ERROR "Embedded MLIR SDK executable returned ${sdk_status}")
endif()
file(WRITE "${dir}/unoptimized.ll" [[define i32 @answer() {
  %slot = alloca i32
  store i32 40, ptr %slot
  %value = load i32, ptr %slot
  %result = add i32 %value, 2
  ret i32 %result
}
]])
set(embedded_opt "${CMAKE_COMMAND}" -E env "VYX_CLANG=${failed_tool}" "VYX_MLIR_OPT=${failed_tool}" "${COMPILER}" opt)
execute_process(COMMAND ${embedded_opt} "${dir}/unoptimized.ll" --passes "function(mem2reg,instcombine)"
    --emit=bc -o "${dir}/optimized.bc" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND ${embedded_opt} "${dir}/optimized.bc" -O0 --emit=llvm -o "${dir}/optimized.ll"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${dir}/optimized.ll" optimized)
if(NOT optimized MATCHES "ret i32 42" OR optimized MATCHES "alloca i32")
    message(FATAL_ERROR "The LLVM SDK did not optimize and round-trip bitcode: ${optimized}")
endif()
file(WRITE "${dir}/input.mlir" [[module {
    func.func @answer() -> i32 {
        %left = arith.constant 40 : i32
        %right = arith.constant 2 : i32
        %sum = arith.addi %left, %right : i32
        return %sum : i32
    }
}
]])
execute_process(COMMAND ${embedded_opt} "${dir}/input.mlir" --emit=mlir -o "${dir}/optimized.mlir"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${dir}/optimized.mlir" mlir_result)
if(NOT mlir_result MATCHES "arith.constant 42" OR mlir_result MATCHES "arith.addi")
    message(FATAL_ERROR "The SDK did not optimize the MLIR input: ${mlir_result}")
endif()
execute_process(COMMAND ${embedded_opt} "${dir}/optimized.mlir" --emit=llvm -o "${dir}/lowered.ll"
    COMMAND_ERROR_IS_FATAL ANY)
file(READ "${dir}/lowered.ll" lowered)
if(NOT lowered MATCHES "ret i32 42")
    message(FATAL_ERROR "The SDK did not translate the optimized MLIR input: ${lowered}")
endif()
execute_process(COMMAND ${embedded_opt} "${dir}/unoptimized.ll" --passes vyx-invalid-pass -o "${dir}/optimized.ll"
    RESULT_VARIABLE opt_status ERROR_VARIABLE opt_error)
file(READ "${dir}/optimized.ll" prior_opt)
if(NOT opt_status STREQUAL "1" OR NOT opt_error MATCHES "vyx-invalid-pass" OR NOT prior_opt STREQUAL optimized)
    message(FATAL_ERROR "Failed LLVM optimization damaged output: ${opt_status}, ${opt_error}")
endif()
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_CLANG=${failed_tool}"
    "${COMPILER}" "${SOURCE}/native.vyx" --llvm-opt=2 --emit=llvm -o "${dir}/in-process.ll"
    COMMAND_ERROR_IS_FATAL ANY)

set(link_dir "${dir}/link paths")
file(MAKE_DIRECTORY "${link_dir}")
file(WRITE "${link_dir}/provider.c" [[
#if defined(_WIN32) && defined(VYX_SHARED)
__declspec(dllexport)
#endif
int link_answer(void) { return 42; }
]])
file(WRITE "${link_dir}/client.vyx" [[extern "C" { fn link_answer() -> i32; }
fn main() -> i32 { return link_answer(); }]])
set(provider "${link_dir}/provider.o")
set(client "${link_dir}/client.o")
set(pic)
if(NOT CMAKE_HOST_WIN32)
    set(pic -fPIC)
endif()
execute_process(COMMAND "${CLANG}" ${pic} -c "${link_dir}/provider.c" -o "${provider}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" "${link_dir}/client.vyx" --emit=obj -o "${client}" COMMAND_ERROR_IS_FATAL ANY)
set(archive "${link_dir}/answer.a")
execute_process(COMMAND "${COMPILER}" link --kind static "${provider}" -o "${archive}" COMMAND_ERROR_IS_FATAL ANY)
set(program "${link_dir}/answer.exe")
execute_process(COMMAND "${COMPILER}" link "${client}" "${archive}" -o "${program}" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" RESULT_VARIABLE answer)
if(NOT answer STREQUAL "42")
    message(FATAL_ERROR "Staged native link returned ${answer}")
endif()
file(SHA256 "${program}" original)
execute_process(COMMAND "${COMPILER}" link "${client}" -o "${program}" RESULT_VARIABLE bad_link)
file(SHA256 "${program}" published)
if(bad_link STREQUAL "0" OR NOT published STREQUAL original)
    message(FATAL_ERROR "Failed native link damaged an existing executable")
endif()
execute_process(COMMAND "${COMPILER}" "${link_dir}/client.vyx" --link-obj "${archive}" --emit=exe -o "${program}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" RESULT_VARIABLE combined)
if(NOT combined STREQUAL "42")
    message(FATAL_ERROR "Source compilation and linking returned ${combined}")
endif()
if(CMAKE_HOST_WIN32)
    set(shared "${link_dir}/answer.dll")
    set(import_library "${link_dir}/answer.lib")
    set(import_option --import-lib "${import_library}")
elseif(CMAKE_HOST_APPLE)
    set(shared "${link_dir}/libanswer.dylib")
    set(import_library "${shared}")
    set(shared_search --link-arg -rpath --link-arg "${link_dir}")
else()
    set(shared "${link_dir}/libanswer.so")
    set(import_library "${shared}")
    set(import_option)
endif()
set(shared_object "${link_dir}/shared-provider.o")
execute_process(COMMAND "${CLANG}" ${pic} -DVYX_SHARED -c "${link_dir}/provider.c" -o "${shared_object}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" link --kind shared "${shared_object}" ${import_option} -o "${shared}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${COMPILER}" link "${client}" "${import_library}" ${shared_search} -o "${program}"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${program}" RESULT_VARIABLE linked_shared)
if(NOT linked_shared STREQUAL "42")
    message(FATAL_ERROR "Shared library consumer returned ${linked_shared}")
endif()

file(WRITE "${dir}/places.vyx" [[fn bump(p:&mut i32)->i32 { *p = *p + 1; return *p; }
fn choose(flag:bool)->i32 {
    var value = 41;
    if(flag){return bump(&mut value);}
    if(2==3){return 37491;}
    return value;
}]])
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_MLIR_LIBRARY=${dir}/missing-sdk"
    "${COMPILER}" "${dir}/places.vyx" --stop-after-sema OUTPUT_VARIABLE typed_mir COMMAND_ERROR_IS_FATAL ANY)
foreach(fragment IN ITEMS "mir fn " "call _Z4bumpRi" ": &mut i32" "project.deref.read" "project.deref.write" "literal 41"
        "source " "site ")
    string(FIND "${typed_mir}" "${fragment}" where)
    if(where LESS 0)
        message(FATAL_ERROR "Missing '${fragment}' in typed MIR: ${typed_mir}")
    endif()
endforeach()
if(NOT typed_mir MATCHES "bind value %v([0-9]+) : i32 place")
    message(FATAL_ERROR "Mutable binding lacks its storage identity: ${typed_mir}")
endif()
set(place "${CMAKE_MATCH_1}")
if(NOT typed_mir MATCHES "borrow.exclusive value %v([0-9]+) : &mut i32 from %v${place}\n")
    message(FATAL_ERROR "Borrow lost its source or result type: ${typed_mir}")
endif()
set(borrow "${CMAKE_MATCH_1}")
if(NOT typed_mir MATCHES "argument %v${borrow} : &mut i32 to %v[0-9]+ index 0")
    message(FATAL_ERROR "Call operand differs from the exclusive borrow: ${typed_mir}")
endif()
foreach(level IN ITEMS 0 1)
    execute_process(COMMAND "${COMPILER}" "${dir}/places.vyx" "--mir-opt=${level}" --emit=mir
        OUTPUT_VARIABLE mir COMMAND_ERROR_IS_FATAL ANY)
    if(NOT mir MATCHES "mir fn " OR NOT mir MATCHES "entry:" OR NOT mir MATCHES "branch %v"
       OR (level EQUAL 0 AND NOT mir MATCHES "literal 37491") OR (level EQUAL 1 AND mir MATCHES "literal 37491"))
        message(FATAL_ERROR "Incorrect MIR for optimization level ${level}: ${mir}")
    endif()
endforeach()
execute_process(COMMAND "${COMPILER}" "${SOURCE}/dynamic.vyx" --emit=mir OUTPUT_VARIABLE typed_mir COMMAND_ERROR_IS_FATAL ANY)
if(NOT typed_mir MATCHES "call.dynamic" OR NOT typed_mir MATCHES "&dyn Meter")
    message(FATAL_ERROR "Missing trait dispatch or erased receiver in MIR")
endif()
file(WRITE "${dir}/join.vyx" [[fn choose(x:i32)->i32 {
    var flag=1; if(x>0){flag=2;}else{flag=2;}
    if(flag==2){return 42;} return 37491;
}]])
file(WRITE "${dir}/memory.vyx" [[@[repr(C)] @[packed(1)] struct Packet { tag: u8, count: i32 }
fn update(p: *i32, data: &mut Packet) -> i32 {
    let old = ptr_atomic_load(p);
    data.count = old + 1;
    ptr_atomic_store(p, data.count + 1);
    return ptr_atomic_load(p);
}
fn main() -> i32 {
    var x = 40;
    var packet = Packet { tag: 7, count: 0 };
    let result = update(ptr_from_ref(&mut x), &mut packet);
    if (packet.count != 41 || packet.tag != 7 || x != 42) { return 1; }
    return result;
}
]])
file(WRITE "${dir}/terminators.vyx" [[fn store(i: usize, dst: &mut i32) -> void {
    let values = [41, 42];
    *dst = values[i];
    return;
}
fn main() -> i32 {
    var n=0;
    store(1,&mut n);
    if (n == 42) { return n; }
    return 0;
}
]])
file(WRITE "${dir}/empty-arms.vyx" [[extern "C" { fn putchar(c:i32)->i32; }
fn spin()->void { for (;;) {} }
fn main()->i32 { if(putchar(65)==0){}else{} return 42; }
]])
foreach(level IN ITEMS 0 2)
    execute_process(COMMAND "${COMPILER}" "${dir}/memory.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=llvm -o "${dir}/memory.ll" COMMAND_ERROR_IS_FATAL ANY)
    file(READ "${dir}/memory.ll" memory)
    foreach(pattern IN ITEMS "load atomic i32, [^\n]*seq_cst, align 4" "store atomic i32 [^\n]*seq_cst, align 4"
                             "load i32, [^\n]*align 1\n" "store i32 [^\n]*align 1\n")
        if(NOT memory MATCHES "${pattern}")
            message(FATAL_ERROR "MIR level ${level} lost a memory attribute matching ${pattern}")
        endif()
    endforeach()
    execute_process(COMMAND "${COMPILER}" "${dir}/memory.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=exe -o "${dir}/memory.exe" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${dir}/memory.exe" RESULT_VARIABLE memory_result TIMEOUT 10)
    if(NOT memory_result STREQUAL "42")
        message(FATAL_ERROR "Unexpected load/store order at MIR level ${level}: ${memory_result}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${dir}/terminators.vyx" "--mir-opt=${level}" --emit=mir
        OUTPUT_VARIABLE terms COMMAND_ERROR_IS_FATAL ANY)
    if(NOT terms MATCHES "  return\n" OR NOT terms MATCHES "  return %v[0-9]+ : i32\n"
       OR NOT terms MATCHES "  unreachable\n" OR NOT terms MATCHES "  branch %v[0-9]+ bb[0-9]+ bb[0-9]+\n")
        message(FATAL_ERROR "Incorrect MIR terminators at level ${level}: ${terms}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${dir}/terminators.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=exe -o "${dir}/terminators.exe" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${dir}/terminators.exe" RESULT_VARIABLE result TIMEOUT 10)
    if(NOT result STREQUAL "42")
        message(FATAL_ERROR "Unexpected result with MIR terminators at level ${level}: ${result}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${dir}/empty-arms.vyx" "--mir-opt=${level}" --emit=mir
        OUTPUT_VARIABLE arms COMMAND_ERROR_IS_FATAL ANY)
    if(NOT arms MATCHES "call putchar" OR (level EQUAL 0 AND NOT arms MATCHES "branch %v")
       OR (level EQUAL 2 AND arms MATCHES "branch %v"))
        message(FATAL_ERROR "Incorrect MIR for empty branches at level ${level}: ${arms}")
    endif()
    if(level EQUAL 2)
        if(NOT arms MATCHES "mir fn _Z4spinv \\{\nentry:\n  goto (bb[0-9]+)\n")
            message(FATAL_ERROR "Missing optimized loop entry: ${arms}")
        endif()
        set(loop_label "${CMAKE_MATCH_1}")
        if(NOT arms MATCHES "\n${loop_label}:\n  goto ${loop_label}\n")
            message(FATAL_ERROR "Empty infinite loop lost its backedge: ${arms}")
        endif()
    endif()
    execute_process(COMMAND "${COMPILER}" "${dir}/empty-arms.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=exe -o "${dir}/arms.exe" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${dir}/arms.exe" RESULT_VARIABLE arms_status OUTPUT_VARIABLE arms_text TIMEOUT 10)
    if(NOT arms_status STREQUAL "42" OR NOT arms_text STREQUAL "A")
        message(FATAL_ERROR "Empty branch condition evaluated incorrectly: ${arms_status}, ${arms_text}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${SOURCE}/mir_flow.vyx" "--mir-opt=${level}" --emit=mir
        OUTPUT_VARIABLE flow COMMAND_ERROR_IS_FATAL ANY)
    if((level EQUAL 0 AND NOT flow MATCHES "literal 37491") OR (level EQUAL 2 AND flow MATCHES "literal 37491"))
        message(FATAL_ERROR "Incorrect conditional constant propagation in MIR at level ${level}: ${flow}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${SOURCE}/mir_flow.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=exe -o "${dir}/flow.exe" COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${dir}/flow.exe" RESULT_VARIABLE flow_status OUTPUT_VARIABLE flow_text TIMEOUT 10)
    if(NOT flow_status STREQUAL "42" OR NOT flow_text STREQUAL "BA")
        message(FATAL_ERROR "MIR level ${level} changed observable behavior: ${flow_status}, ${flow_text}")
    endif()
    execute_process(COMMAND "${COMPILER}" "${dir}/join.vyx" "--mir-opt=${level}" --llvm-opt=0
        --emit=lowered-mlir -o "${dir}/join-${level}.mlir" COMMAND_ERROR_IS_FATAL ANY)
    file(READ "${dir}/join-${level}.mlir" ir)
    if((level EQUAL 0 AND NOT ir MATCHES "37491") OR (level EQUAL 2 AND ir MATCHES "37491|llvm.alloca"))
        message(FATAL_ERROR "unexpected join after MIR optimization level ${level}: ${ir}")
    endif()
endforeach()
set(ENV{VYX_PYTHON} "${dir}/missing-python")
foreach(stage IN ITEMS mlir opt-mlir lowered-mlir llvm asm bc obj exe)
    set(file "${dir}/native.${stage}")
    execute_process(COMMAND "${COMPILER}" "${SOURCE}/native.vyx" -O2 "--emit=${stage}" -o "${file}"
        COMMAND_ERROR_IS_FATAL ANY)
    file(SIZE "${file}" size)
    if(size EQUAL 0)
        message(FATAL_ERROR "Empty ${stage} output")
    endif()
endforeach()
execute_process(COMMAND "${COMPILER}" "${SOURCE}/native.vyx" --emit=cpp -o "${dir}/native.cpp" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${CLANG}" --driver-mode=g++ "${dir}/native.cpp" -o "${dir}/from-cpp.exe" COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${dir}/from-cpp.exe" RESULT_VARIABLE cpp_code OUTPUT_VARIABLE cpp_text)
if(NOT cpp_code STREQUAL "42" OR NOT cpp_text STREQUAL "AB")
    message(FATAL_ERROR "Generated C++ produced '${cpp_text}' and returned ${cpp_code}")
endif()
file(READ "${dir}/native.bc" magic LIMIT 4 HEX)
if(NOT magic STREQUAL "4243c0de" AND NOT magic STREQUAL "dec0170b")
    message(FATAL_ERROR "Invalid LLVM bitcode signature ${magic}")
endif()
execute_process(COMMAND "${TRANSLATE}" --mlir-to-llvmir "${dir}/native.lowered-mlir" -o "${dir}/translated.ll"
    COMMAND_ERROR_IS_FATAL ANY)
execute_process(COMMAND "${dir}/native.exe" RESULT_VARIABLE status OUTPUT_VARIABLE result)
if(NOT status STREQUAL "42" OR NOT result STREQUAL "AB")
    message(FATAL_ERROR "Optimized executable returned ${status}, output '${result}'")
endif()
# A native dependency can define the same symbol as an executable-local
# function, and can call a public Vyx definition from its own object.
file(WRITE "${dir}/linkage.c" [[extern int _Z7visiblei(int);
int _Z6hiddeni(int n) { return n + 1; }
int rt_linkage(int n) { return _Z7visiblei(_Z6hiddeni(n)); }
]])
file(WRITE "${dir}/linkage.vyx" [[extern "C" { fn rt_linkage(n:i32)->i32; }
fn hidden(n:i32)->i32 { return n + 10; }
pub fn visible(n:i32)->i32 { return n + 20; }
fn main()->i32 { return rt_linkage(hidden(11)); }
]])
execute_process(COMMAND "${CLANG}" -c "${dir}/linkage.c" -o "${dir}/linkage.o" COMMAND_ERROR_IS_FATAL ANY)
foreach(level IN ITEMS 0 2)
    execute_process(COMMAND "${CMAKE_COMMAND}" -E env "VYX_RUNTIME=${dir}/linkage.o"
        "${COMPILER}" "${dir}/linkage.vyx" "-O${level}" --emit=exe -o "${dir}/linkage.exe"
        COMMAND_ERROR_IS_FATAL ANY)
    execute_process(COMMAND "${dir}/linkage.exe" RESULT_VARIABLE status)
    if(NOT status STREQUAL "42")
        message(FATAL_ERROR "Executable linkage at O${level} returned ${status}")
    endif()
endforeach()
