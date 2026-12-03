/* Copyright 2026 Autorun NX2 contributors. LGPL-2.1-or-later.
 *
 * The NX2 allocator uses libounce's real malloc implementation. The Switch 1
 * allocator's private newlib heap split cannot coexist with libounce's
 * _malloc_r. libounce's heap API reports free whole units inside mimalloc's
 * heap; Horizon also reports memory the process has not claimed yet.
 */
#include <switch.h>
#include <switch2/memory/heap.h>
#include <errno.h>
#include <malloc.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "native_heap.h"

static bool query_remaining(uint64_t *remaining)
{
    u64 total = 0, used = 0;
    if (R_FAILED(svcGetInfo(&total, InfoType_TotalMemorySize, CUR_PROCESS_HANDLE, 0)) ||
        R_FAILED(svcGetInfo(&used, InfoType_UsedMemorySize, CUR_PROCESS_HANDLE, 0)) ||
        used > total)
        return false;
    /* UsedMemorySize includes the loader's entire mimalloc heap, including
     * its unallocated units. Add those units to unclaimed process memory. */
    uint64_t unclaimed = total - used;
    uint64_t heap_free = heapGetFreeSize();
    *remaining = heap_free > total - unclaimed ? total : unclaimed + heap_free;
    return true;
}

void *wine_nx_native_malloc(struct _reent *reent, size_t size)
{
    (void)reent;
    return malloc(size);
}

void *wine_nx_native_calloc(struct _reent *reent, size_t count, size_t size)
{
    (void)reent;
    return calloc(count, size);
}

void *wine_nx_native_memalign(struct _reent *reent, size_t alignment, size_t size)
{
    (void)reent;
    if (!alignment || (alignment & (alignment - 1)))
    {
        errno = EINVAL;
        return NULL;
    }
    return memalign(alignment, size);
}

void *wine_nx_native_realloc(struct _reent *reent, void *pointer, size_t size)
{
    (void)reent;
    return realloc(pointer, size);
}

void wine_nx_native_free_cached(void *const *pointers, unsigned int count, size_t bytes)
{
    (void)bytes;
    for (unsigned int i = 0; i < count; ++i) free(pointers[i]);
}

size_t wine_nx_native_heap_free_lower_bound(void)
{
    /* A process-wide estimate cannot guarantee contiguous heap allocation. */
    return 0;
}

size_t wine_nx_native_heap_free_estimate(size_t *lower_bound)
{
    if (lower_bound) *lower_bound = 0;
    uint64_t available;
    return query_remaining(&available) ? (size_t)available : 0;
}

size_t wine_nx_native_heap_free_exact(void)
{
    /* No libounce API guarantees an exact free-heap accounting result. */
    return 0;
}

void wine_nx_native_heap_note_small_allocation(size_t size)
{
    (void)size;
}

void wine_nx_native_heap_stats(struct wine_nx_native_heap_stats *stats)
{
    if (!stats) return;
    memset(stats, 0, sizeof(*stats));
    /* complete=0 indicates that detailed heap statistics are unavailable. */
}

bool __wrap_os_get_available_system_memory(uint64_t *available)
{
    return available && query_remaining(available);
}
