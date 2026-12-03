/* Standalone Windows AMD64 probe for the Wine/ARM64EC translator path.
 * Log each stage to a durable file before executing dynamically generated code.
 * Optional argv[1]: absolute Windows path of a Mono DLL to load (no replacement).
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static HANDLE file = INVALID_HANDLE_VALUE;
static DWORD tls_key = TLS_OUT_OF_INDEXES;
static unsigned failures;
typedef int (*code_fn)(void);
typedef VOID (WINAPI *stack_limits_fn)(PULONG_PTR, PULONG_PTR);

static void log_line(const char *s)
{
    DWORD wrote;
    HANDLE out = GetStdHandle(STD_OUTPUT_HANDLE);
    if (out && out != INVALID_HANDLE_VALUE) {
        WriteFile(out, s, (DWORD)strlen(s), &wrote, NULL);
        WriteFile(out, "\r\n", 2, &wrote, NULL);
    }
    if (file != INVALID_HANDLE_VALUE) {
        WriteFile(file, s, (DWORD)strlen(s), &wrote, NULL);
        WriteFile(file, "\r\n", 2, &wrote, NULL);
        FlushFileBuffers(file);
    }
}
static void check(const char *label, int ok)
{
    char buf[256];
    if (!ok) ++failures;
    snprintf(buf, sizeof(buf), "[%s] %s", ok ? "PASS" : "FAIL", label);
    log_line(buf);
}
static int run_code(void *mem, unsigned value)
{
    char msg[160];
    /* x86-64: mov eax, imm32; ret. No host-native instruction execution. */
    unsigned char bytes[] = {0xb8,0,0,0,0,0xc3};
    memcpy(bytes+1, &value, sizeof(value));
    memcpy(mem, bytes, sizeof(bytes));
    if (!FlushInstructionCache(GetCurrentProcess(), mem, sizeof(bytes))) {
        check("FlushInstructionCache", 0);
        return 0;
    }
    snprintf(msg,sizeof(msg),"[BEGIN] call guest code at %p expected=%u",mem,value);
    log_line(msg);
    int actual = ((code_fn)(uintptr_t)mem)();
    snprintf(msg,sizeof(msg),"guest code result=%d expected=%u",actual,value);
    check(msg, actual == (int)value);
    return actual == (int)value;
}
static void query_protection(void *mem, DWORD expected)
{
    MEMORY_BASIC_INFORMATION mbi;
    char msg[192];
    SIZE_T n = VirtualQuery(mem, &mbi, sizeof(mbi));
    if (!n) { check("VirtualQuery",0); return; }
    snprintf(msg,sizeof(msg),"VirtualQuery base=%p size=%llu state=%lx prot=%lx expected=%lx",
             mbi.BaseAddress,(unsigned long long)mbi.RegionSize,
             (unsigned long)mbi.State,(unsigned long)mbi.Protect,(unsigned long)expected);
    check(msg, mbi.State == MEM_COMMIT && (mbi.Protect & 0xff) == expected);
}
static void stack_check(const char *label)
{
    HMODULE k = GetModuleHandleW(L"kernel32.dll");
    stack_limits_fn get_limits = (stack_limits_fn)(uintptr_t)GetProcAddress(k,"GetCurrentThreadStackLimits");
    ULONG_PTR low=0,high=0,local=(ULONG_PTR)&low;
    char msg[192];
    if (!get_limits) { log_line("[SKIP] GetCurrentThreadStackLimits unavailable"); return; }
    get_limits(&low,&high);
    snprintf(msg,sizeof(msg),"%s stack low=%p high=%p local=%p",label,(void*)low,(void*)high,(void*)local);
    check(msg, low <= local && local < high);
}
static DWORD WINAPI thread_main(void *unused)
{
    (void)unused;
    log_line("[BEGIN] worker thread");
    check("worker TLS initially empty",TlsGetValue(tls_key)==NULL);
    check("worker TLS write",TlsSetValue(tls_key,(void*)(uintptr_t)0x22));
    check("worker TLS read",TlsGetValue(tls_key)==(void*)(uintptr_t)0x22);
    stack_check("worker");
    log_line("[END] worker thread");
    return 0;
}
static volatile LONG suspend_counter, suspend_stop, suspend_ready;
static DWORD WINAPI suspend_worker(void *unused)
{
    (void)unused;
    InterlockedExchange(&suspend_ready,1);
    while (!InterlockedCompareExchange(&suspend_stop,0,0))
        InterlockedIncrement(&suspend_counter);
    return 0;
}
static void suspend_test(void)
{
    char msg[256];
    DWORD prev, resumed, error;
    LONG before, after;
    CONTEXT ctx;
    HANDLE thread=CreateThread(NULL,0,suspend_worker,NULL,0,NULL);
    check("suspend worker created",thread!=NULL);
    if(!thread) return;
    for(unsigned i=0;i<100 && !InterlockedCompareExchange(&suspend_ready,0,0);i++) Sleep(10);
    if(!InterlockedCompareExchange(&suspend_ready,0,0)) {
        check("suspend worker ready",0); goto finish;
    }
    log_line("[BEGIN] SuspendThread running worker");
    prev=SuspendThread(thread);
    error=prev==(DWORD)-1?GetLastError():0;
    snprintf(msg,sizeof(msg),"[SUSPEND] previous=%lu error=%lu",(unsigned long)prev,(unsigned long)error);
    log_line(msg);
    check("SuspendThread previous count zero",prev==0);
    if(prev==(DWORD)-1) goto finish;
    memset(&ctx,0,sizeof(ctx)); ctx.ContextFlags=CONTEXT_FULL;
    log_line("[BEGIN] GetThreadContext suspended worker");
    BOOL got=GetThreadContext(thread,&ctx);
    error=got?0:GetLastError();
    snprintf(msg,sizeof(msg),"[SUSPEND] context ok=%d error=%lu RIP=%llx RSP=%llx",got,(unsigned long)error,(unsigned long long)ctx.Rip,(unsigned long long)ctx.Rsp);
    log_line(msg);
    check("suspended AMD64 context valid",got && ctx.Rip && ctx.Rsp);
    before=InterlockedCompareExchange(&suspend_counter,0,0);
    Sleep(200);
    after=InterlockedCompareExchange(&suspend_counter,0,0);
    snprintf(msg,sizeof(msg),"[SUSPEND] counter before=%ld after=%ld",(long)before,(long)after);
    log_line(msg);
    check("suspended worker stopped",before==after);
    resumed=ResumeThread(thread);
    error=resumed==(DWORD)-1?GetLastError():0;
    snprintf(msg,sizeof(msg),"[SUSPEND] resume previous=%lu error=%lu",(unsigned long)resumed,(unsigned long)error);
    log_line(msg);
    check("ResumeThread previous count one",resumed==1);
    if(resumed==(DWORD)-1) ExitProcess(1);
    Sleep(200);
    check("resumed worker progressed",InterlockedCompareExchange(&suspend_counter,0,0)!=after);
finish:
    InterlockedExchange(&suspend_stop,1);
    DWORD wait=WaitForSingleObject(thread,5000);
    check("suspend worker joined",wait==WAIT_OBJECT_0);
    CloseHandle(thread);
    if(wait!=WAIT_OBJECT_0) ExitProcess(1);
}

