#include <ctype.h>
#include <pthread.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "ntstatus.h"
#define WIN32_NO_STATUS
#include "windef.h"
#include "winbase.h"
#include "winnt.h"
#include "winternl.h"
#include "wine/exception.h"

struct heap_block
{
    SIZE_T size;
};

static WCHAR fold_wchar( WCHAR ch )
{
    if (ch >= 'A' && ch <= 'Z') return ch - 'A' + 'a';
    return ch;
}

static HANDLE process_heap(void)
{
    return NtCurrentTeb()->Peb->ProcessHeap;
}

static SIZE_T strlenW( const WCHAR *str )
{
    const WCHAR *ptr = str;

    while (*ptr) ptr++;
    return ptr - str;
}

static WCHAR *strrchrW( WCHAR *str, WCHAR ch )
{
    WCHAR *ret = NULL;

    for (; *str; str++) if (*str == ch) ret = str;
    return ret;
}

HANDLE WINAPI RtlCreateHeap( ULONG flags, void *addr, SIZE_T total_size, SIZE_T commit_size,
                             void *lock, PRTL_HEAP_PARAMETERS params )
{
    (void)flags;
    (void)addr;
    (void)total_size;
    (void)commit_size;
    (void)lock;
    (void)params;
    return (HANDLE)(uintptr_t)0x1000;
}

void *WINAPI RtlAllocateHeap( HANDLE heap, ULONG flags, SIZE_T size )
{
    struct heap_block *block;

    (void)heap;
    block = (flags & HEAP_ZERO_MEMORY) ? calloc( 1, sizeof(*block) + size )
                                       : malloc( sizeof(*block) + size );
    if (!block) return NULL;
    block->size = size;
    return block + 1;
}

BOOLEAN WINAPI RtlFreeHeap( HANDLE heap, ULONG flags, void *ptr )
{
    (void)heap;
    (void)flags;
    if (ptr) free( ((struct heap_block *)ptr) - 1 );
    return TRUE;
}

void *WINAPI RtlReAllocateHeap( HANDLE heap, ULONG flags, void *ptr, SIZE_T size )
{
    struct heap_block *old_block, *new_block;
    SIZE_T old_size = 0;

    (void)heap;
    if (!ptr) return RtlAllocateHeap( heap, flags, size );
    old_block = ((struct heap_block *)ptr) - 1;
    old_size = old_block->size;
    new_block = realloc( old_block, sizeof(*new_block) + size );
    if (!new_block) return NULL;
    if ((flags & HEAP_ZERO_MEMORY) && size > old_size)
        memset( (char *)(new_block + 1) + old_size, 0, size - old_size );
    new_block->size = size;
    return new_block + 1;
}

SIZE_T WINAPI RtlSizeHeap( HANDLE heap, ULONG flags, const void *ptr )
{
    (void)heap;
    (void)flags;
    if (!ptr) return ~(SIZE_T)0;
    return (((const struct heap_block *)ptr) - 1)->size;
}

/*
 * The native ELF loader uses the very same RTL_CRITICAL_SECTION objects
 * published to the PE PEB (LoaderLock, FastPebLock, etc.). Returning success
 * without locking used to permit simultaneous linked-list and RB-tree edits.
 *
 * Before the matching PE ntdll has completed its own bootstrap, use real
 * native recursive mutexes keyed by the critical section address. This
 * bootstrap phase has one Wine application thread. After bootstrapping has
 * left the loader lock, hand all further calls to the PE ntdll's real Wine
 * synchronization routines; both native loader and Windows DLLs then use
 * exactly the same Windows lock implementation and bookkeeping.
 *
 * The registry guard serializes the one-way transition with native entries,
 * including blocked ones. Never switch while a native holder exists.
 * These states deliberately live until process exit; startup-only locks are
 * never relocated or freed out from under a waiting native thread.
 */
struct native_critical_section
{
    RTL_CRITICAL_SECTION *address;
    pthread_mutex_t mutex;
    struct native_critical_section *next;
};

static pthread_mutex_t native_critical_guard = PTHREAD_MUTEX_INITIALIZER;
static struct native_critical_section *native_critical_sections;
static unsigned int native_critical_inflight;
static void *pe_critical_enter, *pe_critical_leave, *pe_critical_try;
static int pe_critical_ready;

extern ULONG_PTR wine_nx_invoke_pe_bootstrap_abi( void *func, TEB *teb,
                                                  ULONG_PTR a0, ULONG_PTR a1,
                                                  ULONG_PTR a2, ULONG_PTR a3,
                                                  ULONG_PTR a4, ULONG_PTR a5 );

