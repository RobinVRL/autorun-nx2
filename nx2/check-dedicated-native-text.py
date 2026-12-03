"""Native NX2 PE text isolation against mocked guest mappings and kernel aliases.

Run with python3; Windows/Cygwin hosts dispatch to WSL because the test needs
Linux MAP_32BIT to obtain a genuine below-4-GiB mapped test address.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
if sys.platform.startswith(("win", "cygwin", "msys")):
    if not shutil.which("wsl.exe"):
        raise RuntimeError("The native PE low-address test requires Linux/WSL")
    subprocess.run(["wsl.exe", "python3", "nx2/check-dedicated-native-text.py"],
                   cwd=root, check=True)
    raise SystemExit(0)

s = (root / "upstream/dlls/ntdll/unix/horizon.c").read_text()
def fn(marker):
    a=s.index(marker);i=s.index("{",a)+1;depth=1
    while depth: depth+=(s[i]=="{")-(s[i]=="}");i+=1
    return s[a:i]+"\n"
body=r"""
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
typedef int BOOL;typedef unsigned long long u64;typedef unsigned int u32;
typedef void VirtmemReservation;typedef int Result;
#define TRUE 1
#define FALSE 0
#define Perm_R 1
#define Perm_Rw 3
#define Perm_Rx 5
#define MemType_Unmapped 0
#define R_FAILED(x) ((x)!=0)
#define SECTION_NONE 0
#define P 4096
#define horizon_trace(...) ((void)0)
static void wine_nx_runtime_trace(const char *message){(void)message;}
static size_t heapGetFreeSize(void){return 0x100000;}
struct horizon_backing { void *heap_addr,*code_addr,*code_reservation;size_t size;unsigned refs;int fd;BOOL native_rx,native_code,write_back; };
struct horizon_mapping { void *addr;size_t size,source_offset;int prot;struct horizon_backing *backing;void *reservation,*section,*file;unsigned char section_state; };
struct pool {size_t size;}; struct horizon_page_pool {int dummy;};
static struct pool backing_pool={sizeof(struct horizon_backing)},mapping_pool={sizeof(struct horizon_mapping)};
static struct horizon_page_pool backing_pages;
static struct horizon_mapping *entries[32];static unsigned num;
static char *guest;static unsigned char mapped[8];
static unsigned unmap_count,map_count,fail_unmap_at,fail_map_at;
static pthread_mutex_t mapping_mutex=PTHREAD_MUTEX_INITIALIZER;
typedef struct {u64 addr,size;u32 type,perm;} MemoryInfo;
static void *horizon_object_alloc(struct pool *p){return calloc(1,p->size);}
static void horizon_object_free(struct pool *p,void *m){(void)p;free(m);}
static void *horizon_pages_alloc_dedicated(struct horizon_page_pool *p,size_t size){(void)p;return aligned_alloc(P,size);}
static void armDCacheFlush(void *source, size_t size)
{
    assert(!unmap_count && !map_count);
    assert(size <= 8 * P && size && !(size % P));
    /* The isolated backing must contain the relocated bytes before any of
     * the original aliases are taken down. */
    size_t offset;
    for (offset = 0; offset <= 8 * P - size; offset += P)
        if (!memcmp(source, guest + offset, size)) break;
    assert(offset <= 8 * P - size);
}
static void virtmemLock(void){} static void virtmemUnlock(void){}
static VirtmemReservation *reserve_fixed_range_locked(void *p,size_t n){(void)p;(void)n;return malloc(1);}
static void remove_reservation(VirtmemReservation *r){free(r);}
static void free_backing(struct horizon_backing *b,BOOL wb){(void)wb;if(b->code_reservation)remove_reservation(b->code_reservation);free(b->heap_addr);free(b);}
static void release_backing(struct horizon_backing *b){assert(b->refs);if(!--b->refs)free_backing(b,0);}
static void destroy_backing(struct horizon_backing *b){free_backing(b,0);}
static struct horizon_mapping *alloc_mapping(void *a,size_t sz,struct horizon_backing *b,size_t off,VirtmemReservation *r,int prot){
 struct horizon_mapping *m=horizon_object_alloc(&mapping_pool);if(!m)return NULL;
 m->addr=a;m->size=sz;m->backing=b;m->source_offset=off;m->reservation=r;m->prot=prot;
 if(b)b->refs++;
 return m;
}
static void free_mapping(struct horizon_mapping *m){horizon_object_free(&mapping_pool,m);}
static void list_add_mapping(struct horizon_mapping *m){assert(num<32);entries[num++]=m;}
static void list_remove_mapping(struct horizon_mapping *m){unsigned i;for(i=0;i<num;i++)if(entries[i]==m)break;assert(i<num);entries[i]=entries[--num];}
static struct horizon_mapping *find_overlap_mapping(void *a,size_t n){
 uintptr_t addr=(uintptr_t)a;
 for(unsigned i=0;i<num;i++){uintptr_t b=(uintptr_t)entries[i]->addr;if(addr<b+entries[i]->size && b<addr+n)return entries[i];}
 return NULL;
}
static Result svcQueryMemory(MemoryInfo *mi,u32 *pi,u64 addr){
 (void)pi;assert(addr>=(u64)(uintptr_t)guest && addr<(u64)(uintptr_t)guest+8*P);
 size_t i=(addr-(u64)(uintptr_t)guest)/P,begin=i,end=i+1;
 while(begin && mapped[begin-1]==mapped[i])--begin;
 while(end<8 && mapped[end]==mapped[i])++end;
 *mi=(MemoryInfo){(u64)(uintptr_t)(guest+begin*P),(end-begin)*P,
                  mapped[i]?9:MemType_Unmapped,Perm_Rw};return 0;
}
static int unmap_code_memory_range(void *a,void *s,size_t n){
 (void)s;++unmap_count;
 const int fail=unmap_count==fail_unmap_at;
 const size_t changed=fail && n>P ? P : fail ? 0 : n;
 const size_t first=((char *)a-guest)/P;
 for(size_t j=0;j<changed/P;j++){assert(mapped[first+j]);mapped[first+j]=0;}
 memset(a,0,changed);
 if(fail){errno=EIO;return -1;}
 return 0;
}
static int map_code_memory_range(void *a,void *s,size_t n,int prot,int e){
 (void)prot;(void)e;++map_count;if(map_count==fail_map_at){errno=EIO;return -1;}
 const size_t first=((char *)a-guest)/P;
 for(size_t j=0;j<n/P;j++){assert(!mapped[first+j]);mapped[first+j]=1;}
 memcpy(a,s,n);return 0;
}
"""
piece_type = re.search(r"struct nx2_native_text_piece\s*\{[^}]*\};",s,re.S).group(0)
code=body+piece_type+"\n"+fn("static void nx2_discard_text_pieces(")+fn("static int nx2_restore_text_piece(")+fn("static int prepare_native_image_code_locked(")+fn("int horizon_prepare_native_image_code(")
code+=r"""
static struct horizon_backing *old;static unsigned char bytes[8*P];
static void setup(void){
 assert(!num);guest=mmap(NULL,8*P,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_32BIT,-1,0);
 assert(guest!=MAP_FAILED && (uintptr_t)guest<0x100000000ULL);
 old=calloc(1,sizeof(*old));old->heap_addr=aligned_alloc(P,8*P);
 old->size=8*P;old->code_addr=guest;old->code_reservation=malloc(1);old->fd=-1;assert(old->heap_addr);
 for(size_t j=0;j<8*P;j++)bytes[j]=(unsigned char)(j*13+5);
 memcpy(old->heap_addr,bytes,8*P);memcpy(guest,bytes,8*P);
 list_add_mapping(alloc_mapping(guest,3*P,old,0,NULL,PROT_READ|PROT_WRITE));
 list_add_mapping(alloc_mapping(guest+3*P,3*P,old,3*P,NULL,PROT_READ|PROT_WRITE));
 list_add_mapping(alloc_mapping(guest+6*P,2*P,old,6*P,NULL,PROT_READ|PROT_WRITE));
 assert(old->refs==3);memset(mapped,1,sizeof(mapped));
 unmap_count=map_count=fail_unmap_at=fail_map_at=0;
}
static void teardown(void){
 while(num){struct horizon_mapping *m=entries[0];list_remove_mapping(m);release_backing(m->backing);free_mapping(m);}
 assert(munmap(guest,8*P)==0);
}
int main(void){
 struct horizon_mapping *m;
 setup();fail_unmap_at=2;
 assert(horizon_prepare_native_image_code(guest+2*P,4*P)<0);
 assert(num==3&&!memcmp(guest,bytes,8*P)&&old->refs==3);
 teardown();
 setup();fail_map_at=1;
 assert(horizon_prepare_native_image_code(guest+2*P,4*P)<0);
 assert(num==3&&!memcmp(guest,bytes,8*P)&&old->refs==3);
 teardown();
 setup();guest[2*P]=0xdd;bytes[2*P]=0xdd;
 assert(!horizon_prepare_native_image_code(guest+2*P,4*P));
 assert(!memcmp(guest,bytes,8*P));
 m=find_overlap_mapping(guest+2*P,1);
 assert(m && m->addr==guest+2*P && m->size==4*P && m->backing!=old);
 assert(m->backing->code_addr==guest+2*P && m->source_offset==0);
 assert(!m->backing->native_rx && m->backing->refs==1 && old->refs==2);
 assert(!horizon_prepare_native_image_code(guest+2*P,4*P));
 assert(old->refs==2);
 assert(find_overlap_mapping(guest,P)->backing==old);
 assert(find_overlap_mapping(guest+6*P,P)->backing==old);
 teardown();
 puts("NATIVE_PREP_OK: multi-piece, relocated bytes, rollback, ownership, idempotence");
 return 0;
}
"""
with tempfile.TemporaryDirectory(prefix="nx2-prepare-test-") as d:
 p=Path(d);(p/"test.c").write_text(code)
 subprocess.run(["cc","-std=gnu11","-Wall","-Wextra","-Werror","-fsanitize=address,undefined","-fno-omit-frame-pointer",str(p/"test.c"),"-o",str(p/"test")],check=True)
 subprocess.run([str(p/"test")],check=True)
