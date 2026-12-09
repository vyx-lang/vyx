#include "parallel.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>
#include <string>
#include <map>
#include <cstdlib>
#ifdef _WIN32
#include <process.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <cerrno>
extern char **environ;
#endif

namespace fs = std::filesystem;
struct Job { std::string output, script; std::vector<std::string> inputs; };
struct Batch { std::vector<Job> jobs; std::string cmake; };
static int perform(int index, void *context) {
    const auto& batch = *static_cast<Batch*>(context);
    const auto& job = batch.jobs.at(index);
    bool dirty = !fs::exists(job.output);
    for (const auto& input : job.inputs)
        if (!fs::exists(input) || (!dirty && fs::last_write_time(input) > fs::last_write_time(job.output))) dirty = true;
    if (!dirty) return 0;
#ifdef _WIN32
    // _spawnv concatenates the argument vector verbatim on Windows.
    const std::wstring cmake = fs::u8path(batch.cmake).wstring();
    const std::wstring script = L"\"" + fs::u8path(job.script).wstring() + L"\"";
    const std::wstring program = L"\"" + cmake + L"\"";
    const wchar_t *args[] = {program.c_str(), L"-P", script.c_str(), nullptr};
    return _wspawnv(_P_WAIT, cmake.c_str(), args) == 0 ? 0 : 1;
#else
    const char *args[] = {batch.cmake.c_str(), "-P", job.script.c_str(), nullptr};
    pid_t child;
    if (posix_spawn(&child, args[0], nullptr, nullptr, const_cast<char**>(args), environ)) return 1;
    int status;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return 1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
#endif
}
int main(int argc, char** argv) try {
    if (argc != 4) return 2;
    std::ifstream plan(fs::u8path(argv[2]));
    if (!plan) return 2;
    Batch batch{{}, argv[3]};
    std::string line;
    std::map<std::string, int> outputs;
    while (std::getline(plan,line)) {
        if (line.empty()) continue;
        Job job{line, {}, {}};
        if (!std::getline(plan,job.script)) return 2;
        while (std::getline(plan,line) && !line.empty()) job.inputs.push_back(line);
        if (!outputs.emplace(job.output, static_cast<int>(batch.jobs.size())).second) return 2;
        batch.jobs.push_back(std::move(job));
    }
    std::vector<int> from, to;
    for (int i=0;i<static_cast<int>(batch.jobs.size());++i) {
        for (const auto& input : batch.jobs[i].inputs) {
            auto j=outputs.find(input);
            if (j!=outputs.end()) { from.push_back(j->second); to.push_back(i); }
        }
    }
    if (batch.jobs.empty()) return 0;
    return vyx_parallel_run(std::stoi(argv[1]), static_cast<int>(batch.jobs.size()),
        static_cast<int>(from.size()),from.data(),to.data(),perform,&batch);
} catch(const std::exception& err) { std::cerr<<err.what()<<'\n';return 1; }
