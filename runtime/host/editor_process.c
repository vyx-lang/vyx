/* Compiler editor transport: isolated, cancellable native child process groups.
   No parent descriptor redirection or filesystem-visible named IPC is required. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <io.h>
#include <fcntl.h>
#include <wchar.h>
#include "dap_windows.h"
#else
#include <unistd.h>
#include <poll.h>
#include <spawn.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/stat.h>
#include <pthread.h>
#ifdef __APPLE__
#include <crt_externs.h>
#define EDITOR_ENV (*_NSGetEnviron())
#else
extern char **environ;
#define EDITOR_ENV environ
#endif
#endif

#define EDITOR_INPUT_LIMIT (64 * 1024 * 1024)
#define EDITOR_OUTPUT_LIMIT (32 * 1024 * 1024)

typedef struct {
    FILE *input, *output, *error;
    int completed;
    int32_t status;
#ifdef _WIN32
    HANDLE process, group, probe_in, probe_out;
#else
    pid_t pid;
    int guard, probe_in, probe_out;
#endif
} EditorJob;

/* Return bytes, 0 on timeout, -1 on EOF, -2 on transport error.  The LSP
   event loop uses only this raw stdin API; no CRT read-ahead can hide input. */
int32_t rt_editor_read(uint8_t *target, int32_t capacity, int32_t timeout_ms) {
    if (!target || capacity <= 0 || timeout_ms < 0) return -2;
#ifdef _WIN32
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    if (!h || h == INVALID_HANDLE_VALUE) return -1;
    DWORD type = GetFileType(h), done = 0;
    if (type == FILE_TYPE_PIPE) {
        ULONGLONG deadline = GetTickCount64() + (DWORD)timeout_ms;
        for (;;) {
            DWORD ready = 0;
            if (!PeekNamedPipe(h, NULL, 0, NULL, &ready, NULL)) {
                DWORD code = GetLastError();
                return code == ERROR_BROKEN_PIPE || code == ERROR_NO_DATA || code == ERROR_PIPE_NOT_CONNECTED ? -1 : -2;
            }
            if (ready) {
                DWORD n = ready < (DWORD)capacity ? ready : (DWORD)capacity;
                if (!ReadFile(h, target, n, &done, NULL)) return GetLastError() == ERROR_BROKEN_PIPE ? -1 : -2;
                return done ? (int32_t)done : -1;
            }
            ULONGLONG now = GetTickCount64();
            if (now >= deadline) return 0;
            DWORD left = (DWORD)(deadline - now);
            Sleep(left < 5 ? left : 5);
        }
    }
    if (type == FILE_TYPE_DISK) {
        if (!ReadFile(h, target, (DWORD)capacity, &done, NULL)) return -2;
        return done ? (int32_t)done : -1;
    }
    /* Editor clients supply pipes (or a redirected file for batch input),
       not console line-input which cannot be safely multiplexed. */
    return -2;
#else
    struct pollfd p = {STDIN_FILENO, POLLIN, 0};
    int rc;
    do { rc = poll(&p, 1, timeout_ms); } while (rc < 0 && errno == EINTR);
    if (rc < 0) return -2;
    if (!rc) return 0;
    if (!(p.revents & (POLLIN | POLLHUP | POLLERR))) return -2;
    ssize_t n;
    do { n = read(STDIN_FILENO, target, (size_t)capacity); } while (n < 0 && errno == EINTR);
    return n > 0 ? (int32_t)n : n == 0 ? -1 : -2;
#endif
}

static void close_streams(EditorJob *job) {
    if (job->input) fclose(job->input);
    if (job->output) fclose(job->output);
    if (job->error) fclose(job->error);
}

#ifdef _WIN32
/* The first argv entry is quoted according to the CRT's backslash rules.
   The two remaining arguments are fixed internal tokens. */
