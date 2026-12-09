#include "toolchain.hpp"
#include "tools_config.hpp"
#include <cerrno>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <random>
#include <stdexcept>
#include <system_error>
#include <vector>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
extern char **environ;
#endif

namespace fs = std::filesystem;
namespace {
class WorkingDirectory {
public:
    fs::path path;
    WorkingDirectory() {
        std::random_device random;
        do { path = fs::temp_directory_path() / ("vyxc-" + std::to_string(random())); }
        while (!fs::create_directory(path));
    }
    ~WorkingDirectory() { std::error_code ec; fs::remove_all(path,ec); }
};
void run(std::vector<std::string> args) {
    std::vector<char *> argv;
#ifdef _WIN32
    // The Microsoft CRT reconstructs a command line from argv.
    // Quote paths with spaces and double trailing backslashes before a closing quote.
    std::string program = args.front();
    for (auto &arg : args) {
        if (arg.find_first_of(" \t") == std::string::npos) continue;
        size_t trailing = arg.size() - arg.find_last_not_of('\\') - 1;
        arg = "\"" + arg + std::string(trailing,'\\') + "\"";
    }
#endif
    for (auto &arg : args) argv.push_back(arg.data());
    argv.push_back(nullptr);
#ifdef _WIN32
    auto status = _spawnvp(_P_WAIT, program.c_str(), argv.data());
    if (status == -1) throw std::system_error(errno,std::generic_category(),program);
    if (status != 0) throw std::runtime_error(program + " failed");
#else
    pid_t pid;
    int rc = posix_spawnp(&pid,argv.front(),nullptr,nullptr,argv.data(),environ);
    if (rc) throw std::system_error(rc,std::generic_category(),args.front());
    int status;
    while (waitpid(pid,&status,0) < 0) {
        if (errno != EINTR) throw std::system_error(errno,std::generic_category(),"waitpid");
    }
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) throw std::runtime_error(args.front() + " failed");
#endif
}
void write_text(const fs::path &path, const std::string &text) {
    std::ofstream file(path,std::ios::binary);
    file.exceptions(std::ios::failbit | std::ios::badbit);
    file << text;
    file.close();
}
}

void write_artifact(const std::string &module, const std::string &format, const std::string &output) {
    if (format == "mlir") {
        if (output.empty()) std::cout << module;
        else write_text(output,module);
        return;
    }
    WorkingDirectory work;
    auto source = (work.path / "source.mlir").string();
    auto lowered = (work.path / "lowered.mlir").string();
    auto llvm = (work.path / "module.ll").string();
    auto native = (work.path / (format == "obj" ? "module.o" : "program.exe")).string();
    write_text(source,module);
    run({MLIR_OPT,source,"--convert-arith-to-llvm","--convert-cf-to-llvm",
         "--finalize-memref-to-llvm","--convert-func-to-llvm","--reconcile-unrealized-casts","-o",lowered});
    run({MLIR_TRANSLATE,"--mlir-to-llvmir",lowered,"-o",llvm});
    if (format == "llvm") { fs::copy_file(llvm,output,fs::copy_options::overwrite_existing); return; }
    std::vector<std::string> command{CLANG, "-Wno-override-module", "-x", "ir", llvm};
#ifdef _WIN32
    // COFF timestamps otherwise make identical parser objects differ on each build.
    command.push_back("-mno-incremental-linker-compatible");
#endif
    if (format == "obj") command.push_back("-c");
    command.insert(command.end(),{"-o",native});
    run(std::move(command));
    fs::copy_file(native,output,fs::copy_options::overwrite_existing);
}
