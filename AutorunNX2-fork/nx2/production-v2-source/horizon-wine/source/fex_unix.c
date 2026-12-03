#include "config.h"
#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
#include "ntstatus.h"
#define WIN32_NO_STATUS
#include "windef.h"
#include "winternl.h"
#include "wine/unixlib.h"
#include "../fex/unixlib.h"
#include "../fex/nx2_trace.h"
#include "fex_jit.h"

extern NTSTATUS wine_nx_set_fex_code_range( void *base, SIZE_T size, BOOL enable );
extern NTSTATUS wine_nx_fex_protect_code( void *base, BOOL enable );
extern int wine_nx_fex_exception_attach(void);
static pthread_mutex_t allocation_lock = PTHREAD_MUTEX_INITIALIZER;

static NTSTATUS unsupported( void *args )
{
    (void)args;
    return STATUS_NOT_SUPPORTED;
}

static NTSTATUS query( void *args )
{
    struct wine_nx_fex_query *p = args;
    if (p && p->size == sizeof(*p) &&
        (p->version == NX2_FEX_TRACE_QUERY_VERSION || p->version == NX2_FEX_RETURN_QUERY_VERSION))
        return STATUS_SUCCESS;
    if (!p || p->size != sizeof(*p) || p->version != WINE_NX_FEX_ABI_VERSION)
        return STATUS_REVISION_MISMATCH;
    return wine_nx_fex_exception_attach() ? STATUS_NO_MEMORY : STATUS_SUCCESS;
}

static NTSTATUS attach_thread( void *args )
{
    (void)args;
    return wine_nx_fex_exception_attach() ? STATUS_NO_MEMORY : STATUS_SUCCESS;
}

static NTSTATUS protect_code( void *args )
{
    struct wine_nx_fex_protection *p = args;
    if (!p || p->enable > 1) return STATUS_INVALID_PARAMETER;
    return wine_nx_fex_protect_code( (void *)(uintptr_t)p->address, p->enable );
}

static NTSTATUS allocate( void *args )
{
    struct wine_nx_fex_memory *p = args;
    void *rx, *rw;
    NTSTATUS status;
    int error;

    if (!p || !p->size || (p->size & 4095)) return STATUS_INVALID_PARAMETER;
    p->rx = p->rw = 0;
    pthread_mutex_lock( &allocation_lock );
    error = wine_nx_fex_jit_create( p->size, &rx, &rw );
    if (error)
    {
        pthread_mutex_unlock( &allocation_lock );
        return error == EINVAL ? STATUS_INVALID_PARAMETER : STATUS_NO_MEMORY;
    }
    status = wine_nx_set_fex_code_range( rx, p->size, TRUE );
    if (status)
    {
        wine_nx_fex_jit_close( rx );
        pthread_mutex_unlock( &allocation_lock );
        return status;
    }
    p->rx = (ULONG_PTR)rx;
    p->rw = (ULONG_PTR)rw;
    pthread_mutex_unlock( &allocation_lock );
    return STATUS_SUCCESS;
}

static NTSTATUS release( void *args )
{
    struct wine_nx_fex_memory *p = args;
    NTSTATUS status = STATUS_INVALID_PARAMETER;
    void *rx;
    if (!p || !p->size || !p->rx) return STATUS_INVALID_PARAMETER;
    rx = (void *)(ULONG_PTR)p->rx;
    pthread_mutex_lock( &allocation_lock );
    if (wine_nx_fex_jit_size( rx ) != p->size) goto done;
    if ((status = wine_nx_set_fex_code_range( rx, p->size, FALSE ))) goto done;
    if (wine_nx_fex_jit_close( rx ))
    {
        wine_nx_set_fex_code_range( rx, p->size, TRUE );
        status = STATUS_UNSUCCESSFUL;
    }
done:
    pthread_mutex_unlock( &allocation_lock );
    return status;
}

static NTSTATUS flush( void *args )
{
    struct wine_nx_fex_memory *p = args;
    if (!p || wine_nx_fex_jit_flush( (void *)(ULONG_PTR)p->rx, p->size )) return STATUS_INVALID_PARAMETER;
    return STATUS_SUCCESS;
}

static NTSTATUS heap_allocate( void *args )
{
    struct wine_nx_fex_heap *p = args;
    void *pointer;
    if (!p || !p->size || p->size > SIZE_MAX || p->zero > 1) return STATUS_INVALID_PARAMETER;
    pointer = p->zero ? calloc( 1, p->size ) : malloc( p->size );
    p->pointer = (ULONG_PTR)pointer;
    return pointer ? STATUS_SUCCESS : STATUS_NO_MEMORY;
}

static NTSTATUS heap_reallocate( void *args )
{
    struct wine_nx_fex_heap *p = args;
    void *pointer;
    if (!p || !p->size || p->size > SIZE_MAX || p->zero) return STATUS_INVALID_PARAMETER;
    pointer = realloc( (void *)(ULONG_PTR)p->pointer, p->size );
    if (!pointer) return STATUS_NO_MEMORY;
    p->pointer = (ULONG_PTR)pointer;
    return STATUS_SUCCESS;
}

static NTSTATUS heap_free( void *args )
{
    struct wine_nx_fex_heap *p = args;
    if (!p) return STATUS_INVALID_PARAMETER;
    free( (void *)(ULONG_PTR)p->pointer );
    p->pointer = 0;
    return STATUS_SUCCESS;
}