static struct native_critical_section *find_native_critical( RTL_CRITICAL_SECTION *crit, int create )
{
    struct native_critical_section *entry;
    pthread_mutexattr_t attributes;

    for (entry = native_critical_sections; entry; entry = entry->next)
        if (entry->address == crit) return entry;
    if (!create || !(entry = calloc( 1, sizeof(*entry) ))) return NULL;
    if (pthread_mutexattr_init( &attributes ))
    {
        free( entry );
        return NULL;
    }
    if (pthread_mutexattr_settype( &attributes, PTHREAD_MUTEX_RECURSIVE ) ||
        pthread_mutex_init( &entry->mutex, &attributes ))
    {
        pthread_mutexattr_destroy( &attributes );
        free( entry );
        return NULL;
    }
    pthread_mutexattr_destroy( &attributes );
    entry->address = crit;
    entry->next = native_critical_sections;
    native_critical_sections = entry;
    return entry;
}

/* Called only after the native PE bootstrap has returned and its outer loader
 * lock has been released. Refuse partial activation or a live native holder. */
BOOL wine_nx_activate_pe_critical_sections( void *enter, void *leave, void *try_enter )
{
    BOOL ready = FALSE;

    if (!enter || !leave || !try_enter) return FALSE;
    pthread_mutex_lock( &native_critical_guard );
    if (!native_critical_inflight)
    {
        pe_critical_enter = enter;
        pe_critical_leave = leave;
        pe_critical_try = try_enter;
        pe_critical_ready = TRUE;
        ready = TRUE;
    }
    pthread_mutex_unlock( &native_critical_guard );
    return ready;
}

NTSTATUS WINAPI RtlEnterCriticalSection( RTL_CRITICAL_SECTION *crit )
{
    struct native_critical_section *entry;
    TEB *teb;
    int ret;

    if (!crit) return STATUS_INVALID_PARAMETER;
    pthread_mutex_lock( &native_critical_guard );
    teb = NtCurrentTeb();
    if (pe_critical_ready && teb)
    {
        void *func = pe_critical_enter;
        pthread_mutex_unlock( &native_critical_guard );
        return (NTSTATUS)wine_nx_invoke_pe_bootstrap_abi( func, teb, (ULONG_PTR)crit, 0, 0, 0, 0, 0 );
    }
    entry = find_native_critical( crit, 1 );
    if (entry) ++native_critical_inflight;
    pthread_mutex_unlock( &native_critical_guard );
    if (!entry) return STATUS_NO_MEMORY;
    ret = pthread_mutex_lock( &entry->mutex );
    if (ret)
    {
        pthread_mutex_lock( &native_critical_guard );
        --native_critical_inflight;
        pthread_mutex_unlock( &native_critical_guard );
    }
    return ret ? STATUS_UNSUCCESSFUL : STATUS_SUCCESS;
}

NTSTATUS WINAPI RtlLeaveCriticalSection( RTL_CRITICAL_SECTION *crit )
{
    struct native_critical_section *entry;
    TEB *teb;
    int ret;

    if (!crit) return STATUS_INVALID_PARAMETER;
    pthread_mutex_lock( &native_critical_guard );
    teb = NtCurrentTeb();
    if (pe_critical_ready && teb)
    {
        void *func = pe_critical_leave;
        pthread_mutex_unlock( &native_critical_guard );
        return (NTSTATUS)wine_nx_invoke_pe_bootstrap_abi( func, teb, (ULONG_PTR)crit, 0, 0, 0, 0, 0 );
    }
    entry = find_native_critical( crit, 0 );
    if (!entry)
    {
        pthread_mutex_unlock( &native_critical_guard );
        return STATUS_INVALID_PARAMETER;
    }
    pthread_mutex_unlock( &native_critical_guard );
    ret = pthread_mutex_unlock( &entry->mutex );
    if (!ret)
    {
        pthread_mutex_lock( &native_critical_guard );
        --native_critical_inflight;
        pthread_mutex_unlock( &native_critical_guard );
    }
    return ret ? STATUS_RESOURCE_NOT_OWNED : STATUS_SUCCESS;
}

