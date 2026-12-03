/* Switch 2 implementation of upstream fex_jit.h's allocation interface.
 * The SDK's writable view can be staging rather than a coherent alias.
 * Callers must exclude executing threads during publication and destruction.
 * Persistent-alias publication is limited to the caller's dirty range.
 */
#include <switch.h>
#include <kaihen.h>
#include <pthread.h>
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "fex_jit.h"

struct mapping { struct mapping *next; Jit jit; size_t size; };
static struct mapping *maps;
static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int selftest_active;
static unsigned int code_captures;
extern void wine_nx_runtime_trace(const char *) __attribute__((weak));
/* Validate a PE return thunk before installing it in the native dispatcher. */
int nx2_fex_return_target_valid(const void *target)
{
    MemoryInfo info;
    uint32_t page;
    uintptr_t address=(uintptr_t)target;
    if(!address || (address&3)) return 0;
    if(R_FAILED(svcQueryMemory(&info,&page,address))) return 0;
    return info.addr<=address && address-info.addr<info.size &&
           (info.perm&Perm_Rx)==Perm_Rx;
}
static void report_error(const char *operation,Result rc)
{
    char message[128];
    snprintf(message,sizeof(message),"[FEX-JIT] %s rc=%x",operation,(unsigned)rc);
    if(wine_nx_runtime_trace) wine_nx_runtime_trace(message);
    else fprintf(stderr,"%s\n",message);
}
/* Normal-call-context evidence of the first real FEX publications. Never
 * inspect unrelated memory, and keep disk/log volume bounded. */
static void capture_code(struct mapping *m,const void *rx,size_t n)
{
    if(selftest_active || !wine_nx_runtime_trace || code_captures>=4) return;
    unsigned int sequence=++code_captures;
    size_t offset=(uintptr_t)rx-(uintptr_t)jitGetRxAddr(&m->jit);
    size_t captured=n>65536?65536:n;
    char line[384],path[128];
    snprintf(line,sizeof(line),"[FEX JIT CODE] #%u rx=%p rw=%p allocation=%zu offset=%zu flush=%zu captured=%zu staging_equal=%d",
             sequence,rx,(char *)jitGetRwAddr(&m->jit)+offset,m->size,offset,n,captured,
             !memcmp(rx,(char *)jitGetRwAddr(&m->jit)+offset,captured));
    wine_nx_runtime_trace(line);
    size_t used=(size_t)snprintf(line,sizeof(line),"[FEX JIT WORDS] #%u",sequence);
    for(size_t i=0;i+4<=captured && i<64;i+=4) {
        uint32_t word;
        memcpy(&word,(const char *)rx+i,4);
        used+=(size_t)snprintf(line+used,sizeof(line)-used," %08x",word);
    }
    wine_nx_runtime_trace(line);
    snprintf(path,sizeof(path),"sdmc:/switch/AutorunV2/logs/fex-jit-%02u.bin",sequence);
    FILE *file=fopen(path,"wb");
    size_t written=0;
    if(file) {written=fwrite(rx,1,captured,file);if(fclose(file)) written=0;}
    snprintf(line,sizeof(line),"[FEX JIT CAPTURE] #%u wrote=%zu path=%s",sequence,written,path);
    wine_nx_runtime_trace(line);
}
static struct mapping *find(const void *rx, size_t n)
{
    uintptr_t a=(uintptr_t)rx;
    for(struct mapping *m=maps;m;m=m->next) {
        uintptr_t b=(uintptr_t)jitGetRxAddr(&m->jit);
        if(a>=b && a-b<m->size && n<=m->size-(a-b)) return m;
    }
    return NULL;
}
int wine_nx_fex_jit_create(size_t n, void **rx, void **rw)
{
    if(!rx || !rw) return EINVAL;
    *rx=*rw=NULL;
    if(!n || n>64u*1024*1024) return EINVAL;
    n=(n+4095)&~(size_t)4095;
    struct mapping *m=calloc(1,sizeof(*m));
    if(!m) return ENOMEM;
    pthread_mutex_lock(&lock);
    Result rc=jitCreate(&m->jit,n);
    if(R_FAILED(rc)) {
        report_error("create",rc);
        pthread_mutex_unlock(&lock); free(m); return ENOMEM;
    }
    m->size=n;
    m->next=maps; maps=m;
    *rx=jitGetRxAddr(&m->jit); *rw=jitGetRwAddr(&m->jit);
    pthread_mutex_unlock(&lock);
    return 0;
}
int wine_nx_fex_jit_flush(const void *rx,size_t n)
{
    int ret=EINVAL;
    pthread_mutex_lock(&lock);
    struct mapping *m=n?find(rx,n):NULL;
    if(m) {
        Result rc;
        if(m->jit.type==JitType_SetProcessMemoryPermission &&
           m->jit.rw_addr!=m->jit.src_addr) {
            size_t offset=(uintptr_t)rx-(uintptr_t)jitGetRxAddr(&m->jit);
            __atomic_thread_fence(__ATOMIC_RELEASE);
            rc=kaihenPublishJitAlias(&m->jit,offset,
                                    (const char *)jitGetRwAddr(&m->jit)+offset,n);
            if(R_SUCCEEDED(rc)) {
                armICacheInvalidate((void *)rx,n);
                m->jit.is_executable=true;
            }
        } else {
            rc=jitTransitionToWritable(&m->jit);
            if(R_SUCCEEDED(rc)) rc=jitTransitionToExecutable(&m->jit);
        }
        ret=R_SUCCEEDED(rc)?0:EIO;
        if(ret) report_error("publish",rc);
        else capture_code(m,rx,n);
    }
    pthread_mutex_unlock(&lock);
    return ret;
}
size_t wine_nx_fex_jit_size(const void *rx)
{
    pthread_mutex_lock(&lock);
    struct mapping *m=find(rx,1);
    size_t n=m && jitGetRxAddr(&m->jit)==rx?m->size:0;
    pthread_mutex_unlock(&lock);
    return n;
}
int wine_nx_fex_jit_close(void *rx)
{
    int ret=EINVAL;
    pthread_mutex_lock(&lock);
    for(struct mapping **p=&maps;*p;p=&(*p)->next) {
        struct mapping *m=*p;
        if(jitGetRxAddr(&m->jit)!=rx) continue;
        Result rc=jitClose(&m->jit);
        ret=R_SUCCEEDED(rc)?0:EIO;
        if(!ret) { *p=m->next; free(m); }
        else report_error("close",rc);
        break;
    }
    pthread_mutex_unlock(&lock);
    return ret;
}
size_t wine_nx_fex_jit_release(void)
{
    size_t retained=0;
    pthread_mutex_lock(&lock);
    for(struct mapping **p=&maps;*p;) {
        struct mapping *m=*p;
        if(R_SUCCEEDED(jitClose(&m->jit))) { *p=m->next; free(m); }
        else { retained+=m->size; p=&m->next; }
    }
    pthread_mutex_unlock(&lock);
    return retained;
}