static wchar_t *worker_command(const char *program, int mode) {
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, program, -1, NULL, 0);
    if (!n || n > 32760) return NULL;
    wchar_t *wide = malloc((size_t)n * sizeof(wchar_t));
    if (!wide || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, program, -1, wide, n)) { free(wide); return NULL; }
    wchar_t *cmd = malloc(((size_t)n * 2 + 64) * sizeof(wchar_t));
    if (!cmd) { free(wide); return NULL; }
    wchar_t *out = cmd; *out++ = L'"';
    const wchar_t *p = wide;
    while (*p) {
        size_t slashes = 0;
        while (*p == L'\\') { ++p; ++slashes; }
        size_t copies = (*p == L'"' || !*p) ? slashes * 2 : slashes;
        while (copies--) *out++ = L'\\';
        if (*p == L'"') *out++ = L'\\';
        if (*p) *out++ = *p++;
    }
    *out++ = L'"';
    const wchar_t *suffix = mode == 0 ? L" lsp --worker" : mode == 2 ? L" -q --nx --interpreter=dap" : L"";
    memcpy(out, suffix, (wcslen(suffix)+1)*sizeof(wchar_t));
    free(wide);
    return cmd;
}
static int start_windows_command(EditorJob *job, wchar_t *command, const wchar_t *application, wchar_t *environment) {
    HANDLE own = GetCurrentProcess(), io[3] = {NULL, NULL, NULL};
    FILE *files[3] = {job->input, job->output, job->error};
    STARTUPINFOEXW start; PROCESS_INFORMATION child;
    ZeroMemory(&start, sizeof(start)); ZeroMemory(&child, sizeof(child));
    start.StartupInfo.cb = sizeof(start); start.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    SIZE_T bytes = 0; int initialized = 0, ok = 0;
    if (!command) goto done;
    for (int i = 0; i < 3; ++i) {
        intptr_t handle = _get_osfhandle(_fileno(files[i]));
        if (handle == -1 || !DuplicateHandle(own, (HANDLE)handle, own, &io[i], 0, TRUE, DUPLICATE_SAME_ACCESS)) goto done;
    }
    start.StartupInfo.hStdInput = io[0]; start.StartupInfo.hStdOutput = io[1]; start.StartupInfo.hStdError = io[2];
    InitializeProcThreadAttributeList(NULL, 1, 0, &bytes);
    if (!bytes || !(start.lpAttributeList = malloc(bytes)) || !InitializeProcThreadAttributeList(start.lpAttributeList, 1, 0, &bytes)) goto done;
    initialized = 1;
    if (!UpdateProcThreadAttribute(start.lpAttributeList, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, io, sizeof(io), NULL, NULL)) goto done;
    job->group = CreateJobObjectW(NULL, NULL);
    if (!job->group) goto done;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits;
    ZeroMemory(&limits, sizeof(limits));
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!SetInformationJobObject(job->group, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) goto done;
    if (!CreateProcessW(application, command, NULL, NULL, TRUE, CREATE_SUSPENDED | CREATE_NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT | (environment ? CREATE_UNICODE_ENVIRONMENT : 0),
                        environment, NULL, &start.StartupInfo, &child)) goto done;
    /* Assign while suspended: even the first descendant belongs to this job. */
    if (!AssignProcessToJobObject(job->group, child.hProcess) || ResumeThread(child.hThread) == (DWORD)-1) {
        TerminateProcess(child.hProcess, 125); WaitForSingleObject(child.hProcess, INFINITE); goto done;
    }
    job->process = child.hProcess; child.hProcess = NULL; ok = 1;
done:
    if (child.hThread) CloseHandle(child.hThread);
    if (child.hProcess) CloseHandle(child.hProcess);
    if (initialized) DeleteProcThreadAttributeList(start.lpAttributeList);
    free(start.lpAttributeList); free(command);
    for (int i = 0; i < 3; ++i) if (io[i]) CloseHandle(io[i]);
    if (!ok && job->group) { CloseHandle(job->group); job->group = NULL; }
    return ok;
}
static int start_native(EditorJob *job,const char *program,int mode){
    if(mode==0)return start_windows_command(job,worker_command(program,mode),NULL,NULL);
    wchar_t *application=NULL,*environment=NULL;if(!dap_prepare_windows(program,&application,&environment))return 0;
    int ok=start_windows_command(job,worker_command(program,mode),application,environment);free(application);free(environment);return ok;
}
#else
static int start_native(EditorJob *job, const char *program, int mode) {
    FILE *files[3] = {job->input, job->output, job->error};
    int fd[3], ok = 0, guard[2] = {-1, -1};
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    for (int i = 0; i < 3; ++i) {
        fd[i] = fileno(files[i]);
        if (fd[i] <= STDERR_FILENO || fcntl(fd[i], F_SETFD, FD_CLOEXEC) < 0) return 0;
    }
    if (mode == 0 && pipe(guard)) return 0;
    if (mode == 0 && (fcntl(guard[0], F_SETFD, FD_CLOEXEC) < 0 || fcntl(guard[1], F_SETFD, FD_CLOEXEC) < 0 ||
        write(guard[1], "V", 1) != 1)) { close(guard[0]); close(guard[1]); return 0; }
    if (posix_spawn_file_actions_init(&actions)) { close(guard[0]); close(guard[1]); return 0; }
    if (posix_spawnattr_init(&attr)) { posix_spawn_file_actions_destroy(&actions); close(guard[0]); close(guard[1]); return 0; }
    for (int i = 0; i < 3; ++i) {
        if (posix_spawn_file_actions_adddup2(&actions, fd[i], i) || posix_spawn_file_actions_addclose(&actions, fd[i])) goto done;
    }
    /* Private parent-death pipe: the worker has the only read end and the
       supervisor the only write end. Its watchdog owns the process group. */
    if (mode == 0 && (posix_spawn_file_actions_adddup2(&actions, guard[0], 3) ||
        (guard[0] != 3 && posix_spawn_file_actions_addclose(&actions, guard[0])) ||
        posix_spawn_file_actions_addclose(&actions, guard[1]))) goto done;
    if (posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETPGROUP) || posix_spawnattr_setpgroup(&attr, 0)) goto done;
    char *const worker[] = {(char *)program, "lsp", "--worker", NULL};
    char *const lldb[] = {(char *)program, NULL};
    char *const gdb[] = {(char *)program, "-q", "--nx", "--interpreter=dap", NULL};
    ok = posix_spawnp(&job->pid, program, &actions, &attr, mode==0?worker:mode==2?gdb:lldb, EDITOR_ENV) == 0;
