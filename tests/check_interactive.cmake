execute_process(COMMAND "${COMPILER}" jit "${SOURCE}/native.vyx" RESULT_VARIABLE status OUTPUT_VARIABLE output)
if(NOT status STREQUAL "42" OR NOT output STREQUAL "AB")
    message(FATAL_ERROR "jit returned ${status} with output '${output}'")
endif()
set(input "${CMAKE_CURRENT_BINARY_DIR}/test-output/repl-input")
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/test-output")
set(args_program "${CMAKE_CURRENT_BINARY_DIR}/test-output/jit-args.vyx")
file(WRITE "${args_program}" [[fn main() -> i32 {
    let args = getArgs();
    print("argc=${args.0}");
    return args.0;
}]])
execute_process(COMMAND "${COMPILER}" jit "${args_program}" -- "a b" ""
    RESULT_VARIABLE status OUTPUT_VARIABLE output)
if(NOT status STREQUAL "3" OR NOT output STREQUAL "argc=3")
    message(FATAL_ERROR "jit argument forwarding returned ${status} with output '${output}'")
endif()
set(pointer_program "${CMAKE_CURRENT_BINARY_DIR}/test-output/jit-pointer.vyx")
file(WRITE "${pointer_program}" [[module jit_pointer;
use std.core;
fn main() -> i32 {
    let owner = Rc<Box<i32>>::new(Box<i32>::new(42));
    let observer = owner.downgrade();
    return match observer.upgrade() { case Some(shared) => *shared.get().get(), default => 1 };
}]])
execute_process(COMMAND "${COMPILER}" jit "${pointer_program}"
    --module-source "${SOURCE}/../stdlib/core/Pointer.vyx" RESULT_VARIABLE status)
if(NOT status STREQUAL "42")
    message(FATAL_ERROR "jit smart pointers returned ${status}")
endif()
file(WRITE "${input}" "fn twice(x:i32)->i32{return x*2;}\nmissing(0)\ntwice(21)\n:quit\n")
execute_process(COMMAND "${COMPILER}" repl INPUT_FILE "${input}" OUTPUT_VARIABLE output
    ERROR_VARIABLE diagnostic COMMAND_ERROR_IS_FATAL ANY)
if(NOT output STREQUAL "42\n")
    message(FATAL_ERROR "unexpected repl output '${output}'\n${diagnostic}")
endif()
