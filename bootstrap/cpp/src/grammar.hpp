#pragma once

enum TokenKind {
    NAME = 256,
    NUMBER = 257,
    FN = 258,
    EXTERN = 259,
    C_ABI = 260,
    LET = 261,
    VAR = 262,
    IF = 263,
    ELSE = 264,
    WHILE = 265,
    RETURN = 266,
    I32 = 267,
    BOOL = 268,
    TRUE = 269,
    FALSE = 270,
    CONST = 271,
    ARROW = 272,
    EQ = 273,
    NE = 274,
    LE = 275,
    GE = 276,
    LPAREN = 40,
    RPAREN = 41,
    LBRACE = 123,
    RBRACE = 125,
    SEMI = 59,
    COMMA = 44,
    COLON = 58,
    ASSIGN = 61,
    PLUS = 43,
    MINUS = 45,
    STAR = 42,
    SLASH = 47,
    REM = 37,
    LT = 60,
    GT = 62,
    BANG = 33,
};

extern "C" {
int vx_peek();
int vx_take();
int vx_accept(int arg0);
int vx_need(int arg0);
int vx_read_name();
int vx_read_number();
int vx_syntax_error(int arg0);
int vx_collecting();
int vx_constant_decl(int arg0, int arg1);
int vx_function_start(int arg0);
int vx_parameter(int arg0, int arg1);
int vx_signature(int arg0, int arg1);
int vx_function_end();
int vx_scope_open();
int vx_scope_close();
int vx_statement_start();
int vx_literal(int arg0, int arg1);
int vx_lookup_value(int arg0);
int vx_bind_local(int arg0, int arg1, int arg2, int arg3);
int vx_assign_local(int arg0, int arg1);
int vx_call_start(int arg0);
int vx_call_arg(int arg0);
int vx_call_end();
int vx_binary(int arg0, int arg1, int arg2);
int vx_if_test(int arg0);
int vx_else_start();
int vx_if_end();
int vx_loop_start();
int vx_loop_test(int arg0);
int vx_loop_end();
int vx_return_value(int arg0);
int vyx_parse();
}