done:
    posix_spawnattr_destroy(&attr); posix_spawn_file_actions_destroy(&actions);
    if(mode==0){close(guard[0]); if (ok) job->guard = guard[1]; else close(guard[1]);}
    return ok;
}
#endif

void *rt_editor_job_start(const char *program, const uint8_t *input, int32_t size) {
    if (!program || !*program || !input || size <= 0 || size > EDITOR_INPUT_LIMIT) return NULL;
    EditorJob *job = calloc(1, sizeof(*job));
    if (!job) return NULL;
#ifndef _WIN32
    job->guard = job->probe_in = job->probe_out = -1;
#endif
    job->input = tmpfile(); job->output = tmpfile(); job->error = tmpfile();
    if (!job->input || !job->output || !job->error || fwrite(input, 1, (size_t)size, job->input) != (size_t)size ||
        fflush(job->input) || fseek(job->input, 0, SEEK_SET) || !start_native(job, program, 0)) {
        close_streams(job); free(job); return NULL;
    }
    return job;
}

/* Return 0 running, 1 reaped, -1 OS error. */
int32_t rt_editor_job_poll(void *opaque, int32_t *status) {
    EditorJob *job = opaque;
    if (!job || !status) return -1;
    if (!job->completed) {
#ifdef _WIN32
        DWORD result = WaitForSingleObject(job->process, 0), code;
        if (result == WAIT_TIMEOUT) return 0;
        if (result != WAIT_OBJECT_0 || !GetExitCodeProcess(job->process, &code)) return -1;
        job->status = (int32_t)code;
#else
        int result; pid_t child;
        do { child = waitpid(job->pid, &result, WNOHANG); } while (child < 0 && errno == EINTR);
        if (!child) return 0;
        if (child < 0) return -1;
        job->status = WIFEXITED(result) ? WEXITSTATUS(result) : WIFSIGNALED(result) ? 128 + WTERMSIG(result) : -1;
#endif
        job->completed = 1;
    }
    *status = job->status;
    return 1;
}