BOOL WINAPI RtlTryEnterCriticalSection( RTL_CRITICAL_SECTION *crit )
{
    struct native_critical_section *entry;
    TEB *teb;
    int ret;

    if (!crit) return FALSE;
    pthread_mutex_lock( &native_critical_guard );
    teb = NtCurrentTeb();
    if (pe_critical_ready && teb)
    {
        void *func = pe_critical_try;
        pthread_mutex_unlock( &native_critical_guard );
        return !!wine_nx_invoke_pe_bootstrap_abi( func, teb, (ULONG_PTR)crit, 0, 0, 0, 0, 0 );
    }
    entry = find_native_critical( crit, 1 );
    if (entry) ++native_critical_inflight;
    pthread_mutex_unlock( &native_critical_guard );
    if (!entry) return FALSE;
    ret = pthread_mutex_trylock( &entry->mutex );
    if (ret)
    {
        pthread_mutex_lock( &native_critical_guard );
        --native_critical_inflight;
        pthread_mutex_unlock( &native_critical_guard );
    }
    return !ret;
}

void WINAPI RtlAcquirePebLock(void)
{
    TEB *teb = NtCurrentTeb();
    if (teb && teb->Peb) RtlEnterCriticalSection( teb->Peb->FastPebLock );
}

void WINAPI RtlReleasePebLock(void)
{
    TEB *teb = NtCurrentTeb();
    if (teb && teb->Peb) RtlLeaveCriticalSection( teb->Peb->FastPebLock );
}

void WINAPI RtlInitializeBitMap( RTL_BITMAP *bitmap, ULONG *buffer, ULONG size )
{
    bitmap->SizeOfBitMap = size;
    bitmap->Buffer = buffer;
}

void WINAPI RtlSetBits( RTL_BITMAP *bitmap, ULONG start, ULONG count )
{
    ULONG i;

    for (i = 0; i < count && start + i < bitmap->SizeOfBitMap; i++)
        bitmap->Buffer[(start + i) / 32] |= 1u << ((start + i) & 31);
}

LONG WINAPI RtlCompareUnicodeStrings( const WCHAR *s1, SIZE_T len1,
                                      const WCHAR *s2, SIZE_T len2, BOOLEAN insensitive )
{
    SIZE_T i, min_len = len1 < len2 ? len1 : len2;

    for (i = 0; i < min_len; i++)
    {
        WCHAR c1 = s1[i], c2 = s2[i];
        if (insensitive)
        {
            c1 = fold_wchar( c1 );
            c2 = fold_wchar( c2 );
        }
        if (c1 != c2) return c1 < c2 ? -1 : 1;
    }
    if (len1 == len2) return 0;
    return len1 < len2 ? -1 : 1;
}

BOOLEAN WINAPI RtlEqualUnicodeString( const UNICODE_STRING *s1, const UNICODE_STRING *s2,
                                      BOOLEAN insensitive )
{
    if (s1->Length != s2->Length) return FALSE;
    return !RtlCompareUnicodeStrings( s1->Buffer, s1->Length / sizeof(WCHAR),
                                      s2->Buffer, s2->Length / sizeof(WCHAR), insensitive );
}

/* Must produce exactly the value dlls/ntdll/locale.c computes in the PE
 * ntdll. The native loader inserts every module's HashLinks node into
 * hash_table[hash % 32], and wine_nx_bind_loader_indexes_v2 makes the PE
 * ntdll search that same table with its own RtlHashUnicodeString. With a
 * different algorithm, PE-side basename lookups probe the wrong bucket:
 * LdrGetDllHandle(L"ntdll.dll") from libwow64fex's CRT init returned
 * STATUS_DLL_NOT_FOUND, and WoW64 startup ended in STATUS_DLL_INIT_FAILED.
 *
 * Wine uses x65599 for both DEFAULT and X65599, upper-casing characters in
 * case-insensitive mode. The native runtime has no NLS case tables, so only
 * ASCII is folded; this equals the PE ntdll's result for every ASCII module
 * name, both before and after its locale tables are loaded. */
NTSTATUS WINAPI RtlHashUnicodeString( const UNICODE_STRING *string, BOOLEAN insensitive,
                                      ULONG algorithm, ULONG *hash )
{
    ULONG value = 0;
    unsigned int i;

    if (!string || !hash) return STATUS_INVALID_PARAMETER;
    if (algorithm != HASH_STRING_ALGORITHM_DEFAULT && algorithm != HASH_STRING_ALGORITHM_X65599)
        return STATUS_INVALID_PARAMETER;

    for (i = 0; i < string->Length / sizeof(WCHAR); i++)
    {
        WCHAR ch = string->Buffer[i];
        if (insensitive && ch >= 'a' && ch <= 'z') ch = ch - 'a' + 'A';
        value = value * 65599 + ch;
    }
    *hash = value;
    return STATUS_SUCCESS;
}

