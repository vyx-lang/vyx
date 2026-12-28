#include "parallel.h"
#include "memory_gate.h"
#include <filesystem>
#include <atomic>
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

#include "direct_job.h"

namespace fs = std::filesystem;
struct Job {
    std::string output, script;
    std::vector<std::string> inputs;
    std::vector<std::string> side_outputs;
    std::string label;
};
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
    std::atomic<unsigned> executed{0}, reused{0};
    enum class Progress { Legacy, Default, Verbose, Quiet } progress=Progress::Legacy;
    std::uint64_t offset=0,total=0,completed=0,last_reported=0;
    bool native() const { return cmake.empty() || cmake=="--native" || progress!=Progress::Legacy; }
};
static int launch(const Batch& batch, const Job& job,std::string& record_label) {
    if(fs::u8path(job.script).extension()==".task"){
        auto record=direct_job::read(fs::u8path(job.script));
        if(record.side_outputs!=job.side_outputs)throw std::runtime_error("native task outputs differ from graph");
        record_label=record.label;
        return direct_job::run(record,fs::u8path(job.output),batch.progress==Batch::Progress::Legacy);
    }
    if(batch.native())
        throw std::runtime_error("native-only job runner refuses a legacy script");
    // Old cached plans remain isolated from the parent environment, and
    // respect exactly the same nested-worker budget as the native format.
    direct_job::Record record;
    direct_job::Step step{{batch.cmake,"-P",job.script}};
    return direct_job::launch(step,record,true);
}
static bool valid_utf8(const std::string& text) {
    for(std::size_t i=0;i<text.size();){
        const auto first=static_cast<unsigned char>(text[i++]);
        if(first<0x80)continue;
        unsigned code=0,n=0,min=0;
        if(first>=0xc2&&first<=0xdf){code=first&31;n=1;min=0x80;}
        else if(first>=0xe0&&first<=0xef){code=first&15;n=2;min=0x800;}
        else if(first>=0xf0&&first<=0xf4){code=first&7;n=3;min=0x10000;}
        else return false;
        if(n>text.size()-i)return false;
        while(n--){const auto c=static_cast<unsigned char>(text[i++]);if((c&0xc0)!=0x80)return false;code=(code<<6)|(c&63);}
        if(code<min||code>0x10ffff||(code>=0xd800&&code<=0xdfff))return false;
    }
    return true;
}
static std::string safe_label(std::string text) {
    // Plan labels are display text, not a way to forge terminal lines or
    // inject escape sequences. Preserve printable UTF-8 bytes and spaces.
    for(char& c:text)if(static_cast<unsigned char>(c)<32 || c==127)c=' ';
    return text;
}
static void finish_progress(Batch& batch,const Job& job,const std::string& old_label,bool reused) {
    std::lock_guard<std::mutex> lock(direct_job::log_mutex());
    ++batch.completed;
    if(batch.progress==Batch::Progress::Legacy||batch.progress==Batch::Progress::Quiet||
       (reused&&batch.progress==Batch::Progress::Default))return;
    auto label=reused?"Reuse "+job.output:(job.label.empty()?old_label:job.label);
    if(label.empty())label=job.output;
    if(!reused&&batch.progress==Batch::Progress::Verbose&&!old_label.empty()&&label!=old_label)label+=" ("+old_label+")";
    if(direct_job::write_log_locked("["+std::to_string(batch.offset+batch.completed)+"/"+
        std::to_string(batch.total)+"] "+safe_label(std::move(label))+'\n'))
        batch.last_reported=batch.completed;
}
static int perform(int index, void *context) {
    auto& batch = *static_cast<Batch*>(context);
    const auto& job = batch.jobs.at(index);
    bool entered=false;
    try {
    // A published interface keeps its timestamp when a private edit leaves
    // the API unchanged. Record the last successful check separately.
    const auto checked = fs::u8path(job.script + ".checked");
    bool dirty = !fs::is_regular_file(fs::u8path(job.output)) || !fs::exists(checked);
    for(const auto& side:job.side_outputs)
        if(!fs::is_regular_file(fs::u8path(side)))dirty=true;
    const auto previous = dirty ? fs::file_time_type::min() : fs::last_write_time(checked);
    for (const auto& input : job.inputs)
        if (!dirty && (!fs::exists(fs::u8path(input)) || fs::last_write_time(fs::u8path(input)) > previous)) dirty = true;
    if (!dirty) {
        batch.reused.fetch_add(1,std::memory_order_relaxed); finish_progress(batch,job,{},true);return 0;
    }
    if (!batch.gate.enter()) return 1;
        entered=true;
        const auto started = fs::file_time_type::clock::now();
        std::string old_label;
        int status = launch(batch, job, old_label);
        if (status == 0) {
            std::ofstream stamp(checked);stamp.close();
            if (!stamp) throw std::runtime_error("cannot record completed build task");
            fs::last_write_time(checked, started);
            batch.executed.fetch_add(1,std::memory_order_relaxed);
            finish_progress(batch,job,old_label,false);
        }
        batch.gate.finish(status == 0);
        return status;
    } catch (const std::exception& err) {
        if(entered)batch.gate.finish(false);
        direct_job::write_log("native job "+job.output+": "+err.what()+'\n');
        return 1;
    } catch (...) {
        if(entered)batch.gate.finish(false);
        direct_job::write_log("native job "+job.output+": unknown failure\n");
        return 1;
    }
}
static std::uint64_t decimal(const std::string& value) {
    if(value.empty()||value.find_first_not_of("0123456789")!=std::string::npos)
        throw std::runtime_error("invalid native progress count");
    return std::stoull(value);
}
int main(int argc, char** argv) try {
    if (argc != 3 && argc != 4 && argc != 8) return 2;
    const bool progress=argc==8;
    if(progress&&std::string(argv[3])!="--native-progress")return 2;
    Batch batch{{}, argc >= 4 ? argv[3] : ""};
    fs::path report;
    if(progress){
        const std::string mode=argv[4];
        if(mode=="default")batch.progress=Batch::Progress::Default;
        else if(mode=="verbose")batch.progress=Batch::Progress::Verbose;
        else if(mode=="quiet")batch.progress=Batch::Progress::Quiet;
        else return 2;
        batch.offset=decimal(argv[5]);batch.total=decimal(argv[6]);
        if(batch.offset>batch.total)return 2;
        if(std::string(argv[7]).empty())return 2;
        if(std::string(argv[7])!="-")report=fs::u8path(argv[7]);
    }
    std::ifstream plan(fs::u8path(argv[2]));
    if (!plan) return 2;
    std::string line;
    std::map<std::string, int> outputs;
    while (std::getline(plan,line)) {
        if (line.empty()) continue;
        Job job{line, {}, {}};
        if (!std::getline(plan,job.script)) return 2;
        if (batch.native() && fs::u8path(job.script).extension()!=".task") {
            std::cerr<<"native-only job runner refuses a legacy script\n";return 2;
        }
        while (std::getline(plan,line) && !line.empty()) {
            if(line.rfind("@output ",0)==0)job.side_outputs.push_back(direct_job::unhex(line.substr(8)));
            else if(line.rfind("@label ",0)==0){
                if(!job.label.empty())return 2;
                job.label=direct_job::unhex(line.substr(7));
                if(job.label.empty()||!valid_utf8(job.label))return 2;
            }
            else job.inputs.push_back(line);
        }
        if (!outputs.emplace(job.output, static_cast<int>(batch.jobs.size())).second) return 2;
        for(const auto& side:job.side_outputs)
            if(!outputs.emplace(side,static_cast<int>(batch.jobs.size())).second)return 2;
        batch.jobs.push_back(std::move(job));
    }
    if(progress&&batch.jobs.size()>batch.total-batch.offset)return 2;
    if(!report.empty()){
        // Reports are explicit outputs, never aliases of graph inputs. A
        // failed batch must not leave a stale success receipt behind.
        const auto absolute=fs::absolute(report).lexically_normal();
        auto collision=[&](const std::string& path){return fs::absolute(fs::u8path(path)).lexically_normal()==absolute ||
            (fs::exists(report)&&fs::exists(fs::u8path(path))&&fs::equivalent(report,fs::u8path(path)));};
        if(collision(argv[2]))return 2;
        for(const auto& job:batch.jobs){
            if(collision(job.output)||collision(job.script)||collision(job.script+".checked"))return 2;
            for(const auto& side:job.side_outputs)if(collision(side))return 2;
            for(const auto& input:job.inputs)if(collision(input))return 2;
        }
        if(fs::is_symlink(report)||fs::is_directory(report))return 2;
        fs::remove(report);
    }
    std::vector<int> from, to;
    for (int i=0;i<static_cast<int>(batch.jobs.size());++i) {
        std::vector<int> parents;
        for (const auto& input : batch.jobs[i].inputs) {
            auto j=outputs.find(input);
            if(j!=outputs.end())parents.push_back(j->second);
        }
        std::sort(parents.begin(),parents.end());
        parents.erase(std::unique(parents.begin(),parents.end()),parents.end());
        for(auto parent:parents){from.push_back(parent);to.push_back(i);}
    }
    const bool native = batch.native();
    const int status = batch.jobs.empty() ? 0 : vyx_parallel_run(std::stoi(argv[1]), static_cast<int>(batch.jobs.size()),
        static_cast<int>(from.size()),from.data(),to.data(),perform,&batch);
    if (native && status==0) {
        const auto executed=batch.executed.load(std::memory_order_relaxed);
        const auto reused=batch.reused.load(std::memory_order_relaxed);
        if (static_cast<std::size_t>(executed)+reused!=batch.jobs.size()||batch.completed!=batch.jobs.size()) {
            std::cerr<<"native job graph did not complete every task\n"; return 1;
        }
        if(!progress||batch.progress==Batch::Progress::Verbose)
            direct_job::write_log("vyxc: jobs executed "+std::to_string(executed)+", reused "+std::to_string(reused)+'\n');
        if(!report.empty()){
            std::ofstream receipt(report,std::ios::binary|std::ios::trunc);
            receipt<<executed<<'\n'<<reused<<'\n'<<batch.last_reported<<'\n';receipt.close();
            if(!receipt){fs::remove(report);throw std::runtime_error("cannot write native progress report");}
        }
    }
    return status;
} catch(const std::exception& err) { std::cerr<<err.what()<<'\n';return 1; }
