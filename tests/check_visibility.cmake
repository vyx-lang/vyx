# Exercise each access path against source and the separately published interface.
set(vis_dir "${work}/visibility")
file(MAKE_DIRECTORY "${vis_dir}")
set(vis_api "${vis_dir}/api.vyx")
set(vis_file "${vis_dir}/api.vyi")
file(WRITE "${vis_api}" [[module lib.service;
pub struct Entry { hidden: i32, @[visibility(package)] local: i32, pub visible: i32 }
impl Entry {
    @[vis(package)] fn fetch(&self) -> i32 { return self.local; }
    private fn secret(&self) -> i32 { return self.hidden; }
    pub fn external(&self) -> i32 { return self.secret(); }
}
pub fn make() -> Entry { return Entry { hidden: 1, local: 2, visible: 3 }; }
private static let salt: i32 = 6;
private fn hidden() -> i32 { return salt; }
@[vis(package | friend("partner.client"))] fn pick(value: i32) -> i32 { return value; }
@[vis(friend("partner.client") | package)] fn pick(value: bool) -> i32 { return 42; }
@[vis(package)] const N: i32 = 11;
@[visibility(friend("partner.client") | package & world)] fn shared() -> i32 { return hidden(); }
@[vis(world)] fn value() -> i32 { return hidden(); }
@[vis(package & friend("lib.client"))] type Count = i32;
]])
run("${COMPILER}" "${vis_api}" --emit=vyi -o "${vis_file}")
run("${COMPILER}" "${vis_api}" --emit=obj -o "${vis_dir}/api.o")
function(visibility_probe module imports body expected)
    set(source "${vis_dir}/probe.vyx")
    file(WRITE "${source}" "${ARGV4}module ${module};\n${imports}\nfn main() -> i32 { ${body} }\n")
    foreach(mode IN ITEMS source interface)
        if(mode STREQUAL "source")
            set(args --module-source "${vis_api}")
        else()
            set(args --interface "${vis_file}")
        endif()
        execute_process(COMMAND "${COMPILER}" "${source}" ${args} --emit=obj -o "${vis_dir}/probe.o"
            RESULT_VARIABLE status ERROR_VARIABLE error OUTPUT_QUIET)
        if(expected STREQUAL "allow")
            if(NOT status STREQUAL "0")
                message(FATAL_ERROR "Visibility rejected ${module} in ${mode} mode: ${error}")
            endif()
            if(mode STREQUAL "interface")
                run("${CLANG}" "${vis_dir}/probe.o" "${vis_dir}/api.o" "${RUNTIME}" -o "${vis_dir}/probe${EXE}")
                check_program("${vis_dir}/probe${EXE}")
            endif()
        elseif(status STREQUAL "0" OR NOT error MATCHES "unknown|no public declaration|inaccessible|visibility|not visible")
            message(FATAL_ERROR "Expected visibility failure for ${module} in ${mode} mode: ${status}: ${error}")
        endif()
    endforeach()
endfunction()
visibility_probe(lib.client "use lib.service as s;" "let x: s::Count = s::N; return x + s::shared() + 25;" allow)
visibility_probe(partner.client "use lib.service;" "return shared() + value() + 30;" allow)
visibility_probe(partner.client "use lib.service;" "return shared() + value() + 30;" allow
    [=[@[version("2.0.0")] @[variant("nightly")] ]=])
visibility_probe(partner.client.child "use lib.service;" "return shared();" deny
    [=[@[version("2.0.0")] ]=])
visibility_probe(other.client "use lib.service;" "return value() + 36;" allow)
visibility_probe(other.client "use lib.service;" "return shared();" deny)
visibility_probe(libx.client "use lib.service as s;" "return s::N;" deny)
visibility_probe(lib.sibling "use lib.service as s;" "let x: s::Count = 0; return x;" deny)
visibility_probe(lib.client "use lib.service as s;" "return s::hidden();" deny)
visibility_probe(lib.client "use lib.service;" "let entry = make(); return entry.local + entry.visible + 37;" allow)
visibility_probe(other.client "use lib.service;" "let entry = make(); return entry.local;" deny)
visibility_probe(lib.client "use lib.service;" "let entry = make(); return entry.hidden;" deny)
visibility_probe(other.client "use lib.service;" "let e = Entry { visible: 1, local: 2, hidden: 3 }; return e.visible;" deny)
visibility_probe(lib.client "use lib.service;" "let entry = make(); return entry.fetch() + entry.external() + 39;" allow)
visibility_probe(other.client "use lib.service;" "let entry = make(); return entry.fetch();" deny)
visibility_probe(lib.client "use lib.service;" "let entry = make(); return entry.secret();" deny)
visibility_probe(other.client "use lib.service;" "return salt;" deny)
file(WRITE "${vis_dir}/local.vyx" [[module local.client;
use lib.service;
static let salt: i32 = 36;
fn main() -> i32 { return value() + salt; }
]])
run("${COMPILER}" "${vis_dir}/local.vyx" --module-source "${vis_api}" --emit=exe -o "${vis_dir}/local${EXE}")
check_program("${vis_dir}/local${EXE}")
visibility_probe(partner.client "use lib.service;" "return pick(true);" allow)
file(WRITE "${vis_dir}/overload.vyx" [[module lib.ex;
@[vis(package)] fn pick(n: i32) -> i32 { return n; }
pub fn pick(n: bool) -> i32 { return 0; }
]])
execute_process(COMMAND "${COMPILER}" "${vis_dir}/overload.vyx" OUTPUT_QUIET ERROR_VARIABLE error RESULT_VARIABLE status)
if(status STREQUAL "0" OR NOT error MATCHES "overloads must share visibility")
    message(FATAL_ERROR "Expected overload visibility conflict: ${error}")
endif()
foreach(bad IN ITEMS "@[vis(planet)]" "@[vis(world &)]" "@[vis(package)] pub" "pub private" "@[vis(friend(\"lib..client\"))]" )
    file(WRITE "${vis_dir}/error.vyx" "module invalid;\n${bad} fn f() -> i32 { return 0; }\n")
    execute_process(COMMAND "${COMPILER}" "${vis_dir}/error.vyx" OUTPUT_QUIET ERROR_VARIABLE error RESULT_VARIABLE status)
    if(status STREQUAL "0" OR NOT error MATCHES "visibility|friend module name")
        message(FATAL_ERROR "Expected visibility diagnostic for ${bad}: ${error}")
    endif()
endforeach()