/* Captures are returned only after the worker was reaped, bounded to prevent
   an invalid worker response consuming an unbounded parent allocation. */
void *rt_editor_job_output(void *opaque, int32_t which, int32_t *length) {
    EditorJob *job = opaque;
    if (!length) return NULL;
    *length = -1;
    if (!job || !job->completed || (which != 0 && which != 1)) return NULL;
    FILE *file = which ? job->error : job->output;
    if (!file) return NULL;
    if (fseek(file, 0, SEEK_END)) return NULL;
    long n = ftell(file);
    if (n < 0 || n > EDITOR_OUTPUT_LIMIT || fseek(file, 0, SEEK_SET)) return NULL;
    uint8_t *bytes = malloc((size_t)n + 1);
    if (!bytes || fread(bytes, 1, (size_t)n, file) != (size_t)n) { free(bytes); return NULL; }
    *length = (int32_t)n;
    return bytes;
}
void rt_editor_free(void *p) { free(p); }

/* Cancellation is intentionally process isolation, never forced termination
   of an arbitrary in-process compiler thread. Workers perform read-only
   editor queries and all their descendants belong to the owned group. */
void rt_editor_job_destroy(void *opaque) {
    EditorJob *job = opaque;
    if (!job) return;
#ifdef _WIN32
    if (!job->completed) {
        TerminateJobObject(job->group, 125);
        WaitForSingleObject(job->process, INFINITE);
    }
    if(job->probe_in) CloseHandle(job->probe_in);
    if(job->probe_out) CloseHandle(job->probe_out);
    CloseHandle(job->process); CloseHandle(job->group);
#else
    if (!job->completed) {
        int result;
        kill(-job->pid, SIGKILL);
        while (waitpid(job->pid, &result, 0) < 0 && errno == EINTR) {}
    }
    if (job->guard >= 0) close(job->guard);
    if (job->probe_in >= 0) close(job->probe_in);
    if (job->probe_out >= 0) close(job->probe_out);
#endif
    close_streams(job); free(job);
}

#ifndef _WIN32
static void *editor_parent_guard(void *ignored) {
    (void)ignored;
    char byte;
    for (;;) {
        ssize_t n = read(3, &byte, 1);
        if (n > 0 || (n < 0 && errno == EINTR)) continue;
        /* fd 3 is the verified private pipe, and this worker leads its own
           process group. Parent death cannot leave its compiler descendants. */
        kill(0, SIGKILL);
        _exit(125);
    }
}
#endif
int32_t rt_editor_worker_guard(void) {
#ifdef _WIN32
    return 1; /* supervisor's KILL_ON_JOB_CLOSE handles its process tree */
#else
    struct stat st; char marker = 0; struct pollfd p = {3, POLLIN, 0};
    if (getpgrp() != getpid() || fstat(3, &st) || !S_ISFIFO(st.st_mode) || poll(&p, 1, 0) <= 0 ||
        read(3, &marker, 1) != 1 || marker != 'V' || fcntl(3, F_SETFD, FD_CLOEXEC) < 0) return 0;
    pthread_t watcher;
    if (pthread_create(&watcher, NULL, editor_parent_guard, NULL)) return 0;
    pthread_detach(watcher);
    return 1;
#endif
}

/* Active DAP capability probe, using live pipes rather than a fake response
   or EOF-prone prewritten stream. The client completes initialize/disconnect
   against the actual installed debugger, then validates process exit. */