/* Exercise the native-wait case the original running-worker test misses. */
struct parked_worker {
    HANDLE ready, gate;
    volatile LONG returned;
    DWORD result;
};
static DWORD WINAPI parked_worker_main(void *arg)
{
    struct parked_worker *w=arg;
    SetEvent(w->ready);
    w->result=WaitForSingleObject(w->gate,INFINITE);
    InterlockedExchange(&w->returned,1);
    return 0;
}
static void parked_wait_test(void)
{
    struct parked_worker w[2] = {{0}};
    HANDLE threads[2] = {0};
    DWORD depths[2] = {0};
    char msg[256];
    log_line("[BEGIN] suspend two native event-wait workers");
    for(unsigned i=0;i<2;i++) {
        w[i].ready=CreateEventW(NULL,TRUE,FALSE,NULL);
        w[i].gate=CreateEventW(NULL,FALSE,FALSE,NULL);
        check("parked worker events",w[i].ready && w[i].gate);
        if(!w[i].ready || !w[i].gate) goto finish;
        threads[i]=CreateThread(NULL,0,parked_worker_main,&w[i],0,NULL);
        check("parked worker created",threads[i]!=NULL);
        if(!threads[i]) goto finish;
        DWORD ready=WaitForSingleObject(w[i].ready,5000);
        check("parked worker ready",ready==WAIT_OBJECT_0);
        if(ready!=WAIT_OBJECT_0) goto finish;
    }
    Sleep(150);
    for(unsigned i=0;i<2;i++) {
        DWORD prev=SuspendThread(threads[i]);
        check("parked suspend previous zero",prev==0);
        if(prev==(DWORD)-1) goto finish;
        depths[i]++;
        CONTEXT ctx;
        memset(&ctx,0,sizeof(ctx)); ctx.ContextFlags=CONTEXT_FULL;
        BOOL got=GetThreadContext(threads[i],&ctx);
        DWORD error=got?0:GetLastError();
        snprintf(msg,sizeof(msg),"[PARKED] worker=%u context=%d error=%lu RIP=%llx RSP=%llx",
                 i,got,(unsigned long)error,(unsigned long long)ctx.Rip,(unsigned long long)ctx.Rsp);
        log_line(msg);
        check("parked context valid",got && ctx.Rip && ctx.Rsp);
    }
    {
        DWORD prev=SuspendThread(threads[0]);
        check("nested suspend previous one",prev==1);
        if(prev==(DWORD)-1) goto finish;
        depths[0]++;
    }
    for(unsigned i=0;i<2;i++) check("signal gate while suspended",SetEvent(w[i].gate));
    Sleep(100);
    for(unsigned i=0;i<2;i++)
        check("signaled suspended worker still parked",!InterlockedCompareExchange(&w[i].returned,0,0));
    {
        DWORD prev=ResumeThread(threads[0]);
        check("nested resume previous two",prev==2);
        if(prev==(DWORD)-1) goto finish;
        depths[0]--;
    }
    Sleep(100);
    check("partial resume leaves worker suspended",!InterlockedCompareExchange(&w[0].returned,0,0));
finish:
    for(unsigned i=0;i<2;i++) if(threads[i]) {
        while(depths[i]) {
            DWORD prev=ResumeThread(threads[i]);
            check("parked resume count",prev==depths[i]);
            if(prev==(DWORD)-1) ExitProcess(1);
            depths[i]--;
        }
        SetEvent(w[i].gate);
        DWORD joined=WaitForSingleObject(threads[i],5000);
        check("parked worker joined",joined==WAIT_OBJECT_0);
        if(joined!=WAIT_OBJECT_0) ExitProcess(1);
        check("original event wait result preserved",w[i].result==WAIT_OBJECT_0);
        CloseHandle(threads[i]);
    }
    for(unsigned i=0;i<2;i++) {
        if(w[i].ready) CloseHandle(w[i].ready);
        if(w[i].gate) CloseHandle(w[i].gate);
    }
}

