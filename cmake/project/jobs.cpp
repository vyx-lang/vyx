#include "parallel.h"
#include "memory_gate.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>
#include <string>
#include <map>
#include <cstdlib>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#include <process.h>
#else
#include <unistd.h>
#ifdef __APPLE__
#include <mach/mach.h>
#include <sys/sysctl.h>
#endif
#include <spawn.h>
#include <sys/wait.h>
#include <cerrno>
extern char **environ;
#endif

namespace fs = std::filesystem;
struct Job { std::string output, script; std::vector<std::string> inputs; };
static HostMemory host_memory() {
#ifdef _WIN32
    MEMORYSTATUSEX info{};
    info.dwLength = sizeof(info);
    if (GlobalMemoryStatusEx(&info))
        return {std::min(info.ullAvailPhys, info.ullAvailPageFile), info.ullTotalPhys};
#elif defined(__APPLE__)
    std::uint64_t total = 0;
    size_t size = sizeof(total);
    vm_statistics64_data_t info{};
    mach_msg_type_number_t count = HOST_VM_INFO64_COUNT;
    const auto host = mach_host_self();
    const auto result = host_statistics64(host, HOST_VM_INFO64,
        reinterpret_cast<host_info64_t>(&info), &count);
    mach_port_deallocate(mach_task_self(), host);
    if (result == KERN_SUCCESS && sysctlbyname("hw.memsize", &total, &size, nullptr, 0) == 0)
        return {(std::uint64_t(info.free_count) + info.inactive_count) * vm_kernel_page_size, total};
#elif defined(__linux__)
    std::ifstream info("/proc/meminfo");
    HostMemory memory{};
    std::string key, units;
    std::uint64_t kib;
    while (info >> key >> kib >> units) {
        if (key == "MemTotal:") memory.total = kib * 1024;
        if (key == "MemAvailable:") return {kib * 1024, memory.total};
    }
#endif
    return {};
}
struct Batch {
    std::vector<Job> jobs;
    std::string cmake;
    MemoryGate gate{host_memory};
};
static int launch(const Batch& batch, const Job& job) {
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
static int perform(int index, void *context) {
    auto& batch = *static_cast<Batch*>(context);
    const auto& job = batch.jobs.at(index);
    // A published interface keeps its timestamp when a private edit leaves
    // the API unchanged. Record the last successful check separately.
    const auto checked = fs::u8path(job.script + ".checked");
    bool dirty = !fs::exists(fs::u8path(job.output)) || !fs::exists(checked);
    const auto previous = dirty ? fs::file_time_type::min() : fs::last_write_time(checked);
    for (const auto& input : job.inputs)
        if (!dirty && (!fs::exists(fs::u8path(input)) || fs::last_write_time(fs::u8path(input)) > previous)) dirty = true;
    if (!dirty) return 0;
    if (!batch.gate.enter()) return 1;
    try {
        const auto started = fs::file_time_type::clock::now();
        int status = launch(batch, job);
        if (status == 0) {
            if (!std::ofstream(checked)) throw std::runtime_error("cannot record completed build task");
            fs::last_write_time(checked, started);
        }
        batch.gate.finish(status == 0);
        return status;
    } catch (...) {
        batch.gate.finish(false);
        throw;
    }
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