void WINAPI RtlCopyUnicodeString( UNICODE_STRING *dst, const UNICODE_STRING *src )
{
    USHORT len = src->Length < dst->MaximumLength ? src->Length : dst->MaximumLength;

    if (len) memcpy( dst->Buffer, src->Buffer, len );
    dst->Length = len;
    if (dst->Buffer && dst->MaximumLength >= dst->Length + sizeof(WCHAR))
        dst->Buffer[dst->Length / sizeof(WCHAR)] = 0;
}

NTSTATUS WINAPI RtlAppendUnicodeToString( UNICODE_STRING *dst, const WCHAR *src )
{
    SIZE_T src_len = strlenW( src ) * sizeof(WCHAR);

    if (dst->Length + src_len + sizeof(WCHAR) > dst->MaximumLength)
        return STATUS_BUFFER_TOO_SMALL;
    memcpy( (char *)dst->Buffer + dst->Length, src, src_len + sizeof(WCHAR) );
    dst->Length += src_len;
    return STATUS_SUCCESS;
}

NTSTATUS WINAPI RtlDuplicateUnicodeString( int flags, const UNICODE_STRING *src, UNICODE_STRING *dst )
{
    SIZE_T size = src->Length + ((flags & 1) ? sizeof(WCHAR) : 0);

    dst->Length = src->Length;
    dst->MaximumLength = size;
    dst->Buffer = RtlAllocateHeap( process_heap(), 0, size ? size : sizeof(WCHAR) );
    if (!dst->Buffer) return STATUS_NO_MEMORY;
    if (src->Length) memcpy( dst->Buffer, src->Buffer, src->Length );
    if (flags & 1) dst->Buffer[src->Length / sizeof(WCHAR)] = 0;
    return STATUS_SUCCESS;
}

void WINAPI RtlFreeUnicodeString( UNICODE_STRING *str )
{
    if (str && str->Buffer) RtlFreeHeap( process_heap(), 0, str->Buffer );
    if (str) memset( str, 0, sizeof(*str) );
}

BOOLEAN WINAPI RtlCreateUnicodeStringFromAsciiz( UNICODE_STRING *dst, const char *src )
{
    SIZE_T i, len = strlen( src );

    dst->Buffer = RtlAllocateHeap( process_heap(), 0, (len + 1) * sizeof(WCHAR) );
    if (!dst->Buffer) return FALSE;
    for (i = 0; i < len; i++) dst->Buffer[i] = (unsigned char)src[i];
    dst->Buffer[len] = 0;
    dst->Length = len * sizeof(WCHAR);
    dst->MaximumLength = (len + 1) * sizeof(WCHAR);
    return TRUE;
}

void WINAPI RtlInitAnsiString( ANSI_STRING *dst, const char *src )
{
    SIZE_T len = src ? strlen( src ) : 0;

    dst->Length = len;
    dst->MaximumLength = src ? len + 1 : 0;
    dst->Buffer = (char *)src;
}

NTSTATUS WINAPI RtlUnicodeStringToAnsiString( ANSI_STRING *dst, const UNICODE_STRING *src,
                                              BOOLEAN allocate )
{
    SIZE_T i, len = src->Length / sizeof(WCHAR);

    if (allocate)
    {
        dst->Buffer = RtlAllocateHeap( process_heap(), 0, len + 1 );
        if (!dst->Buffer) return STATUS_NO_MEMORY;
        dst->MaximumLength = len + 1;
    }
    else if (dst->MaximumLength <= len) return STATUS_BUFFER_TOO_SMALL;

    for (i = 0; i < len; i++) dst->Buffer[i] = src->Buffer[i] < 0x80 ? src->Buffer[i] : '?';
    dst->Buffer[len] = 0;
    dst->Length = len;
    return STATUS_SUCCESS;
}

void WINAPI RtlFreeAnsiString( ANSI_STRING *str )
{
    if (str && str->Buffer) RtlFreeHeap( process_heap(), 0, str->Buffer );
    if (str) memset( str, 0, sizeof(*str) );
}

RTL_PATH_TYPE WINAPI RtlDetermineDosPathNameType_U( const WCHAR *path )
{
    if (!path || !path[0]) return RtlPathTypeRelative;
    if ((path[0] == '\\' || path[0] == '/') && (path[1] == '\\' || path[1] == '/'))
        return RtlPathTypeLocalDevice;
    if (path[0] && path[1] == ':')
        return (path[2] == '\\' || path[2] == '/') ? RtlPathTypeDriveAbsolute : RtlPathTypeDriveRelative;
    if (path[0] == '\\' || path[0] == '/') return RtlPathTypeRooted;
    return RtlPathTypeRelative;
}

