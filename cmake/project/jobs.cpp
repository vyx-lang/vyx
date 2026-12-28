#include "parallel.h"
#include "memory_gate.h"
#include "../../stdlib/time/monotonic.h"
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
    bool force=false, has_preparation=false;
    std::uint64_t prepared_ns=0;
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
    std::uint64_t offset=0,total=0,completed=0,last_reported=0,executed_ns=0,reused_ns=0;
    bool color=false;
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
// All timed phases use the actual native clock exported by std.time.
static std::uint64_t now_ns() {
    const auto value=vyx_time_monotonic_nanos();
    if(value==UINT64_MAX)throw std::runtime_error("std.time monotonic clock unavailable");
    return value;
}
static std::uint64_t elapsed_ns(std::uint64_t started) {
    const auto ended=now_ns();return ended>=started?ended-started:0;
}
static std::string duration_ms(std::uint64_t ns) {
    auto fraction=std::to_string(ns/1000%1000);
    return std::to_string(ns/1000000)+"."+std::string(3-fraction.size(),'0')+fraction+" ms";
}
struct ProgressConsole {
    bool color=false;
#ifdef _WIN32
    HANDLE console=INVALID_HANDLE_VALUE;DWORD saved=0;bool changed=false;
#endif
    explicit ProgressConsole(std::string mode,bool scoped_children) {
        if(mode.empty()){if(const char* env=std::getenv("VYX_COLOR");env&&*env)mode=env;else mode="auto";}
        if(mode!="never"&&mode!="always"&&mode!="auto")throw std::runtime_error("invalid native progress color mode");
        if(const char* no=std::getenv("NO_COLOR");no&&*no)mode="never";
        // Do not put presentation options into task records/cache identities.
        // This process owns child tool launch; its own environment is private.
        if(scoped_children){
#ifdef _WIN32
            const wchar_t* value=mode=="always"?L"always":mode=="never"?L"never":L"auto";
            if(!SetEnvironmentVariableW(L"VYX_COLOR",value))throw std::runtime_error("cannot set child diagnostic color");
#else
            if(setenv("VYX_COLOR",mode.c_str(),1)!=0)throw std::runtime_error("cannot set child diagnostic color");
#endif
        }
        if(mode=="never")return;
        const bool forced=mode=="always";
        if(!forced){if(const char* term=std::getenv("TERM");term&&std::string(term)=="dumb")return;}
#ifdef _WIN32
        console=GetStdHandle(STD_ERROR_HANDLE);
        if(console!=INVALID_HANDLE_VALUE&&console&&GetConsoleMode(console,&saved)){
            const DWORD enabled=saved|ENABLE_PROCESSED_OUTPUT|ENABLE_VIRTUAL_TERMINAL_PROCESSING;
            if(enabled==saved)color=true;
            else if(SetConsoleMode(console,enabled)){changed=true;color=true;}
        } else color=forced; // IDE/explicit ANSI-capable redirected stream.
#else
        color=forced||isatty(STDERR_FILENO)!=0;
#endif
    }
    ~ProgressConsole(){
#ifdef _WIN32
        if(changed)SetConsoleMode(console,saved);
#endif
    }
};
static std::string cache_label(const Job& job,const std::string& display) {
    auto source=display;
    for(const auto prefix:{"Compile ","Interface ","Check ","Publish ","Archive ","Link "}){
        const std::string p(prefix);if(source.rfind(p,0)==0){source.erase(0,p.size());break;}
    }
    if(source.empty())source=job.output;
    if(source.find(" to ")==std::string::npos)source+=" to "+job.output;
    return "Cache "+source;
}
static std::string styled(const std::string& label,bool reused,bool color) {
    if(!color)return label;
    const auto split=label.find(' ');
    const auto verb=label.substr(0,split);
    const auto rest=split==std::string::npos?std::string{}:label.substr(split);
    const char* style=reused?"\x1b[1;33m":verb=="Archive"?"\x1b[1;35m":verb=="Link"?"\x1b[1;32m":"\x1b[1;36m";
    return std::string(style)+verb+"\x1b[0m"+rest;
}
static void finish_progress(Batch& batch,const Job& job,const std::string& old_label,bool reused,std::uint64_t elapsed) {
    // Native C/C++ dependency discovery happened during planning; account for
    // its actual std.time interval in this task without changing cache identity.
    if(job.prepared_ns>UINT64_MAX-elapsed)throw std::runtime_error("native progress duration overflow");
    elapsed+=job.prepared_ns;
    std::lock_guard<std::mutex> lock(direct_job::log_mutex());
    ++batch.completed;
    auto& sum=reused?batch.reused_ns:batch.executed_ns;
    if(elapsed>UINT64_MAX-sum)throw std::runtime_error("native progress duration overflow");sum+=elapsed;
    if(batch.progress==Batch::Progress::Legacy||batch.progress==Batch::Progress::Quiet)return;
    auto label=job.label.empty()?old_label:job.label;
    if(label.empty())label=job.output;
    if(reused)label=cache_label(job,label);
    else if(batch.progress==Batch::Progress::Verbose&&!old_label.empty()&&label!=old_label)label+=" ("+old_label+")";
    label=safe_label(std::move(label));
    const std::string index="["+std::to_string(batch.offset+batch.completed)+"/"+std::to_string(batch.total)+"] ";
    const std::string duration=" ["+duration_ms(elapsed)+"]";
    const auto line=batch.color?"\x1b[2m"+index+"\x1b[0m"+styled(label,reused,true)+"\x1b[2m"+duration+"\x1b[0m\n":index+label+duration+'\n';
    if(direct_job::write_log_locked(line))batch.last_reported=batch.completed;
}
static int perform(int index, void *context) {
    auto& batch = *static_cast<Batch*>(context);
    const auto& job = batch.jobs.at(index);
    bool entered=false;
    try {
    // A published interface keeps its timestamp when a private edit leaves
    // the API unchanged. Record the last successful check separately.
    const auto lookup_started=now_ns();
    const auto checked = fs::u8path(job.script + ".checked");
    bool dirty = job.force || !fs::is_regular_file(fs::u8path(job.output)) || !fs::exists(checked);
    for(const auto& side:job.side_outputs)
        if(!fs::is_regular_file(fs::u8path(side)))dirty=true;
    const auto previous = dirty ? fs::file_time_type::min() : fs::last_write_time(checked);
    for (const auto& input : job.inputs)
        if (!dirty && (!fs::exists(fs::u8path(input)) || fs::last_write_time(fs::u8path(input)) > previous)) dirty = true;
    if (!dirty) {
        batch.reused.fetch_add(1,std::memory_order_relaxed); finish_progress(batch,job,{},true,elapsed_ns(lookup_started));return 0;
    }
    if (!batch.gate.enter()) return 1;
        entered=true;
        const auto phase_started=now_ns();
        const auto started = fs::file_time_type::clock::now();
        std::string old_label;
        int status = launch(batch, job, old_label);
        if (status == 0) {
            std::ofstream stamp(checked);stamp.close();
            if (!stamp) throw std::runtime_error("cannot record completed build task");
            fs::last_write_time(checked, started);
            batch.executed.fetch_add(1,std::memory_order_relaxed);
            finish_progress(batch,job,old_label,false,elapsed_ns(phase_started));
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
    if (argc != 3 && argc != 4 && argc != 8 && argc != 9) return 2;
    const bool progress=argc==8||argc==9;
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
    ProgressConsole console(progress?(argc==9?argv[8]:""):"never",progress);batch.color=console.color;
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
            else if(line=="@force") { if(job.force)return 2;job.force=true; }
            else if(line.rfind("@prepare ",0)==0) {
                if(job.has_preparation)return 2;job.has_preparation=true;job.prepared_ns=decimal(line.substr(9));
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
            receipt<<executed<<'\n'<<reused<<'\n'<<batch.last_reported<<'\n'<<batch.executed_ns<<'\n'<<batch.reused_ns<<'\n';receipt.close();
            if(!receipt){fs::remove(report);throw std::runtime_error("cannot write native progress report");}
        }
    }
    return status;
} catch(const std::exception& err) { std::cerr<<err.what()<<'\n';return 1; }
