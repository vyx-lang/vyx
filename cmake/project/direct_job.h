#pragma once
#include <algorithm>
#include <array>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <mutex>
#include <string>
#include <vector>
#include <stdexcept>
#ifdef _WIN32
#include <windows.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <cerrno>
extern char **environ;
#endif

namespace direct_job {
namespace fs = std::filesystem;
inline std::mutex& log_mutex() { static std::mutex mutex; return mutex; }
// Serialize runner-owned lines and issue each as one stdio write. Child
// processes retain their inherited diagnostic streams, including color and
// multiline diagnostics; do not buffer or reformat them.
inline bool write_log_locked(const std::string& text) {
    const bool written=std::fwrite(text.data(),1,text.size(),stderr)==text.size();
    return std::fflush(stderr)==0&&written;
}
inline void write_log(const std::string& text) {
    std::lock_guard<std::mutex> lock(log_mutex()); write_log_locked(text);
}
struct Step { std::vector<std::string> args; };
struct Record {
    std::string label;
    std::vector<std::string> side_outputs;
    std::vector<std::string> environment;
    std::vector<Step> steps;
};
inline std::string line(std::istream& in) {
    std::string s;
    if (!std::getline(in,s)) throw std::runtime_error("truncated VYXJOB1 record");
    return s;
}
inline std::size_t count(std::istream& in) {
    auto s=line(in);
    if (s.empty() || s.find_first_not_of("0123456789")!=std::string::npos)
        throw std::runtime_error("invalid VYXJOB1 count");
    auto n=std::stoull(s);
    if(n>1000000)throw std::runtime_error("VYXJOB1 record too large");
    return static_cast<std::size_t>(n);
}
inline std::string unhex(const std::string& s) {
    if(s.size()%2)throw std::runtime_error("invalid VYXJOB1 hex");
    auto digit=[](char c)->unsigned {
        if(c>='0'&&c<='9')return c-'0';
        if(c>='a'&&c<='f')return c-'a'+10;
        if(c>='A'&&c<='F')return c-'A'+10;
        throw std::runtime_error("invalid VYXJOB1 hex");
    };
    std::string value;
    value.reserve(s.size()/2);
    for(std::size_t i=0;i<s.size();i+=2){
        char c=static_cast<char>(digit(s[i])*16+digit(s[i+1]));
        if(!c)throw std::runtime_error("NUL in VYXJOB1 argument");
        value.push_back(c);
    }
    return value;
}
inline Record read(const fs::path& p) {
    std::ifstream in(p);
    auto version=line(in);
    if(version!="VYXJOB1"&&version!="VYXJOB2")throw std::runtime_error("unknown native task format");
    Record r; r.label=unhex(line(in));
    if(version=="VYXJOB2")for(auto n=count(in);n;--n)r.side_outputs.push_back(unhex(line(in)));
    for(auto n=count(in);n;--n)r.environment.push_back(unhex(line(in)));
    for(auto n=count(in);n;--n){
        Step step;
        for(auto m=count(in);m;--m)step.args.push_back(unhex(line(in)));
        if(step.args.empty()||step.args.front().empty())throw std::runtime_error("missing native command");
        r.steps.push_back(std::move(step));
    }
    if(r.steps.empty())throw std::runtime_error("missing native steps");
    return r;
}
inline bool same(const fs::path& a,const fs::path& b) {
    if(!fs::exists(b)||fs::file_size(a)!=fs::file_size(b))return false;
    std::ifstream x(a,std::ios::binary),y(b,std::ios::binary);
    if(!x||!y)throw std::runtime_error("cannot compare interface files");
    std::array<char,65536> u{},v{};
    do {
        x.read(u.data(),u.size());y.read(v.data(),v.size());
        if(x.gcount()!=y.gcount()||!std::equal(u.data(),u.data()+x.gcount(),v.data()))return false;
    } while(x&&y);
    if(x.bad()||y.bad())throw std::runtime_error("cannot read interface files");
    return true;
}
#ifdef _WIN32
inline std::wstring wide(const std::string& s) {
    if(s.empty())return {};
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),nullptr,0);
    if(!n)throw std::runtime_error("invalid UTF-8 in native job");
    std::wstring w(n,L'\0');
    if(!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,s.data(),static_cast<int>(s.size()),w.data(),n))
        throw std::runtime_error("cannot convert native argument");
    return w;
}
// Always quote individual arguments with the inverse of CRT argv parsing.
inline std::wstring quote(const std::wstring& s) {
    std::wstring out=L"\""; std::size_t slash=0;
    for(wchar_t c:s) {
        if(c==L'\\'){++slash;continue;}
        if(c==L'"')out.append(slash*2+1,L'\\');
        else out.append(slash,L'\\');
        slash=0;out.push_back(c);
    }
    out.append(slash*2,L'\\');out.push_back(L'"');return out;
}
struct Less {bool operator()(const std::wstring&a,const std::wstring&b)const {
    return CompareStringOrdinal(a.c_str(),-1,b.c_str(),-1,TRUE)==CSTR_LESS_THAN;
}};
inline int launch(const Step& step,const Record& record,bool frontend=false) {
    std::map<std::wstring,std::wstring,Less> env;
    auto inherited=GetEnvironmentStringsW();
    if(!inherited)throw std::runtime_error("cannot read environment");
    for(auto p=inherited;*p;){
        std::wstring value(p);
        auto eq=value.find(L'=',value.front()==L'='?1:0);
        if(eq!=std::wstring::npos)env[value.substr(0,eq)]=value.substr(eq+1);
        p+=value.size()+1;
    }
    FreeEnvironmentStringsW(inherited);
    for(const auto& setting:record.environment){
        auto eq=setting.find('=');
        if(eq==0||eq==std::string::npos)throw std::runtime_error("invalid native environment setting");
        env[wide(setting.substr(0,eq))]=wide(setting.substr(eq+1));
    }
    if(frontend||!record.environment.empty()){
        env.emplace(L"VYX_FRONTEND_JOBS",L"1");
        env.emplace(L"VYX_MLIR_JOBS",L"1");
    }
    std::wstring block;
    for(const auto& pair:env){block+=pair.first+L"="+pair.second;block.push_back(L'\0');}
    block.push_back(L'\0');
    std::wstring cmd;
    for(const auto& arg:step.args){if(!cmd.empty())cmd+=L" ";cmd+=quote(wide(arg));}
    STARTUPINFOW si{};si.cb=sizeof(si);
    PROCESS_INFORMATION pi{};
    auto exe=wide(step.args[0]);
    if(!CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,TRUE,CREATE_UNICODE_ENVIRONMENT,
                       block.data(),nullptr,&si,&pi)){
        const auto error=GetLastError();
        write_log("cannot start "+step.args[0]+" (Win32 "+std::to_string(error)+")\n");return 1;
    }
    CloseHandle(pi.hThread);
    auto wait=WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD status=1;
    if(wait==WAIT_OBJECT_0)GetExitCodeProcess(pi.hProcess,&status);
    CloseHandle(pi.hProcess);
    return status<=static_cast<DWORD>((std::numeric_limits<int>::max)())?static_cast<int>(status):1;
}
#else
inline int launch(const Step& step,const Record& record,bool frontend=false){
    std::map<std::string,std::string> env;
    for(char**p=environ;*p;++p){std::string v(*p);auto n=v.find('=');if(n!=std::string::npos)env[v.substr(0,n)]=v.substr(n+1);}
    for(const auto& v:record.environment){auto n=v.find('=');if(n==0||n==std::string::npos)throw std::runtime_error("invalid native environment setting");env[v.substr(0,n)]=v.substr(n+1);}
    if(frontend||!record.environment.empty()){env.emplace("VYX_FRONTEND_JOBS","1");env.emplace("VYX_MLIR_JOBS","1");}
    std::vector<std::string> es;
    for(const auto& pair:env)es.push_back(pair.first+"="+pair.second);
    std::vector<char*> e,a;
    for(auto& item:es)e.push_back(item.data());e.push_back(nullptr);
    for(const auto& item:step.args)a.push_back(const_cast<char*>(item.c_str()));a.push_back(nullptr);
    pid_t child;
    auto err=posix_spawn(&child,a[0],nullptr,nullptr,a.data(),e.data());
    if(err){write_log("cannot start "+step.args[0]+" (errno "+std::to_string(err)+")\n");return 1;}
    int status;
    while(waitpid(child,&status,0)<0)if(errno!=EINTR)return 1;
    return WIFEXITED(status)?WEXITSTATUS(status):1;
}
#endif
inline fs::path temporary(const fs::path& path) {
    auto tmp=path;tmp+=".tmp";return tmp;
}
inline int run(const Record& record,const fs::path& output,bool log_start=true) {
    if(log_start)write_log(record.label+'\n');
    std::vector<fs::path> outputs;
    for(const auto& side:record.side_outputs)outputs.push_back(fs::u8path(side));
    outputs.push_back(output); // Publish the primary interface last.
    for(const auto& file:outputs) {
        fs::create_directories(file.parent_path());
        fs::remove(temporary(file));
    }
    auto cleanup=[&]{for(const auto& file:outputs)fs::remove(temporary(file));};
    try {
        for(const auto& step:record.steps) {
            if(int status=launch(step,record)){
                cleanup();
                write_log(record.label+": command failed ("+std::to_string(status)+"): "+step.args.front()+'\n');return status;
            }
        }
        // Check every output before making any of them visible to dependants.
        for(const auto& file:outputs) {
            auto tmp=temporary(file);
            if(!fs::is_regular_file(tmp)||fs::file_size(tmp)==0)
                throw std::runtime_error("missing or empty native task output: "+tmp.u8string());
        }
        // Preserve identical interfaces and LLVM outputs so private edits
        // and semantic-equivalent recompiles do not churn downstream tasks.
        for(const auto& file:outputs) {
            auto tmp=temporary(file);
            if((file.extension()==".vyi"||file.extension()==".ll")&&same(tmp,file))fs::remove(tmp);
            else fs::rename(tmp,file);
        }
        return 0;
    } catch(...) {
        cleanup();
        throw;
    }
}
}