int main(int argc,char **argv)
{
    char path[MAX_PATH],msg[512];
    DWORD n = GetModuleFileNameA(NULL,path,sizeof(path));
    if (n && n < sizeof(path)) {
        char *slash = strrchr(path,'\\');
        if (slash && (size_t)(slash-path)+sizeof("\\NX2RuntimeProbe.log") < sizeof(path)) {
            strcpy(slash+1,"NX2RuntimeProbe.log");
            file = CreateFileA(path,GENERIC_WRITE,FILE_SHARE_READ,NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
        }
    }
    log_line("[BEGIN] NX2 AMD64 guest runtime probe v4");
    SYSTEM_INFO info;
    GetSystemInfo(&info);
    snprintf(msg,sizeof(msg),"page=%lu granularity=%lu processors=%lu",
             (unsigned long)info.dwPageSize,(unsigned long)info.dwAllocationGranularity,
             (unsigned long)info.dwNumberOfProcessors);
    log_line(msg);
    stack_check("main");
    log_line("[BEGIN] VirtualAlloc RW then VirtualProtect RX");
    void *p=VirtualAlloc(NULL,65536,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);
    check("RW allocation",p!=NULL);
    if (p) {
        const unsigned char bytes[]={0xb8,0x7c,0,0,0,0xc3};
        DWORD old=0;
        memcpy(p,bytes,sizeof(bytes));
        log_line("[BEGIN] VirtualProtect RW to RX");
        if (VirtualProtect(p,65536,PAGE_EXECUTE_READ,&old)) {
            log_line("[RETURN] VirtualProtect RW to RX");
            check("RW to RX old protection",old==PAGE_READWRITE);
            query_protection(p,PAGE_EXECUTE_READ);
            if (FlushInstructionCache(GetCurrentProcess(),p,sizeof(bytes))) {
                log_line("[BEGIN] call guest RX code");
                check("RX guest code result",((code_fn)(uintptr_t)p)()==0x7c);
            } else check("RX FlushInstructionCache",0);
        } else check("VirtualProtect RW to RX",0);
        check("free RX",VirtualFree(p,0,MEM_RELEASE));
    }
    log_line("[BEGIN] TLS and thread stack isolation");
    tls_key=TlsAlloc();
    check("TlsAlloc",tls_key!=TLS_OUT_OF_INDEXES);
    if (tls_key!=TLS_OUT_OF_INDEXES) {
        check("main TLS write",TlsSetValue(tls_key,(void*)(uintptr_t)0x11));
        HANDLE thread=CreateThread(NULL,0,thread_main,NULL,0,NULL);
        check("CreateThread",thread!=NULL);
        if (thread) {
            DWORD result=WaitForSingleObject(thread,10000);
            check("worker wait",result==WAIT_OBJECT_0);
            CloseHandle(thread);
            if (result!=WAIT_OBJECT_0) {
                log_line("[STOP] worker still active; skipping cleanup");
                ExitProcess(1);
            }
        }
        check("main TLS unchanged",TlsGetValue(tls_key)==(void*)(uintptr_t)0x11);
        check("TlsFree",TlsFree(tls_key));
    }
    log_line("[BEGIN] VirtualAlloc 64 KiB PAGE_EXECUTE_READWRITE");
    p = VirtualAlloc(NULL,65536,MEM_RESERVE|MEM_COMMIT,PAGE_EXECUTE_READWRITE);
    check("RWX allocation",p != NULL);
    if (p) {
        query_protection(p,PAGE_EXECUTE_READWRITE);
        run_code(p,0x5a);
        run_code(p,0x6b);
        check("free RWX",VirtualFree(p,0,MEM_RELEASE));
    }
    suspend_test();
    parked_wait_test();
    if (argc>1) {
        log_line("[BEGIN] optional Mono LoadLibrary");
        log_line(argv[1]);
        HMODULE mono=LoadLibraryExA(argv[1],NULL,LOAD_WITH_ALTERED_SEARCH_PATH);
        DWORD load_error=mono ? ERROR_SUCCESS : GetLastError();
        check("Mono DLL attachment returned",mono!=NULL);
        if (mono) {
            check("Mono embedding export",GetProcAddress(mono,"mono_jit_init_version")!=NULL);
            log_line("[BEGIN] Mono FreeLibrary");
            check("Mono DLL detach returned",FreeLibrary(mono));
        } else {
            snprintf(msg,sizeof(msg),"LoadLibrary error=%lu",(unsigned long)load_error);
            log_line(msg);
        }
    }
    snprintf(msg,sizeof(msg),"[END] failures=%u",failures);
    log_line(msg);
    if (file!=INVALID_HANDLE_VALUE) CloseHandle(file);
    return failures ? 1:0;
}