NTSTATUS WINAPI RtlDosPathNameToNtPathName_U_WithStatus( const WCHAR *dos_path,
                                                         UNICODE_STRING *nt_path,
                                                         WCHAR **file_part,
                                                         CURDIR *relative )
{
    static const WCHAR prefix[] = {'\\','?','?','\\',0};
    SIZE_T len = strlenW( dos_path );
    SIZE_T prefix_len = 0;
    WCHAR *slash;

    (void)relative;
    if (dos_path[0] == '\\' && dos_path[1] == '?' && dos_path[2] == '?' && dos_path[3] == '\\')
        prefix_len = 0;
    else prefix_len = 4;

    nt_path->MaximumLength = (prefix_len + len + 1) * sizeof(WCHAR);
    nt_path->Buffer = RtlAllocateHeap( process_heap(), 0, nt_path->MaximumLength );
    if (!nt_path->Buffer) return STATUS_NO_MEMORY;
    if (prefix_len) memcpy( nt_path->Buffer, prefix, prefix_len * sizeof(WCHAR) );
    memcpy( nt_path->Buffer + prefix_len, dos_path, (len + 1) * sizeof(WCHAR) );
    nt_path->Length = (prefix_len + len) * sizeof(WCHAR);

    if (file_part)
    {
        slash = strrchrW( nt_path->Buffer, '\\' );
        *file_part = slash ? slash + 1 : nt_path->Buffer;
    }
    return STATUS_SUCCESS;
}

/* The native loader must resolve its inherited Windows environment while
 * locating DLLs, just as PE ntdll does. The previous unconditional
 * STATUS_VARIABLE_NOT_FOUND made process variables invisible on this side of
 * the ELF/PE boundary, and the old expand routine silently copied %VAR%.
 * Keep the upstream env.c matching and buffer-length conventions. */
static const WCHAR *nx_find_environment_variable( const WCHAR *env, const WCHAR *name, SIZE_T name_len )
{
    while (env && *env)
    {
        SIZE_T len = strlenW( env );
        SIZE_T i;

        if (len > name_len && env[name_len] == '=' &&
            !RtlCompareUnicodeStrings( env, name_len, name, name_len, TRUE ))
        {
            for (i = 1; i < len && env[i] != '='; ++i)
                ;
            if (i == name_len) return env + name_len + 1;
        }
        env += len + 1;
    }
    return NULL;
}

static const WCHAR *nx_current_environment(void)
{
    TEB *teb = NtCurrentTeb();

    return teb && teb->Peb && teb->Peb->ProcessParameters ?
           teb->Peb->ProcessParameters->Environment : NULL;
}

NTSTATUS WINAPI RtlQueryEnvironmentVariable( WCHAR *env, const WCHAR *name, SIZE_T name_len,
                                             WCHAR *value, SIZE_T value_len, SIZE_T *ret_len )
{
    const WCHAR *var;
    SIZE_T len = 0;
    NTSTATUS status = STATUS_VARIABLE_NOT_FOUND;
    BOOL current = !env;

    if (ret_len) *ret_len = 0;
    if (!name || !name_len) return status;
    if (current)
    {
        if (!nx_current_environment()) return status;
        RtlAcquirePebLock();
        env = (WCHAR *)nx_current_environment();
    }
    var = nx_find_environment_variable( env, name, name_len );
    if (var)
    {
        len = strlenW( var );
        if (len <= value_len)
        {
            if (value && value_len) memcpy( value, var, (len < value_len ? len + 1 : len) * sizeof(WCHAR) );
            status = STATUS_SUCCESS;
        }
        else
        {
            len++;
            status = STATUS_BUFFER_TOO_SMALL;
        }
    }
    if (ret_len) *ret_len = len;
    if (current) RtlReleasePebLock();
    return status;
}

