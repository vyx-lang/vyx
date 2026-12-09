#include "frontend.hpp"
#include <map>
#include <optional>
#include <sstream>
#include <vector>

namespace {
struct Parameter { int name, type; };
struct Function {
    int name = 0, result = 0;
    std::vector<Parameter> params;
};
struct Value { int type; std::string operand; };
struct Local { Value value; bool writable; };
struct Call { int name; std::vector<Value> args; };
struct Branch { int alternative, join; bool thenFallsThrough; };
struct Loop { int test, exit; };

std::map<int, Function> functions;
std::map<int, int> constants;
bool firstPass = true;
Function current;
std::vector<Value> values;
std::vector<std::map<int,Local>> scopes;
std::vector<Call> calls;
std::vector<Branch> branches;
std::vector<Loop> loops;
std::ostringstream module, allocations, body;
int nextLabel;
bool reachable;

std::string typeName(int type) { return type == BOOL ? "i1" : "i32"; }
void checkType(int actual, int expected) {
    if (actual != expected) diagnose("expected " + typeName(expected) + ", found " + typeName(actual));
}
std::string fresh() { return "%v" + std::to_string(values.size()); }
int save(int type, std::string operand) {
    values.push_back({type, std::move(operand)});
    return static_cast<int>(values.size()) - 1;
}
int emit(int type, const std::string &operation) {
    std::string result = fresh();
    body << "    " << result << " = " << operation << '\n';
    return save(type, result);
}
void define(int name, Local local) {
    if (!scopes.back().emplace(name, std::move(local)).second)
        diagnose("duplicate local " + spelling(name));
}
const Local *findLocal(int name) {
    for (auto it = scopes.rbegin(); it != scopes.rend(); ++it)
        if (auto found = it->find(name); found != it->end()) return &found->second;
    return nullptr;
}
void checkGlobal(int name) {
    if (functions.contains(name) || constants.contains(name)) diagnose("duplicate declaration " + spelling(name));
}
void label(int n) { body << "  ^bb" << n << ":\n"; reachable = true; }
void jump(int n) { if (reachable) body << "    cf.br ^bb" << n << '\n'; }
void choose(int cond, int yes, int no) {
    Value v = values.at(cond);
    checkType(v.type, BOOL);
    body << "    cf.cond_br " << v.operand << ", ^bb" << yes << ", ^bb" << no << '\n';
}
}