void *rt_dap_probe_start(const char *program, int32_t gdb) {
    if (!program || !*program) return NULL;
    EditorJob *job = calloc(1, sizeof(*job));
    if (!job) return NULL;
#ifdef _WIN32
    HANDLE in_r=NULL,in_w=NULL,out_r=NULL,out_w=NULL;
    if(!CreatePipe(&in_r,&in_w,NULL,0)||!CreatePipe(&out_r,&out_w,NULL,0))goto failed;
    job->probe_in=in_w; in_w=NULL;job->probe_out=out_r;out_r=NULL;
    int in_fd=_open_osfhandle((intptr_t)in_r,_O_RDONLY|_O_BINARY);if(in_fd<0)goto failed;in_r=NULL;
    job->input=_fdopen(in_fd,"rb");if(!job->input){_close(in_fd);goto failed;}
    int out_fd=_open_osfhandle((intptr_t)out_w,_O_WRONLY|_O_BINARY);if(out_fd<0)goto failed;out_w=NULL;
    job->output=_fdopen(out_fd,"wb");if(!job->output){_close(out_fd);goto failed;}
#else
    int in[2]={-1,-1},out[2]={-1,-1};job->guard=job->probe_in=job->probe_out=-1;
    if(pipe(in)||pipe(out))goto failed;
    job->probe_in=in[1];in[1]=-1;job->probe_out=out[0];out[0]=-1;
    if(fcntl(job->probe_in,F_SETFD,FD_CLOEXEC)<0||fcntl(job->probe_out,F_SETFD,FD_CLOEXEC)<0)goto failed;
    job->input=fdopen(in[0],"rb");if(!job->input)goto failed;in[0]=-1;
    job->output=fdopen(out[1],"wb");if(!job->output)goto failed;out[1]=-1;
#endif
    job->error=tmpfile();
    if(!job->error||!start_native(job,program,gdb?2:1))goto failed;
    /* Child has duplicates; the parent must close the write/read ends now. */
    fclose(job->input);job->input=NULL;fclose(job->output);job->output=NULL;
    return job;
failed:
#ifdef _WIN32
    if(in_r)CloseHandle(in_r);if(in_w)CloseHandle(in_w);if(out_r)CloseHandle(out_r);if(out_w)CloseHandle(out_w);
    if(job->probe_in)CloseHandle(job->probe_in);if(job->probe_out)CloseHandle(job->probe_out);
#else
    for(int i=0;i<2;++i){if(in[i]>=0)close(in[i]);if(out[i]>=0)close(out[i]);}
    if(job->probe_in>=0)close(job->probe_in);if(job->probe_out>=0)close(job->probe_out);
#endif
    close_streams(job);free(job);return NULL;
}

int32_t rt_dap_probe_send(void *opaque,const uint8_t *data,int32_t size){
    EditorJob *job=opaque;if(!job||!data||size<=0||size>65536)return -1;
#ifdef _WIN32
    DWORD wrote=0;return job->probe_in&&WriteFile(job->probe_in,data,(DWORD)size,&wrote,NULL)&&wrote==(DWORD)size?0:-1;
#else
    if(job->probe_in<0)return -1;
    struct sigaction ignore,previous;memset(&ignore,0,sizeof(ignore));ignore.sa_handler=SIG_IGN;sigemptyset(&ignore.sa_mask);
    if(sigaction(SIGPIPE,&ignore,&previous))return -1;
    size_t offset=0;int ok=1;while(offset<(size_t)size){ssize_t n=write(job->probe_in,data+offset,(size_t)size-offset);if(n<0&&errno==EINTR)continue;if(n<=0){ok=0;break;}offset+=(size_t)n;}
    sigaction(SIGPIPE,&previous,NULL);return ok?0:-1;
#endif
}
int32_t rt_dap_probe_read(void *opaque,uint8_t *target,int32_t capacity,int32_t timeout){
    EditorJob *job=opaque;if(!job||!target||capacity<=0||timeout<0)return -2;
#ifdef _WIN32
    if(!job->probe_out)return -1;ULONGLONG end=GetTickCount64()+(DWORD)timeout;
    for(;;){DWORD ready=0,n=0;if(!PeekNamedPipe(job->probe_out,NULL,0,NULL,&ready,NULL))return GetLastError()==ERROR_BROKEN_PIPE?-1:-2;
        if(ready){DWORD k=ready<(DWORD)capacity?ready:(DWORD)capacity;if(!ReadFile(job->probe_out,target,k,&n,NULL))return -2;return n?(int32_t)n:-1;}
        ULONGLONG now=GetTickCount64();if(now>=end)return 0;DWORD left=(DWORD)(end-now);Sleep(left<5?left:5);}
#else
    if(job->probe_out<0)return -1;struct pollfd p={job->probe_out,POLLIN,0};int rc;
    do{rc=poll(&p,1,timeout);}while(rc<0&&errno==EINTR);if(rc<0)return -2;if(!rc)return 0;
    ssize_t n;do{n=read(job->probe_out,target,(size_t)capacity);}while(n<0&&errno==EINTR);return n>0?(int32_t)n:n==0?-1:-2;
#endif
}
int32_t rt_dap_probe_finish(void *opaque){
    EditorJob *job=opaque;if(!job)return -1;
#ifdef _WIN32
    if(job->probe_in){CloseHandle(job->probe_in);job->probe_in=NULL;}
    if(WaitForSingleObject(job->process,2000)!=WAIT_OBJECT_0)return -1;
#else
    if(job->probe_in>=0){close(job->probe_in);job->probe_in=-1;}
    for(int i=0;i<200;++i){int32_t status;int32_t ready=rt_editor_job_poll(job,&status);if(ready==1)return status;if(ready<0)return -1;
        struct timespec duration={0,10000000L};nanosleep(&duration,NULL);}
    return -1;
#endif
    int32_t status;if(rt_editor_job_poll(job,&status)!=1)return -1;
#ifdef _WIN32
    dap_windows_exit((uint32_t)status);
#endif
    return status;
}