NTSTATUS WINAPI RtlQueryEnvironmentVariable_U( WCHAR *env, UNICODE_STRING *name,
                                               UNICODE_STRING *value )
{
    const WCHAR *var;
    SIZE_T bytes;
    NTSTATUS status = STATUS_VARIABLE_NOT_FOUND;
    BOOL current = !env;

    if (!name || !value || !name->Buffer) return STATUS_INVALID_PARAMETER;
    value->Length = 0;
    if (!name->Length) return status;
    if (current)
    {
        if (!nx_current_environment()) return status;
        RtlAcquirePebLock();
        env = (WCHAR *)nx_current_environment();
    }
    var = nx_find_environment_variable( env, name->Buffer, name->Length / sizeof(WCHAR) );
    if (var)
    {
        bytes = strlenW( var ) * sizeof(WCHAR);
        if (bytes > 0xffff) status = STATUS_BUFFER_TOO_SMALL;
        else
        {
            value->Length = (USHORT)bytes;
            if (bytes <= value->MaximumLength && (value->Buffer || !bytes))
            {
                if (value->Buffer)
                    memmove( value->Buffer, var,
                             bytes + sizeof(WCHAR) <= value->MaximumLength ? bytes + sizeof(WCHAR) : bytes );
                status = STATUS_SUCCESS;
            }
            else status = STATUS_BUFFER_TOO_SMALL;
        }
    }
    if (current) RtlReleasePebLock();
    return status;
}

NTSTATUS WINAPI RtlExpandEnvironmentStrings( const WCHAR *env, WCHAR *src, SIZE_T src_len,
                                             WCHAR *dst, SIZE_T dst_len, SIZE_T *ret_len )
{
    SIZE_T required = 1, available = dst ? dst_len : 0;
    BOOL truncated = !dst || !dst_len;
    BOOL current = !env;
    WCHAR *out = dst;

    if (!src && src_len) return STATUS_INVALID_PARAMETER;
    if (current)
    {
        if (!nx_current_environment()) return STATUS_VARIABLE_NOT_FOUND;
        RtlAcquirePebLock();
        env = nx_current_environment();
    }
    while (src_len)
    {
        const WCHAR *var = src;
        SIZE_T len, copy;

        if (*src != '%')
        {
            for (len = 0; len < src_len && src[len] != '%'; ++len)
                ;
            src += len;
            src_len -= len;
        }
        else
        {
            for (len = 1; len < src_len && src[len] != '%'; ++len)
                ;
            if (len < src_len)
            {
                if ((var = nx_find_environment_variable( env, src + 1, len - 1 )))
                {
                    src += len + 1;
                    src_len -= len + 1;
                    len = strlenW( var );
                }
                else
                {
                    var = src;
                    ++len;
                    src += len;
                    src_len -= len;
                }
            }
            else
            {
                var = src;
                src += len;
                src_len = 0;
            }
        }
        if (len > ~(SIZE_T)0 - required)
        {
            if (current) RtlReleasePebLock();
            return STATUS_INTEGER_OVERFLOW;
        }
        required += len;
        /* Wine's expansion does not copy part of a resolved variable. Literal
         * chunks may be truncated, but still reserve the NUL terminator. */
        copy = len;
        if (available <= len)
        {
            copy = 0;
            truncated = TRUE;
        }
        if (available && out)
        {
            if (copy) memmove( out, var, copy * sizeof(WCHAR) );
            if (copy) out += copy;
            available -= copy;
            *out = 0;
        }
    }
    if (current) RtlReleasePebLock();
    if (ret_len) *ret_len = required;
    if (available && out) *out = 0;
    return truncated ? STATUS_BUFFER_TOO_SMALL : STATUS_SUCCESS;
}

/*
 * These nodes are Wine's live DLL base-address index, not a throwaway
 * bootstrap list. The earlier shim never balanced insertions and silently
 * ignored removals; unloading a DLL left pointers to freed WINE_MODREF
 * entries in the tree, poisoning later lookups and unwind/module resolution.
 * Keep the exact Windows RTL_BALANCED_NODE parent/color representation and
 * the same rotation/rebalancing algorithm as dlls/ntdll/rtl.c.
 */
static RTL_BALANCED_NODE *nx_rtl_node_parent( RTL_BALANCED_NODE *node )
{
    return (RTL_BALANCED_NODE *)(node->ParentValue &
                                 ~(ULONG_PTR)RTL_BALANCED_NODE_RESERVED_PARENT_MASK);
}

static void nx_rtl_set_node_parent( RTL_BALANCED_NODE *node, RTL_BALANCED_NODE *parent )
{
    node->ParentValue = (ULONG_PTR)parent |
                        (node->ParentValue & RTL_BALANCED_NODE_RESERVED_PARENT_MASK);
}