int nx2_fex_jit_selftest(void (*report)(const char *))
{
    void *rx, *rw;
    selftest_active=1;
    int result=wine_nx_fex_jit_create(4096,&rx,&rw);
    if(result) {selftest_active=0;report("[FEX JIT TEST] allocation failed");return result;}
    pthread_mutex_lock(&lock);
    struct mapping *m=find(rx,1);
    int staged=m && m->jit.type==JitType_SetProcessMemoryPermission &&
               m->jit.rw_addr!=m->jit.src_addr;
    pthread_mutex_unlock(&lock);
    uint32_t *first=rw, *second=(uint32_t *)((char *)rw+64);
    first[0]=0x52800b40; first[1]=0xd65f03c0; /* return 0x5a */
    second[0]=0x52800d60; second[1]=0xd65f03c0; /* return 0x6b */
    report("[FEX JIT TEST] publishing two independent blocks");
    result=wine_nx_fex_jit_flush(rx,8);
    if(!result) result=wine_nx_fex_jit_flush((char *)rx+64,8);
    if(!result && (((unsigned (*)(void))rx)()!=0x5a ||
                   ((unsigned (*)(void))((char *)rx+64))()!=0x6b)) result=EIO;
    if(!result) {
        if(staged) first[0]=0x52800b80; /* unpublished return 0x5c */
        second[0]=0x52800da0; /* publish return 0x6d */
        report("[FEX JIT TEST] publishing block two; block one must remain unchanged");
        result=wine_nx_fex_jit_flush((char *)rx+64,8);
        if(!result && (((unsigned (*)(void))rx)()!=0x5a ||
                       ((unsigned (*)(void))((char *)rx+64))()!=0x6d)) result=EIO;
        if(!staged) first[0]=0x52800b80;
        if(!result) result=wine_nx_fex_jit_flush(rx,8);
        if(!result && ((unsigned (*)(void))rx)()!=0x5c) result=EIO;
    }
    if(wine_nx_fex_jit_close(rx)) result=EIO;
    selftest_active=0;
    report(result ? "[FEX JIT TEST] FAIL" : "[FEX JIT TEST] PASS: independent ranges, execution, republication and close");
    return result;
}
