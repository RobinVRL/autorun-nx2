#!/usr/bin/env python3
"""Execute Wine's native ELF environment bridge against real UTF-16 blocks.

These functions previously returned VARIABLE_NOT_FOUND or silently copied
unexpanded %VARIABLE% strings, breaking native DLL search and process setup.
The extracted code is the production implementation; external TEB/PEB locks
are ordinary host fixture hooks. This is not a Switch 2 gameplay test.
"""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
source = (root / 'source/ntdll_pe_compat.c').read_text()
start = source.index('static const WCHAR *nx_find_environment_variable(')
end = source.index('static RTL_BALANCED_NODE *nx_rtl_node_parent(', start)
real = source[start:end]
assert all(s in real for s in ('RtlQueryEnvironmentVariable(', 'RtlQueryEnvironmentVariable_U(',
                             'RtlExpandEnvironmentStrings(', 'nx_find_environment_variable(',
                             'RtlAcquirePebLock()', 'RtlReleasePebLock()'))
assert 'STATUS_BUFFER_TOO_SMALL' in real
fixture = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
typedef uint16_t WCHAR, USHORT;
typedef uint32_t ULONG;
typedef size_t SIZE_T;
typedef int32_t NTSTATUS;
typedef int BOOL;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
typedef struct { WCHAR *Environment; } RTL_USER_PROCESS_PARAMETERS;
typedef struct { RTL_USER_PROCESS_PARAMETERS *ProcessParameters; } PEB;
typedef struct { PEB *Peb; } TEB;
#define WINAPI
#define TRUE 1
#define FALSE 0
#define STATUS_VARIABLE_NOT_FOUND ((NTSTATUS)0xc0000100)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xc0000023)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xc000000d)
#define STATUS_INTEGER_OVERFLOW ((NTSTATUS)0xc0000095)
#define STATUS_SUCCESS 0
static WCHAR env_data[] = {
    'P','A','T','H','=','C',':','\\','G','a','m','e','s',0,
    'T','E','M','P','=','C',':','\\','T','m','p',0,
    '=','C',':','=','C',':','\\','D','r','i','v','e',0,
    0 };
