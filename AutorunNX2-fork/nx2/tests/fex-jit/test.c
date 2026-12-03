#include "switch.h"
#include "fex_jit.h"
#include <assert.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
static int whole_calls,range_calls,invalidates,fail_publish,fail_close,coherent;
static size_t last_offset,last_size;
static void *last_invalidate;
static int query_failure;
static MemoryInfo return_region={0x1000,0x1000,Perm_Rx};
int nx2_fex_return_target_valid(const void *);
Result svcQueryMemory(MemoryInfo *info,uint32_t *page,uint64_t address) {
    (void)address;*info=return_region;*page=0;return query_failure?8:0;
}
Result jitCreate(Jit *j,size_t n) {
    j->src_addr=malloc(n); j->rx_addr=calloc(1,n);
    j->rw_addr=coherent?j->src_addr:calloc(1,n);
    j->size=n; j->type=coherent?JitType_CodeMemory:JitType_SetProcessMemoryPermission;
    return 0;
}
Result jitClose(Jit *j) {
    if(fail_close) return 9;
    if(j->rw_addr!=j->src_addr) free(j->rw_addr);
    free(j->src_addr);free(j->rx_addr);return 0;
}
Result jitTransitionToWritable(Jit *j) {(void)j;whole_calls++;return 0;}
Result jitTransitionToExecutable(Jit *j) {(void)j;whole_calls++;return 0;}
Result kaihenPublishJitAlias(Jit *j,size_t off,const void *data,size_t n) {
    range_calls++;last_offset=off;last_size=n;
    assert(data==(char*)j->rw_addr+off);
    if(fail_publish) return 8;
    memcpy((char*)j->rx_addr+off,data,n);return 0;
}
void armICacheInvalidate(void *p,size_t n) {invalidates++;last_invalidate=p;assert(n==last_size);}
int main(void) {
    assert(nx2_fex_return_target_valid((void*)0x1000));
    assert(nx2_fex_return_target_valid((void*)0x1ffc));
    assert(!nx2_fex_return_target_valid(NULL));
    assert(!nx2_fex_return_target_valid((void*)0x1001));
    assert(!nx2_fex_return_target_valid((void*)0x2000));
    return_region.perm=3;assert(!nx2_fex_return_target_valid((void*)0x1000));
    return_region.perm=Perm_Rx;query_failure=1;assert(!nx2_fex_return_target_valid((void*)0x1000));query_failure=0;
    void *rx,*rw;
    assert(wine_nx_fex_jit_create(0,&rx,&rw)==EINVAL);
    assert(!wine_nx_fex_jit_create(8192,&rx,&rw));
    memset(rw,0x11,8192);
    assert(!wine_nx_fex_jit_flush(rx,16));
    assert(last_offset==0&&last_size==16&&invalidates==1&&whole_calls==0);
    memset(rw,0x22,8192); /* unrelated staging bytes must not republish */
    assert(!wine_nx_fex_jit_flush((char*)rx+4096,8));
    assert(((unsigned char*)rx)[0]==0x11&&((unsigned char*)rx)[16]==0);
    assert(((unsigned char*)rx)[4096]==0x22&&((unsigned char*)rx)[4104]==0);
    assert(last_offset==4096&&last_invalidate==(char*)rx+4096);
    int before=range_calls;
    assert(wine_nx_fex_jit_flush((char*)rx+8190,4)==EINVAL);
    assert(wine_nx_fex_jit_flush(rx,0)==EINVAL&&range_calls==before);
    fail_publish=1;before=invalidates;
    assert(wine_nx_fex_jit_flush(rx,4)==EIO&&invalidates==before);
    fail_publish=0;fail_close=1;
    assert(wine_nx_fex_jit_close(rx)==EIO&&wine_nx_fex_jit_size(rx)==8192);
    fail_close=0;assert(!wine_nx_fex_jit_close(rx));
    coherent=1;assert(!wine_nx_fex_jit_create(4096,&rx,&rw));
    assert(!wine_nx_fex_jit_flush(rx,4)&&whole_calls==2);
    assert(!wine_nx_fex_jit_release());
}
