#pragma once
#include "grammar.hpp"
#include <string>
#include <string_view>

void tokenize(std::string_view source, const std::string &path);
void rewind_tokens();
const std::string &spelling(int id);
[[noreturn]] void diagnose(const std::string &message);
std::string compile_module();
