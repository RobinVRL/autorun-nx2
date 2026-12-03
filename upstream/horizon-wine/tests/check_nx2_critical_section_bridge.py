#!/usr/bin/env python3
"""Execute actual native ELF Wine critical-section compatibility implementation.

The early boot shim previously returned success without locking. Test real
multithread mutual exclusion, recursive/try behavior, refused handoff while a
native lock is held, then the original PE-ABI bridge calls. PE functions in
this host test are local probes; this is not an ARM64EC guest execution test.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / 'source/ntdll_pe_compat.c').read_text()
loader = (root.parent / 'dlls/ntdll/loader.c').read_text()
start = source.index('struct native_critical_section\n{')
end = source.index('void WINAPI RtlInitializeBitMap(', start)
section = source[start:end]
for function in ('RtlEnterCriticalSection(', 'RtlLeaveCriticalSection(',
                 'RtlTryEnterCriticalSection(', 'RtlAcquirePebLock(',
                 'RtlReleasePebLock(', 'wine_nx_activate_pe_critical_sections('):
    assert function in section, function

helper = loader[loader.index('static NTSTATUS wine_nx_enable_pe_critical_sections(void)'):
                loader.index('/* Only during the first real PE ntdll RtlCreateHeap entry')]
assert 'RtlFindExportedRoutineByName( ntdll, "RtlEnterCriticalSection" )' in helper
assert 'RtlFindExportedRoutineByName( ntdll, "RtlLeaveCriticalSection" )' in helper
assert 'RtlFindExportedRoutineByName( ntdll, "RtlTryEnterCriticalSection" )' in helper
assert loader.index('RtlLeaveCriticalSection( &loader_section );\n    if (!status) status = wine_nx_enable_pe_critical_sections();') > 0
assert 'wine_nx_real_pe_ntdll_for_critical_sections = ntdll->ldr.DllBase;' in loader

fixture = r'''
#define _GNU_SOURCE
#include <pthread.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uintptr_t ULONG_PTR;
typedef int32_t NTSTATUS;
typedef int BOOL;
typedef struct RTL_CRITICAL_SECTION { int dummy; } RTL_CRITICAL_SECTION;
typedef struct PEB { RTL_CRITICAL_SECTION *FastPebLock; } PEB;
typedef struct TEB { PEB *Peb; } TEB;
#define WINAPI
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS 0
#define STATUS_NO_MEMORY ((NTSTATUS)0xc0000017)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000d)
#define STATUS_RESOURCE_NOT_OWNED ((NTSTATUS)0xc0000264)
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xc0000001)
static _Thread_local int local_teb_active = 1;
static RTL_CRITICAL_SECTION peb_lock;
static PEB peb = { &peb_lock };
static TEB teb = { &peb };
static TEB *NtCurrentTeb(void) { return local_teb_active ? &teb : NULL; }
static pthread_mutex_t pe_lock = PTHREAD_MUTEX_INITIALIZER;
static unsigned bridge_calls, pe_enters, pe_leaves, pe_tries;
static ULONG_PTR pe_enter(void *crit) {
    assert(crit);
    assert(pthread_mutex_lock(&pe_lock) == 0);
    ++pe_enters;
    return 0;
}
static ULONG_PTR pe_leave(void *crit) {
    assert(crit);
    ++pe_leaves;
    assert(pthread_mutex_unlock(&pe_lock) == 0);
    return 0;
}
static ULONG_PTR pe_try(void *crit) {
    assert(crit);
    ++pe_tries;
    int status = pthread_mutex_trylock(&pe_lock);
    return status == 0;
}
ULONG_PTR wine_nx_invoke_pe_bootstrap_abi(void *func, TEB *active,
      ULONG_PTR a0, ULONG_PTR a1, ULONG_PTR a2, ULONG_PTR a3, ULONG_PTR a4, ULONG_PTR a5)
{
    assert(active == &teb && !a1 && !a2 && !a3 && !a4 && !a5);
    ++bridge_calls;
    return ((ULONG_PTR (*)(void *))func)((void *)a0);
}
'''
tests = r'''
static RTL_CRITICAL_SECTION shared;
static unsigned long long counter;
enum { LOOPS = 12000, THREADS = 4 };
static void *work(void *arg)
{
    RTL_CRITICAL_SECTION *crit = arg;
    for (int i = 0; i < LOOPS; i++)
    {
        assert(RtlEnterCriticalSection(crit) == STATUS_SUCCESS);
        unsigned long long saved = counter;
        counter = saved + 1;
        assert(RtlLeaveCriticalSection(crit) == STATUS_SUCCESS);
    }
    return NULL;
}
static void *contend_try(void *arg)
{
    int *result = arg;
    *result = RtlTryEnterCriticalSection(&shared);
    if (*result) RtlLeaveCriticalSection(&shared);
    return NULL;
}
int main(void)
{
    pthread_t threads[THREADS], contestant;
    assert(RtlEnterCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlTryEnterCriticalSection(&shared));
    assert(RtlEnterCriticalSection(&shared) == STATUS_SUCCESS);
    int succeeded = -1;
    assert(!pthread_create(&contestant, NULL, contend_try, &succeeded));
    pthread_join(contestant, NULL);
    assert(succeeded == 0);
    assert(!wine_nx_activate_pe_critical_sections((void *)pe_enter, (void *)pe_leave, (void *)pe_try));
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    for (int i = 0; i < THREADS; i++)
        assert(!pthread_create(&threads[i], NULL, work, &shared));
    for (int i = 0; i < THREADS; i++) pthread_join(threads[i], NULL);
    assert(counter == (unsigned long long)LOOPS * THREADS);
    assert(bridge_calls == 0);
    assert(wine_nx_activate_pe_critical_sections((void *)pe_enter, (void *)pe_leave, (void *)pe_try));
    assert(RtlEnterCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlTryEnterCriticalSection(&shared));
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    RtlAcquirePebLock();
    RtlReleasePebLock();
    assert(pe_enters == 2 && pe_leaves == 3 && pe_tries == 1);
    assert(bridge_calls == 6);
    local_teb_active = 0;
    assert(RtlEnterCriticalSection(&shared) == STATUS_SUCCESS);
    assert(RtlLeaveCriticalSection(&shared) == STATUS_SUCCESS);
    assert(bridge_calls == 6);
    puts("Wine NX2 native/PE critical-section bridge: threads/recursion/try/PEB/handoff PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='wine-nx-cs-bridge-') as directory:
    path = Path(directory)
    (path / 'bridge.c').write_text(fixture + section + tests)
    cc = os.environ.get('CC') or shutil.which('gcc') or shutil.which('clang')
    if not cc:
        raise RuntimeError('host compiler missing')
    subprocess.run([cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                    '-fsanitize=address,undefined', str(path / 'bridge.c'),
                    '-o', str(path / 'bridge')], check=True)
    subprocess.run([str(path / 'bridge')], check=True)
