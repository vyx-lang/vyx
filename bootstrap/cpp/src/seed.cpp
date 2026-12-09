#include "grammar.hpp"

namespace {
int expression(int minimum);
int statement();

int parse_type() {
    if (vx_accept(I32) != 0) { return I32; }
    vx_need(BOOL);
    return BOOL;
}

int precedence(int op) {
    if (op == EQ) { return 1; }
    if (op == NE) { return 1; }
    if (op == LT) { return 2; }
    if (op == GT) { return 2; }
    if (op == LE) { return 2; }
    if (op == GE) { return 2; }
    if (op == PLUS) { return 3; }
    if (op == MINUS) { return 3; }
    if (op == STAR) { return 4; }
    if (op == SLASH) { return 4; }
    if (op == REM) { return 4; }
    return 0;
}

int parse_call(int name) {
    vx_call_start(name);
    if (vx_accept(RPAREN) != 0) { return vx_call_end(); }
    vx_call_arg(expression(1));
    while (vx_accept(COMMA) != 0) { vx_call_arg(expression(1)); }
    vx_need(RPAREN);
    return vx_call_end();
}

int primary() {
    if (vx_accept(LPAREN) != 0) {
        const int value = expression(1);
        vx_need(RPAREN);
        return value;
    }
    if (vx_accept(MINUS) != 0) {
        const int zero = vx_literal(I32, 0);
        return vx_binary(MINUS, zero, primary());
    }
    if (vx_accept(BANG) != 0) {
        const int zero = vx_literal(BOOL, 0);
        return vx_binary(EQ, zero, primary());
    }
    if (vx_accept(TRUE) != 0) { return vx_literal(BOOL, 1); }
    if (vx_accept(FALSE) != 0) { return vx_literal(BOOL, 0); }
    if (vx_peek() == NUMBER) { return vx_literal(I32, vx_read_number()); }
    const int name = vx_read_name();
    if (vx_accept(LPAREN) != 0) { return parse_call(name); }
    return vx_lookup_value(name);
}

int expression(int minimum) {
    int left = primary();
    while (precedence(vx_peek()) >= minimum) {
        const int op = vx_take();
        const int right = expression(precedence(op) + 1);
        left = vx_binary(op, left, right);
    }
    return left;
}

int condition() {
    vx_need(LPAREN);
    const int value = expression(1);
    vx_need(RPAREN);
    return value;
}

int block() {
    vx_need(LBRACE);
    vx_scope_open();
    while (vx_peek() != RBRACE) { statement(); }
    vx_take();
    vx_scope_close();
    return 0;
}

int statement() {
    vx_statement_start();
    if (vx_peek() == NAME) {
        const int name = vx_read_name();
        if (vx_accept(ASSIGN) != 0) {
            vx_assign_local(name, expression(1));
        } else {
            vx_need(LPAREN);
            parse_call(name);
        }
        return vx_need(SEMI);
    }
    if (vx_accept(IF) != 0) {
        vx_if_test(condition());
        block();
        vx_else_start();
        if (vx_accept(ELSE) != 0) { block(); }
        return vx_if_end();
    }
    if (vx_accept(WHILE) != 0) {
        vx_loop_start();
        vx_loop_test(condition());
        block();
        return vx_loop_end();
    }
    if (vx_accept(RETURN) != 0) {
        vx_return_value(expression(1));
        return vx_need(SEMI);
    }
    const int kind = vx_take();
    if (kind != VAR) {
        if (kind != LET) { return vx_syntax_error(LET); }
    }
    const int name = vx_read_name();
    vx_need(COLON);
    const int ty = parse_type();
    vx_need(ASSIGN);
    vx_bind_local(name, ty, expression(1), kind);
    return vx_need(SEMI);
}

int declaration() {
    if (vx_accept(CONST) != 0) {
        const int name = vx_read_name();
        vx_need(COLON);
        vx_need(I32);
        vx_need(ASSIGN);
        vx_constant_decl(name, vx_read_number());
        return vx_need(SEMI);
    }
    int native = 0;
    if (vx_accept(EXTERN) != 0) { vx_need(C_ABI); native = 1; }
    vx_need(FN);
    vx_function_start(vx_read_name());
    vx_need(LPAREN);
    if (vx_peek() != RPAREN) {
        bool more = true;
        while (more) {
            const int name = vx_read_name();
            vx_need(COLON);
            vx_parameter(name, parse_type());
            more = vx_accept(COMMA) != 0;
        }
    }
    vx_need(RPAREN);
    vx_need(ARROW);
    vx_signature(parse_type(), native);
    if (native == 1) { return vx_need(SEMI); }
    if (vx_collecting() != 0) {
        vx_need(LBRACE);
        int depth = 1;
        while (depth > 0) {
            const int token = vx_take();
            if (token == LBRACE) { depth = depth + 1; }
            if (token == RBRACE) { depth = depth - 1; }
        }
        return 0;
    }
    block();
    return vx_function_end();
}

}

extern "C" int vyx_parse() {
    while (vx_peek() != 0) { declaration(); }
    return 0;
}
