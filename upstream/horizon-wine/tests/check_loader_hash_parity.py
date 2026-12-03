#!/usr/bin/env python3
"""Check that the native loader and the PE ntdll hash module names alike.

The native (ELF) loader inserts each module's HashLinks node into
hash_table[RtlHashUnicodeString(name) % 32], using the shim in
source/ntdll_pe_compat.c. wine_nx_bind_loader_indexes_v2 then points the PE
ntdll at that same table, and the PE ntdll searches it with the real
dlls/ntdll/locale.c RtlHashUnicodeString. If the two disagree, PE-side
LdrGetDllHandle/GetModuleHandle cannot find natively loaded modules (the
PE32 WoW64 libwow64fex "ntdll.dll" lookup failed with STATUS_DLL_NOT_FOUND).

check_loader_indexes.py substitutes its own hash, so it cannot catch this.
This check compiles both production function bodies, unmodified, side by side.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

horizon_wine = Path(__file__).resolve().parents[1]
wine = horizon_wine.parent
compat = (horizon_wine / 'source/ntdll_pe_compat.c').read_text()
locale = (wine / 'dlls/ntdll/locale.c').read_text()


def function(text, signature):
    start = text.index(signature)
    brace = text.index('{', start)
    depth, end = 1, brace + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


signature = 'NTSTATUS WINAPI RtlHashUnicodeString('
native = function(compat, 'static WCHAR fold_wchar(') + '\n' + \
    function(compat, signature).replace('RtlHashUnicodeString', 'native_hash', 1)
pe = function(locale, signature).replace('RtlHashUnicodeString', 'pe_hash', 1)

fixture = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#define WINAPI
typedef unsigned int ULONG, NTSTATUS;
typedef unsigned short WCHAR, USHORT;
typedef unsigned char BOOLEAN;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
#define STATUS_SUCCESS 0
#define STATUS_INVALID_PARAMETER 0xc000000d
#define HASH_STRING_ALGORITHM_DEFAULT 0
#define HASH_STRING_ALGORITHM_X65599 1
#define TRUE 1
#define FALSE 0
#define HASH_MAP_SIZE 32
/* PE ntdll before locale_init(): casemap_ascii (locale_private.h). After it,
 * the default upper-case table maps ASCII identically. */
static struct { const USHORT *UpperCaseTable; } nls_info;
static WCHAR casemap( const USHORT *table, WCHAR ch ) { (void)table; return ch; }
static WCHAR casemap_ascii( WCHAR ch )
{
    if (ch >= 'a' && ch <= 'z') ch -= 'a' - 'A';
    return ch;
}
NATIVE
PE
static void check( const char *name )
{
    WCHAR buffer[64];
    UNICODE_STRING str;
    ULONG a, b, i;
    BOOLEAN insensitive;

    for (i = 0; name[i]; i++) buffer[i] = (unsigned char)name[i];
    str.Buffer = buffer;
    str.Length = str.MaximumLength = i * sizeof(WCHAR);
    for (insensitive = 0; insensitive <= 1; insensitive++)
    {
        assert( native_hash( &str, insensitive, HASH_STRING_ALGORITHM_DEFAULT, &a ) == STATUS_SUCCESS );
        assert( pe_hash( &str, insensitive, HASH_STRING_ALGORITHM_DEFAULT, &b ) == STATUS_SUCCESS );
        if (a != b)
        {
            fprintf( stderr, "FAIL %s insensitive=%u native=%08x/bucket %u pe=%08x/bucket %u\n", name,
                    insensitive, a, a % HASH_MAP_SIZE, b, b % HASH_MAP_SIZE );
            assert( 0 );
        }
        assert( native_hash( &str, insensitive, HASH_STRING_ALGORITHM_X65599, &a ) == STATUS_SUCCESS );
        assert( a == b );
    }
}
int main(void)
{
    static const char *names[] = {
        "ntdll.dll", "NTDLL.DLL", "NtDll.Dll", "wow64.dll", "wow64win.dll", "win32u.dll",
        "libwow64fex.dll", "libarm64ecfex.dll", "winebox64.dll", "kernel32.dll",
        "kernelbase.dll", "ucrtbase.dll", "msvcrt.dll", "user32.dll", "d3d11.dll",
        "dxgi.dll", "vulkan-1.dll", "api-ms-win-crt-runtime-l1-1-0.dll", "a", "",
    };
    UNICODE_STRING str = { 0, 0, NULL };
    ULONG hash, i;

    for (i = 0; i < sizeof(names) / sizeof(names[0]); i++) check( names[i] );
    /* Native and PE case-insensitive lookups must land in the same bucket. */
    {
        WCHAR lower[] = { 'n','t','d','l','l','.','d','l','l' }, upper[] = { 'N','T','D','L','L','.','D','L','L' };
        UNICODE_STRING l = { sizeof(lower), sizeof(lower), lower }, u = { sizeof(upper), sizeof(upper), upper };
        ULONG hl, hu;
        native_hash( &l, TRUE, 0, &hl );
        pe_hash( &u, TRUE, 0, &hu );
        assert( hl == hu );
    }
    assert( native_hash( NULL, TRUE, 0, &hash ) == STATUS_INVALID_PARAMETER );
    assert( native_hash( &str, TRUE, 0, NULL ) == STATUS_INVALID_PARAMETER );
    assert( native_hash( &str, TRUE, 7, &hash ) == pe_hash( &str, TRUE, 7, &hash ) );
    puts( "loader hash parity: PASS" );
    return 0;
}
'''.replace('NATIVE', native).replace('PE\n', pe + '\n', 1)

cc = os.environ.get('CC', 'cc')
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp, 'fixture.c')
    binary = Path(tmp, 'fixture')
    source.write_text(fixture)
    subprocess.run([cc, '-std=c99', '-Wall', '-Werror', '-Wno-unused-function',
                    str(source), '-o', str(binary)], check=True)
    sys.exit(subprocess.run([str(binary)]).returncode)