static RTL_USER_PROCESS_PARAMETERS params = { env_data };
static PEB peb = { &params };
static TEB teb = { &peb };
static _Thread_local int teb_available = 1;
static TEB *NtCurrentTeb(void) { return teb_available ? &teb : NULL; }
static pthread_mutex_t peb_mutex = PTHREAD_MUTEX_INITIALIZER;
static int locks, unlocks;
static void RtlAcquirePebLock(void) { assert(!pthread_mutex_lock(&peb_mutex)); ++locks; }
static void RtlReleasePebLock(void) { ++unlocks; assert(!pthread_mutex_unlock(&peb_mutex)); }
static SIZE_T strlenW(const WCHAR *s) { const WCHAR *p=s; while(*p) p++; return (SIZE_T)(p-s); }
static WCHAR lower(WCHAR c) { return c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c; }
static int RtlCompareUnicodeStrings(const WCHAR *a,SIZE_T alen,const WCHAR *b,SIZE_T blen, BOOL insensitive) {
    if (alen != blen) return alen < blen ? -1 : 1;
    for (SIZE_T i=0;i<alen;i++) {
        WCHAR c1=insensitive?lower(a[i]):a[i],c2=insensitive?lower(b[i]):b[i];
        if(c1!=c2) return c1<c2 ? -1 : 1;
    }
    return 0;
}
static void to_w(WCHAR *out,const char *a) { while ((*out++=(unsigned char)*a++)); }
static int eq(const WCHAR *w,const char *ascii) { for (;*ascii&&*w;w++,ascii++) if (*w!=(unsigned char)*ascii) return 0;return !*ascii&&!*w; }
'''
tests = r'''
int main(void)
{
    WCHAR path[64], temp[64], missing[64], data[64];
    WCHAR name[64], source[128], out[128];
    SIZE_T len = 999;
    to_w(path, "Path");
    to_w(temp, "temp");
    to_w(missing, "NEVER");
    memset(data,0xcc,sizeof(data));
    assert(RtlQueryEnvironmentVariable(NULL,path,4,data,64,&len) == STATUS_SUCCESS);
    assert(len == 8 && eq(data,"C:\\Games"));
    assert(locks == 1 && unlocks == 1);
    assert(RtlQueryEnvironmentVariable(NULL,temp,4,data,8,&len) == STATUS_SUCCESS);
    assert(len == 6 && eq(data,"C:\\Tmp"));
    assert(RtlQueryEnvironmentVariable(NULL,path,4,data,4,&len) == STATUS_BUFFER_TOO_SMALL && len == 9);
    assert(RtlQueryEnvironmentVariable(NULL,missing,5,data,64,&len) == STATUS_VARIABLE_NOT_FOUND && len == 0);
    assert(RtlQueryEnvironmentVariable(NULL,path,0,data,64,&len) == STATUS_VARIABLE_NOT_FOUND);
    to_w(name,"PATH");
    UNICODE_STRING in = {(USHORT)(4*sizeof(WCHAR)),(USHORT)sizeof(name),name};
    UNICODE_STRING result = {0,(USHORT)sizeof(data),data};
    assert(RtlQueryEnvironmentVariable_U(NULL,&in,&result) == STATUS_SUCCESS);
    assert(result.Length == 8*sizeof(WCHAR) && eq(data,"C:\\Games"));
    memset(data,0xcc,sizeof(data));
    result.MaximumLength = result.Length;
    assert(RtlQueryEnvironmentVariable_U(NULL,&in,&result) == STATUS_SUCCESS);
    assert(result.Length == 16 && data[7]=='s' && data[8]==0xcccc);
    result.MaximumLength = 4;
    assert(RtlQueryEnvironmentVariable_U(NULL,&in,&result) == STATUS_BUFFER_TOO_SMALL &&
           result.Length == 16);
    result.MaximumLength = sizeof(data);
    to_w(source, "%path%\\demo.exe");
    assert(RtlExpandEnvironmentStrings(NULL,source,15,out,128,&len) == STATUS_SUCCESS);
    assert(eq(out,"C:\\Games\\demo.exe") && len == 18);
    to_w(source, "%never%\\%TEMP%");
    assert(RtlExpandEnvironmentStrings(NULL,source,14,out,128,&len) == STATUS_SUCCESS);
    assert(eq(out,"%never%\\C:\\Tmp"));
    assert(len == 15);
    to_w(source,"plain");
    assert(RtlExpandEnvironmentStrings(NULL,source,5,out,128,&len) == STATUS_SUCCESS);
    assert(eq(out,"plain") && len == 6);
    assert(RtlExpandEnvironmentStrings(NULL,source,5,out,3,&len) == STATUS_BUFFER_TOO_SMALL && len == 6);
    assert(RtlExpandEnvironmentStrings(NULL,source,5,NULL,0,&len) == STATUS_BUFFER_TOO_SMALL && len == 6);
    /* Explicit environment must neither ask the PEB lock nor require a TEB. */
    int prior_locks = locks;
    teb_available = 0;
    assert(RtlQueryEnvironmentVariable(env_data,path,4,data,64,&len) == STATUS_SUCCESS);
    assert(RtlExpandEnvironmentStrings(env_data,source,5,out,128,&len) == STATUS_SUCCESS);
    assert(locks == prior_locks);
    assert(RtlQueryEnvironmentVariable(NULL,path,4,data,64,&len) == STATUS_VARIABLE_NOT_FOUND);
    assert(locks == unlocks);
    puts("Wine NX2 environment: UTF16 lookup, casefold, length, expansion, PEB lock, missing TEB PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='wine-nx-env-') as directory:
    path = Path(directory)
    (path / 'env.c').write_text(fixture + real + tests)
    cc = os.environ.get('CC') or shutil.which('gcc') or shutil.which('clang')
    if not cc:
        raise RuntimeError('host compiler not found')
    subprocess.run([cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                    '-fsanitize=address,undefined', str(path / 'env.c'), '-o', str(path / 'env')], check=True)
    subprocess.run([str(path / 'env')], check=True)