int vx_collecting() { return firstPass; }
int vx_constant_decl(int name, int value) {
    if (firstPass) { checkGlobal(name); constants.emplace(name,value); }
    return 0;
}
int vx_function_start(int name) { current = Function{}; current.name = name; return 0; }
int vx_parameter(int name, int type) {
    for (auto p : current.params) if (p.name == name) diagnose("duplicate parameter " + spelling(name));
    current.params.push_back({name,type});
    return 0;
}
int vx_signature(int type, int native) {
    current.result = type;
    if (firstPass) {
        checkGlobal(current.name);
        if (native) {
            checkType(type, I32);
            for (auto p : current.params) checkType(p.type, I32);
        }
        functions.emplace(current.name,current);
        return 0;
    }
    module << "  func.func " << (native ? "private " : "") << '@' << spelling(current.name) << '(';
    scopes.clear();
    vx_scope_open();
    for (size_t i = 0; i < current.params.size(); ++i) {
        auto p = current.params[i];
        if (i) module << ", ";
        std::string arg = "%arg" + std::to_string(i);
        if (!native) module << arg << ": ";
        module << typeName(p.type);
        define(p.name, {{p.type,arg}, false});
    }
    module << ") -> " << typeName(type);
    if (native) { module << '\n'; return 0; }
    module << " {\n";
    values.clear();
    allocations.str("");
    body.str("");
    nextLabel = 0;
    reachable = true;
    return 0;
}
int vx_function_end() {
    if (reachable) diagnose("missing return in " + spelling(current.name));
    module << allocations.str() << body.str() << "  }\n";
    return 0;
}
int vx_scope_open() { scopes.emplace_back(); return 0; }
int vx_scope_close() { scopes.pop_back(); return 0; }
int vx_statement_start() { if (!reachable) diagnose("unreachable statement"); return 0; }
int vx_literal(int type, int n) {
    std::string text = type == BOOL ? (n ? "true" : "false") : std::to_string(n) + " : i32";
    return emit(type, "arith.constant " + text);
}
int vx_lookup_value(int name) {
    if (const auto *local = findLocal(name)) {
        auto [type, operand] = local->value;
        if (!local->writable) return save(type,operand);
        return emit(type, "memref.load " + operand + "[] : memref<" + typeName(type) + ">");
    }
    if (constants.contains(name)) return vx_literal(I32, constants.at(name));
    diagnose("unknown value " + spelling(name));
}
int vx_bind_local(int name, int type, int value, int kind) {
    Value v = values.at(value);
    checkType(v.type, type);
    if (kind == LET) { define(name,{v,false}); return 0; }
    std::string slot = fresh();
    save(type,slot);
    allocations << "    " << slot << " = memref.alloca() : memref<" << typeName(type) << ">\n";
    define(name,{{type,slot},true});
    return vx_assign_local(name,value);
}
int vx_assign_local(int name, int value) {
    const auto *local = findLocal(name);
    if (!local || !local->writable) diagnose("assignment requires var: " + spelling(name));
    auto v = values.at(value);
    checkType(v.type,local->value.type);
    body << "    memref.store " << v.operand << ", " << local->value.operand
         << "[] : memref<" << typeName(v.type) << ">\n";
    return 0;
}
int vx_call_start(int name) {
    if (!functions.contains(name)) diagnose("unknown function " + spelling(name));
    calls.push_back({name,{}});
    return 0;
}
int vx_call_arg(int value) { calls.back().args.push_back(values.at(value)); return 0; }
int vx_call_end() {
    Call call = std::move(calls.back());
    calls.pop_back();
    const auto &f = functions.at(call.name);
    if (f.params.size() != call.args.size()) diagnose("wrong argument count for " + spelling(f.name));
    std::string args, types;
    for (size_t i = 0; i < f.params.size(); ++i) {
        checkType(call.args[i].type,f.params[i].type);
        if (i) { args += ", "; types += ", "; }
        args += call.args[i].operand;
        types += typeName(call.args[i].type);
    }
    return emit(f.result, "func.call @" + spelling(f.name) + "(" + args + ") : (" + types + ") -> " + typeName(f.result));
}
int vx_binary(int op, int left, int right) {
    const auto a = values.at(left), b = values.at(right);
    checkType(a.type,b.type);
    if (op != EQ && op != NE) checkType(a.type,I32);
    static const std::map<int,std::string> operations{
        {PLUS,"addi"}, {MINUS,"subi"}, {STAR,"muli"}, {SLASH,"divsi"}, {REM,"remsi"},
        {EQ,"cmpi eq,"}, {NE,"cmpi ne,"}, {LT,"cmpi slt,"}, {LE,"cmpi sle,"},
        {GT,"cmpi sgt,"}, {GE,"cmpi sge,"}
    };
    const auto &operation = operations.at(op);
    return emit(operation.starts_with("cmpi") ? BOOL : I32,
                "arith." + operation + " " + a.operand + ", " + b.operand + " : " + typeName(a.type));
}
int vx_if_test(int cond) {
    int yes = nextLabel++, no = nextLabel++, join = nextLabel++;
    branches.push_back({no,join,false});
    choose(cond,yes,no);
    label(yes);
    return 0;
}
int vx_else_start() {
    auto &branch = branches.back();
    branch.thenFallsThrough = reachable;
    jump(branch.join);
    label(branch.alternative);
    return 0;
}
int vx_if_end() {
    auto branch = branches.back();
    branches.pop_back();
    jump(branch.join);
    if (reachable || branch.thenFallsThrough) label(branch.join);
    return 0;
}
int vx_loop_start() {
    int test = nextLabel++, exit = nextLabel++;
    loops.push_back({test,exit});
    jump(test);
    label(test);
    return 0;
}
int vx_loop_test(int cond) {
    int run = nextLabel++;
    choose(cond,run,loops.back().exit);
    label(run);
    return 0;
}
int vx_loop_end() {
    Loop loop = loops.back();
    loops.pop_back();
    jump(loop.test);
    label(loop.exit);
    return 0;
}
int vx_return_value(int id) {
    auto v = values.at(id);
    checkType(v.type,current.result);
    body << "    func.return " << v.operand << " : " << typeName(v.type) << '\n';
    reachable = false;
    return 0;
}
std::string compile_module() {
    vyx_parse();
    rewind_tokens();
    firstPass = false;
    module << "module {\n";
    vyx_parse();
    module << "}\n";
    return module.str();
}
