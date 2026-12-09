#include "frontend.hpp"
#include <algorithm>
#include <charconv>
#include <cstdlib>
#include <iostream>
#include <map>
#include <vector>

namespace {
struct Token { int kind, data, line, column; };
std::vector<Token> tokens;
std::vector<std::string> names;
std::map<std::string, int> identifiers;
std::string filename;
size_t cursor;
const std::map<std::string, int> keywords{
    {"fn",FN}, {"extern",EXTERN}, {"let",LET}, {"var",VAR}, {"const",CONST},
    {"if",IF}, {"else",ELSE}, {"while",WHILE}, {"return",RETURN}, {"i32",I32},
    {"bool",BOOL}, {"true",TRUE}, {"false",FALSE}, {"\"C\"",C_ABI},
    {"->",ARROW}, {"==",EQ}, {"!=",NE}, {"<=",LE}, {">=",GE}
};
bool letter(char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'; }
bool digit(char c) { return c >= '0' && c <= '9'; }
[[noreturn]] void error_at(int line, int column, const std::string &message) {
    std::cerr << filename << ':' << line << ':' << column << ": " << message << '\n';
    std::exit(1);
}
std::string describe(int kind) {
    if (!kind) return "end of file";
    if (kind == NAME) return "identifier";
    if (kind == NUMBER) return "integer";
    if (kind < 128) return std::string(1, static_cast<char>(kind));
    for (const auto &[word, token] : keywords) if (kind == token) return word;
    return "token " + std::to_string(kind);
}
}

void tokenize(std::string_view source, const std::string &path) {
    filename = path;
    size_t pos = 0;
    int line = 1, column = 1;
    auto advance = [&] {
        if (source[pos++] == '\n') { ++line; column = 1; } else { ++column; }
    };
    auto starts = [&](std::string_view word) { return source.substr(pos, word.size()) == word; };
    while (pos < source.size()) {
        char c = source[pos];
        int ln = line, col = column;
        if (c == ' ' || c == '\n' || c == '\t' || c == '\r') { advance(); continue; }
        if (starts("//")) {
            while (pos < source.size() && source[pos] != '\n') advance();
            continue;
        }
        if (starts("/*")) {
            advance(); advance();
            int depth = 1;
            while (depth && pos < source.size()) {
                if (starts("/*")) { ++depth; advance(); advance(); }
                else if (starts("*/")) { --depth; advance(); advance(); }
                else advance();
            }
            if (depth) error_at(ln, col, "unterminated comment");
            continue;
        }
        size_t begin = pos;
        int kind = c, data = 0;
        if (letter(c)) {
            while (pos < source.size() && (letter(source[pos]) || digit(source[pos]))) advance();
            std::string word(source.substr(begin, pos-begin));
            if (keywords.contains(word)) kind = keywords.at(word);
            else {
                kind = NAME;
                auto [it, inserted] = identifiers.emplace(word, static_cast<int>(names.size()));
                if (inserted) names.push_back(word);
                data = it->second;
            }
        } else if (digit(c)) {
            while (pos < source.size() && digit(source[pos])) advance();
            if (std::from_chars(source.data()+begin, source.data()+pos, data).ec != std::errc{})
                error_at(ln, col, "integer exceeds positive i32 literal range");
            kind = NUMBER;
        } else if (starts("\"C\"")) {
            advance(); advance(); advance(); kind = C_ABI;
        } else if (const auto it = keywords.find(std::string(source.substr(pos,2)));
                   it != keywords.end() && !letter(c)) {
            advance(); advance(); kind = it->second;
        } else {
            if (std::string_view("(){};,:=+-*/%<>!").find(c) == std::string_view::npos)
                error_at(ln, col, "unexpected character");
            advance();
        }
        tokens.push_back({kind, data, ln, col});
    }
    tokens.push_back({0, 0, line, column});
}
void rewind_tokens() { cursor = 0; }
const std::string &spelling(int id) { return names.at(id); }
void diagnose(const std::string &message) {
    error_at(tokens[cursor].line, tokens[cursor].column, message);
}
int vx_peek() { return tokens[cursor].kind; }
int vx_take() {
    if (!vx_peek()) diagnose("unexpected end of file");
    return tokens[cursor++].kind;
}
int vx_accept(int kind) { if (vx_peek() != kind) return 0; vx_take(); return 1; }
int vx_syntax_error(int kind) { diagnose("expected " + describe(kind) + ", found " + describe(vx_peek())); }
int vx_need(int kind) { if (!vx_accept(kind)) vx_syntax_error(kind); return 0; }
int vx_read_name() { int id = tokens[cursor].data; vx_need(NAME); return id; }
int vx_read_number() { int n = tokens[cursor].data; vx_need(NUMBER); return n; }
