#include "src/frontend.hpp"
#include "src/toolchain.hpp"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>

int main(int argc, char **argv) {
    try {
        std::string source, output, emit = "mlir";
        for (int i = 1; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg == "--help" || arg == "help") {
                std::cout << "vyxc SOURCE [--emit=mlir|llvm|obj|exe] [-o OUTPUT]\n";
                return 0;
            }
            if (arg == "-o" && i+1 < argc) output = argv[++i];
            else if (arg.starts_with("--emit=")) emit = arg.substr(7);
            else if (!arg.starts_with('-') && source.empty()) source = arg;
            else throw std::runtime_error("unexpected argument: " + arg);
        }
        if (source.empty()) throw std::runtime_error("expected a Vyx source file (see --help)");
        if (emit != "mlir" && emit != "llvm" && emit != "obj" && emit != "exe")
            throw std::runtime_error("unknown output format: " + emit);
        if (emit != "mlir" && output.empty()) throw std::runtime_error("native and LLVM output require -o PATH");
        if (!output.empty() && std::filesystem::exists(output) && std::filesystem::equivalent(source,output))
            throw std::runtime_error("output would overwrite source");
        std::ifstream input(source, std::ios::binary);
        if (!input) throw std::runtime_error("cannot open " + source);
        std::ostringstream contents;
        contents << input.rdbuf();
        tokenize(contents.str(),source);
        write_artifact(compile_module(),emit,output);
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "vyxc: " << e.what() << '\n';
        return 1;
    }
}