/* DAP live adapter supervision. On a normal protocol exit, detached targets
   retain the debugger's native semantics. If the wrapper dies, only its own
   adapter job/group is cancelled; an independently attached PID is not owned. */
#ifdef _WIN32
static wchar_t *adapter_command(const char *const *argv){
    size_t total=1;int count=0;
    for(;argv[count];++count){int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,argv[count],-1,NULL,0);if(!n||n>32760||total+(size_t)n*2+4>32767)return NULL;total+=(size_t)n*2+4;}
    if(!count)return NULL;
    wchar_t *command=malloc(total*sizeof(wchar_t));if(!command)return NULL;wchar_t *out=command;
    for(int i=0;i<count;++i){
        int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,argv[i],-1,NULL,0);wchar_t *wide=malloc((size_t)n*sizeof(wchar_t));
        if(!wide||!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,argv[i],-1,wide,n)){free(wide);free(command);return NULL;}
        if(i)*out++=L' ';*out++=L'"';const wchar_t *p=wide;
        while(*p){size_t slashes=0;while(*p==L'\\'){++p;++slashes;}size_t copies=(*p==L'"'||!*p)?slashes*2:slashes;while(copies--)*out++=L'\\';if(*p==L'"')*out++=L'\\';if(*p)*out++=*p++;}
        *out++=L'"';free(wide);
    }
    *out=0;return command;
}
int32_t rt_dap_live(const char *const *argv){
    if(!argv||!argv[0])return -1;
    EditorJob job;ZeroMemory(&job,sizeof(job));job.input=stdin;job.output=stdout;job.error=stderr;
    wchar_t *application=NULL,*environment=NULL;if(!dap_prepare_windows(argv[0],&application,&environment))return -1;
    int ok=start_windows_command(&job,adapter_command(argv),application,environment);free(application);free(environment);if(!ok)return -1;
    DWORD result=WaitForSingleObject(job.process,INFINITE),code;
    if(result!=WAIT_OBJECT_0||!GetExitCodeProcess(job.process,&code)){TerminateJobObject(job.group,125);code=(DWORD)-1;}
    if(code==0){
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits;ZeroMemory(&limits,sizeof(limits));
        /* Normal disconnect may explicitly detach a launched program. Do not
           impose kill semantics on a debugger which exited normally. */
        if(!SetInformationJobObject(job.group,JobObjectExtendedLimitInformation,&limits,sizeof(limits))){CloseHandle(job.process);CloseHandle(job.group);return -1;}
    }
    dap_windows_exit(code);CloseHandle(job.process);CloseHandle(job.group);return (int32_t)code;
}
#else
static volatile sig_atomic_t dap_live_pid;
static void dap_forward_signal(int sig){pid_t p=(pid_t)dap_live_pid;if(p>0)kill(-p,sig);}
int32_t rt_dap_live(const char *const *argv){
    if(!argv||!argv[0])return -1;
    int guard[2]={-1,-1},exec_error[2]={-1,-1};
    if(pipe(guard)||pipe(exec_error))goto failure;
    for(int i=0;i<2;++i)if(fcntl(guard[i],F_SETFD,FD_CLOEXEC)<0||fcntl(exec_error[i],F_SETFD,FD_CLOEXEC)<0)goto failure;
    pid_t adapter=fork();if(adapter<0)goto failure;
    if(adapter==0){
        close(guard[0]);close(guard[1]);close(exec_error[0]);
        if(setpgid(0,0)<0){int code=errno;write(exec_error[1],&code,sizeof(code));_exit(127);}
        execvp(argv[0],(char *const *)argv);int code=errno;write(exec_error[1],&code,sizeof(code));_exit(127);
    }
    setpgid(adapter,adapter);close(exec_error[1]);exec_error[1]=-1;
    /* A separate child monitors the supervisor's lifetime via a private pipe.
       It is disarmed only after a successful ordinary adapter exit. */
    pid_t guardian=fork();
    if(guardian<0){kill(-adapter,SIGKILL);kill(adapter,SIGKILL);while(waitpid(adapter,NULL,0)<0&&errno==EINTR){}goto failure;}
    if(guardian==0){
        close(guard[1]);close(exec_error[0]);setpgid(0,0);char byte=0;ssize_t n;
        do{n=read(guard[0],&byte,1);}while(n<0&&errno==EINTR);
        if(n!=1||byte!='D')kill(-adapter,SIGKILL);_exit(0);
    }
    close(guard[0]);guard[0]=-1;
    int spawn_error=0;ssize_t n;do{n=read(exec_error[0],&spawn_error,sizeof(spawn_error));}while(n<0&&errno==EINTR);
    close(exec_error[0]);exec_error[0]=-1;
    if(n!=0){kill(-adapter,SIGKILL);kill(adapter,SIGKILL);while(waitpid(adapter,NULL,0)<0&&errno==EINTR){}close(guard[1]);while(waitpid(guardian,NULL,0)<0&&errno==EINTR){}return -1;}
    struct sigaction action,old_int,old_term,old_hup;memset(&action,0,sizeof(action));action.sa_handler=dap_forward_signal;sigemptyset(&action.sa_mask);
    dap_live_pid=(sig_atomic_t)adapter;sigaction(SIGINT,&action,&old_int);sigaction(SIGTERM,&action,&old_term);sigaction(SIGHUP,&action,&old_hup);
    /* Observe exit without reaping the group leader until the guardian has
       finished. The child's still-reserved PID cannot be reused as an
       unrelated process group during abnormal-exit cleanup. */
    siginfo_t info;memset(&info,0,sizeof(info));int done;
    do{done=waitid(P_PID,(id_t)adapter,&info,WEXITED|WNOWAIT);}while(done<0&&errno==EINTR);
    dap_live_pid=0;sigaction(SIGINT,&old_int,NULL);sigaction(SIGTERM,&old_term,NULL);sigaction(SIGHUP,&old_hup,NULL);
    int32_t status=done<0?-1:info.si_code==CLD_EXITED?info.si_status:128+info.si_status;
    if(status==0){struct sigaction ignore,old_pipe;memset(&ignore,0,sizeof(ignore));ignore.sa_handler=SIG_IGN;sigemptyset(&ignore.sa_mask);sigaction(SIGPIPE,&ignore,&old_pipe);write(guard[1],"D",1);sigaction(SIGPIPE,&old_pipe,NULL);}
    close(guard[1]);while(waitpid(guardian,NULL,0)<0&&errno==EINTR){}while(waitpid(adapter,NULL,0)<0&&errno==EINTR){}return status;
failure:
    for(int i=0;i<2;++i){if(guard[i]>=0)close(guard[i]);if(exec_error[i]>=0)close(exec_error[i]);}return -1;
}
#endif