static void nx_rtl_rotate( RTL_RB_TREE *tree, RTL_BALANCED_NODE *node, int right )
{
    RTL_BALANCED_NODE *child = node->Children[!right];
    RTL_BALANCED_NODE *parent = nx_rtl_node_parent( node );

    if (!parent)                tree->root = child;
    else if (parent->Left == node) parent->Left = child;
    else                        parent->Right = child;
    node->Children[!right] = child->Children[right];
    if (node->Children[!right]) nx_rtl_set_node_parent( node->Children[!right], node );
    child->Children[right] = node;
    nx_rtl_set_node_parent( child, parent );
    nx_rtl_set_node_parent( node, child );
}

static void nx_rtl_flip_color( RTL_BALANCED_NODE *node )
{
    node->Red = !node->Red;
    node->Left->Red = !node->Left->Red;
    node->Right->Red = !node->Right->Red;
}

void WINAPI RtlRbInsertNodeEx( RTL_RB_TREE *tree, RTL_BALANCED_NODE *parent,
                               BOOLEAN right, RTL_BALANCED_NODE *node )
{
    RTL_BALANCED_NODE *grandparent;

    node->ParentValue = (ULONG_PTR)parent;
    node->Left = NULL;
    node->Right = NULL;
    if (!parent)
    {
        tree->root = tree->min = node;
        return;
    }
    if (right > 1 || parent->Children[right]) return;

    node->Red = 1;
    parent->Children[right] = node;
    if (tree->min == parent && parent->Left == node) tree->min = node;
    grandparent = nx_rtl_node_parent( parent );
    while (parent->Red)
    {
        right = (parent == grandparent->Right);
        if (grandparent->Children[!right] && grandparent->Children[!right]->Red)
        {
            node = grandparent;
            nx_rtl_flip_color( node );
            if (!(parent = nx_rtl_node_parent( node ))) break;
            grandparent = nx_rtl_node_parent( parent );
            continue;
        }
        if (node == parent->Children[!right])
        {
            node = parent;
            nx_rtl_rotate( tree, node, right );
            parent = nx_rtl_node_parent( node );
            grandparent = nx_rtl_node_parent( parent );
        }
        parent->Red = 0;
        grandparent->Red = 1;
        nx_rtl_rotate( tree, grandparent, !right );
    }
    tree->root->Red = 0;
}

void WINAPI RtlRbRemoveNode( RTL_RB_TREE *tree, RTL_BALANCED_NODE *node )
{
    RTL_BALANCED_NODE *iter = NULL, *child, *parent, *sibling;
    BOOL need_fixup;
    int right;

    if (node->Right && (node->Left || tree->min == node))
    {
        for (iter = node->Right; iter->Left; iter = iter->Left)
            ;
        if (tree->min == node) tree->min = iter;
    }
    else if (tree->min == node) tree->min = nx_rtl_node_parent( node );
    if (!iter || !node->Left) iter = node;

    child = iter->Left ? iter->Left : iter->Right;
    if (!(parent = nx_rtl_node_parent( iter ))) tree->root = child;
    else if (iter == parent->Left)              parent->Left = child;
    else                                        parent->Right = child;
    if (child) nx_rtl_set_node_parent( child, parent );
    need_fixup = !iter->Red;

    if (node != iter)
    {
        *iter = *node;
        if (!(sibling = nx_rtl_node_parent( iter ))) tree->root = iter;
        else if (node == sibling->Left)             sibling->Left = iter;
        else                                        sibling->Right = iter;
        if (iter->Right) nx_rtl_set_node_parent( iter->Right, iter );
        if (iter->Left)  nx_rtl_set_node_parent( iter->Left, iter );
        if (parent == node) parent = iter;
    }

    if (!need_fixup)
    {
        if (tree->root) tree->root->Red = 0;
        return;
    }
    while (parent && !(child && child->Red))
    {
        right = (child == parent->Right);
        sibling = parent->Children[!right];
        if (sibling->Red)
        {
            sibling->Red = 0;
            parent->Red = 1;
            nx_rtl_rotate( tree, parent, right );
            sibling = parent->Children[!right];
        }
        if ((sibling->Left && sibling->Left->Red) || (sibling->Right && sibling->Right->Red))
        {
            if (!(sibling->Children[!right] && sibling->Children[!right]->Red))
            {
                sibling->Children[right]->Red = 0;
                sibling->Red = 1;
                nx_rtl_rotate( tree, sibling, !right );
                sibling = parent->Children[!right];
            }
            sibling->Red = parent->Red;
            parent->Red = 0;
            if (sibling->Children[!right]) sibling->Children[!right]->Red = 0;
            nx_rtl_rotate( tree, parent, right );
            child = NULL;
            break;
        }
        sibling->Red = 1;
        child = parent;
        parent = nx_rtl_node_parent( child );
    }
    if (child) child->Red = 0;
    if (tree->root) tree->root->Red = 0;
}