#include <stdio.h>
extern void launch_checkpoint( const char *stage );
extern void *wine_nx_arm64ec_dispatch_ret;
extern int nx2_fex_return_target_valid( const void *target );
static NTSTATUS nx2_fex_register_return( void *args )
{
    struct nx2_fex_return_dispatcher *p = args;
    char message[160];
    if (!p || !nx2_fex_return_target_valid( (const void *)(uintptr_t)p->address ))
        return STATUS_INVALID_ADDRESS;
    __atomic_store_n( &wine_nx_arm64ec_dispatch_ret, (void *)(uintptr_t)p->address, __ATOMIC_RELEASE );
    snprintf( message, sizeof(message), "[FEX RETURN] registered native return dispatcher=%p", wine_nx_arm64ec_dispatch_ret );
    launch_checkpoint( message );
    return STATUS_SUCCESS;
}
C_ASSERT( sizeof(struct nx2_fex_return_dispatcher) == 8 );
static NTSTATUS nx2_fex_stage( void *args )
{
    static unsigned int calls[NX2_FEX_TRACE_STAGE_LIMIT];
    struct nx2_fex_trace *p = args;
    const char *name;
    char line[240];
    if (!p || !p->stage || p->stage >= NX2_FEX_TRACE_STAGE_LIMIT) return STATUS_INVALID_PARAMETER;
    if (__atomic_add_fetch( &calls[p->stage], 1, __ATOMIC_RELAXED ) > 4) return STATUS_SUCCESS;
    switch (p->stage) {
#define NX2_STAGE_NAME(id, symbol, label) case id: name = label; break;
    NX2_FEX_TRACE_STAGES(NX2_STAGE_NAME)
#undef NX2_STAGE_NAME
    default: return STATUS_INVALID_PARAMETER;
    }
    snprintf( line, sizeof(line), "[FEX STAGE] %llu %s value=%llx",
              (unsigned long long)p->stage, name, (unsigned long long)p->value );
    launch_checkpoint( line );
    return STATUS_SUCCESS;
}
C_ASSERT( sizeof(struct nx2_fex_trace) == 16 );
static NTSTATUS nx2_trace_query( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] query begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = query( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] query end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_allocate( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] allocate begin #%u", ordinal );
        launch_checkpoint( line );
        if (args) {
            struct wine_nx_fex_memory *memory = args;
            snprintf( line, sizeof(line), "[FEX ABI MEMORY] size=%llu rx=%llx rw=%llx",
                      (unsigned long long)memory->size, (unsigned long long)memory->rx, (unsigned long long)memory->rw );
            launch_checkpoint( line );
        }

    }
    NTSTATUS status = allocate( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] allocate end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_release( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] release begin #%u", ordinal );
        launch_checkpoint( line );
        if (args) {
            struct wine_nx_fex_memory *memory = args;
            snprintf( line, sizeof(line), "[FEX ABI MEMORY] size=%llu rx=%llx rw=%llx",
                      (unsigned long long)memory->size, (unsigned long long)memory->rx, (unsigned long long)memory->rw );
            launch_checkpoint( line );
        }

    }
    NTSTATUS status = release( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] release end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_flush( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] flush begin #%u", ordinal );
        launch_checkpoint( line );
        if (args) {
            struct wine_nx_fex_memory *memory = args;
            snprintf( line, sizeof(line), "[FEX ABI MEMORY] size=%llu rx=%llx rw=%llx",
                      (unsigned long long)memory->size, (unsigned long long)memory->rx, (unsigned long long)memory->rw );
            launch_checkpoint( line );
        }

    }
    NTSTATUS status = flush( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] flush end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_attach_thread( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] attach_thread begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = attach_thread( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] attach_thread end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_heap_allocate( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_allocate begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = heap_allocate( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_allocate end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_heap_reallocate( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_reallocate begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = heap_reallocate( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_reallocate end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_heap_free( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_free begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = heap_free( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] heap_free end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}
static NTSTATUS nx2_trace_protect_code( void *args )
{
    static unsigned int calls;
    unsigned int ordinal = __atomic_add_fetch( &calls, 1, __ATOMIC_RELAXED );
    char line[200];
    if (ordinal <= 8) {
        snprintf( line, sizeof(line), "[FEX ABI] protect_code begin #%u", ordinal );
        launch_checkpoint( line );

    }
    NTSTATUS status = protect_code( args );
    if (ordinal <= 8 || status) {
        snprintf( line, sizeof(line), "[FEX ABI] protect_code end #%u status=%08x", ordinal, status );
        launch_checkpoint( line );
    }
    return status;
}

const unixlib_entry_t wine_nx_fex_unix_funcs[] =
{
    unsupported, unsupported, unsupported, unsupported, unsupported, unsupported, unsupported,
    nx2_trace_query, nx2_trace_allocate, nx2_trace_release, nx2_trace_flush, nx2_trace_attach_thread, nx2_trace_heap_allocate, nx2_trace_heap_reallocate, nx2_trace_heap_free, nx2_trace_protect_code, nx2_fex_stage, nx2_fex_register_return
};

C_ASSERT( sizeof(struct wine_nx_fex_query) == 8 );
C_ASSERT( sizeof(struct wine_nx_fex_memory) == 24 );
C_ASSERT( sizeof(struct wine_nx_fex_heap) == 24 );
C_ASSERT( sizeof(struct wine_nx_fex_protection) == 16 );

C_ASSERT( NX2_FEX_REGISTER_RETURN_CALL == NX2_FEX_TRACE_CALL + 1 );
C_ASSERT( ARRAY_SIZE(wine_nx_fex_unix_funcs) == NX2_FEX_REGISTER_RETURN_CALL + 1 );