ULONG WINAPI RtlRandom( ULONG *seed )
{
    *seed = *seed * 1103515245 + 12345;
    return (*seed >> 16) & 0x7fff;
}

NTSTATUS WINAPI RtlActivateActivationContext( DWORD flags, struct _ACTIVATION_CONTEXT *ctx,
                                              ULONG_PTR *cookie )
{
    (void)flags;
    (void)ctx;
    if (cookie) *cookie = 0;
    return STATUS_SUCCESS;
}

void WINAPI RtlDeactivateActivationContext( DWORD flags, ULONG_PTR cookie )
{
    (void)flags;
    (void)cookie;
}

NTSTATUS WINAPI RtlCreateActivationContext( struct _ACTIVATION_CONTEXT **ctx, const void *ptr )
{
    (void)ctx;
    (void)ptr;
    return STATUS_SXS_KEY_NOT_FOUND;
}

void WINAPI RtlReleaseActivationContext( struct _ACTIVATION_CONTEXT *ctx )
{
    (void)ctx;
}

NTSTATUS WINAPI RtlFindActivationContextSectionString( ULONG flags, const GUID *guid,
                                                       ULONG section, const UNICODE_STRING *name,
                                                       void *data )
{
    (void)flags;
    (void)guid;
    (void)section;
    (void)name;
    (void)data;
    return STATUS_SXS_KEY_NOT_FOUND;
}

NTSTATUS WINAPI RtlQueryInformationActivationContext( ULONG flags, struct _ACTIVATION_CONTEXT *ctx,
                                                      void *subinst, ULONG class, void *buffer,
                                                      SIZE_T size, SIZE_T *needed )
{
    (void)flags;
    (void)ctx;
    (void)subinst;
    (void)class;
    (void)buffer;
    if (needed) *needed = size;
    return STATUS_SXS_KEY_NOT_FOUND;
}

NTSTATUS WINAPI LdrFindResource_U( HMODULE module, const LDR_RESOURCE_INFO *info,
                                   ULONG level, const IMAGE_RESOURCE_DATA_ENTRY **entry )
{
    (void)module;
    (void)info;
    (void)level;
    (void)entry;
    return STATUS_RESOURCE_DATA_NOT_FOUND;
}

BOOL WINAPI IsBadStringPtrW( const WCHAR *str, UINT_PTR max )
{
    (void)str;
    (void)max;
    return FALSE;
}

NTSTATUS WINAPI RtlWow64EnableFsRedirectionEx( ULONG disable, ULONG *old_value )
{
    (void)disable;
    if (old_value) *old_value = 0;
    return STATUS_SUCCESS;
}

void WINAPI RtlRaiseException( EXCEPTION_RECORD *record )
{
    (void)record;
}

void register_module_exception_directory( void *module )
{
    (void)module;
}

void unregister_module_exception_directory( void *module )
{
    (void)module;
}

int __cdecl __wine_setjmpex( __wine_jmp_buf *buf, EXCEPTION_REGISTRATION_RECORD *frame )
{
    (void)buf;
    (void)frame;
    return 0;
}

DWORD __cdecl __wine_exception_handler_page_fault( EXCEPTION_RECORD *record,
                                                   EXCEPTION_REGISTRATION_RECORD *frame,
                                                   CONTEXT *context,
                                                   EXCEPTION_REGISTRATION_RECORD **dispatcher )
{
    (void)record;
    (void)frame;
    (void)context;
    (void)dispatcher;
    return ExceptionContinueSearch;
}

DWORD __cdecl __wine_exception_handler_all( EXCEPTION_RECORD *record,
                                            EXCEPTION_REGISTRATION_RECORD *frame,
                                            CONTEXT *context,
                                            EXCEPTION_REGISTRATION_RECORD **dispatcher )
{
    (void)record;
    (void)frame;
    (void)context;
    (void)dispatcher;
    return ExceptionContinueSearch;
}

void WINAPI LdrInitializeThunk( CONTEXT *context, ULONG_PTR unk2, ULONG_PTR unk3, ULONG_PTR unk4 )
{
    (void)context;
    (void)unk2;
    (void)unk3;
    (void)unk4;
}
