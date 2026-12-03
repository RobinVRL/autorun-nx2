// SPDX-License-Identifier: GPL-2.0-only
// ldr:ro contexts and the homebrew services session against mocked kernel
// calls and providers. Replies are checked word by word.
#include "../source/session.h"
#include "switch/result.h"
extern "C" {
#include "switch/kernel/svc.h"
}
#include "switch/sf/cmif.h"
#include "switch/sf/hipc.h"
#include <assert.h>
#include <string.h>

static Handle g_closed[8];
static u32 g_closeCount;
static u32 g_mapCount, g_unmapCount;
// roUnmapImage fails with this result for the image at this address.
static Result g_unmapResult;
static u64 g_unmapFailureBase;
static Result g_mapResult;
static u32 g_jitMapCount, g_jitUnmapCount;
static u32 g_dataMapCount, g_dataUnmapCount;
static Result g_dataUnmapResult;
static Result g_dataPermissionResult;
static u32 g_dataPermissionCount;
static u64 g_lastDataPermissionAddress, g_lastDataPermissionSize;
static u32 g_lastDataPermission;
static u32 g_aliasMapCount, g_aliasUnmapCount, g_aliasFlushCount;
static Result g_aliasUnmapResult;
alignas(4096) static u8 g_aliasMemory[0x4000];
static Handle g_controlHandle;
Result roControlAdopt(Handle handle, u64* pid) {
    g_controlHandle = handle;
    *pid = 321;
    return 0;
}
Result roControlCreateHomebrewSession(Handle process, Handle* out) {
    assert(g_controlHandle == 55);
    assert(process == 42);
    *out = 77;
    return 0;
}
Result svcCloseHandle(Handle handle) {
    g_closed[g_closeCount++] = handle;
    return 0;
}

Result svcGetProcessId(u64* pid, Handle handle) {
    if (handle != 42 && handle != 43)
        return 0xd401;
    *pid = 213;
    return 0;
}

Result svcMapProcessCodeMemory(Handle process, u64 destination, u64 source, u64 size) {
    if (destination >= 0x10000000 && destination < 0x11000000) {
        assert(process == 42 && source == 0x50000000 + destination - 0x10000000 &&
               size && !(size & 0xfff) && size <= 0x11000000 - destination);
        g_dataMapCount++;
        return 0;
    }
    if (destination == 0xffe30000) {
        assert(process == 42 && source == 0x44440000 && size == 0x1c0000);
        g_dataMapCount++;
        return 0;
    }
    if (destination == 0x7ffe0000) {
        assert(process == 42 && source == 0x22222000 && size == 0x1000);
        g_dataMapCount++;
        return 0;
    }
    assert(process == 42 && destination >= 0x56789000 &&
           destination < 0x56789000 + RoMaxJit * 0x2000ULL &&
           (destination - 0x56789000) % 0x2000 == 0 &&
           source == destination - 0x44444000 && size == 0x2000);
    g_jitMapCount++;
    return 0;
}

Result svcSetProcessMemoryPermission(Handle process, u64 destination, u64 size, u32 permission) {
    if (destination >= 0x10000000 && destination < 0x11000000) {
        assert(process == 42 && size && !(size & 0xfff) &&
               size <= 0x11000000 - destination);
        assert(permission == Perm_None || permission == Perm_R || permission == Perm_Rw);
        g_dataPermissionCount++;
        g_lastDataPermissionAddress = destination;
        g_lastDataPermissionSize = size;
        g_lastDataPermission = permission;
        return g_dataPermissionResult;
    }
    if (destination == 0xffe30000) {
        assert(process == 42 && size == 0x1c0000 && permission == Perm_Rw);
        return 0;
    }
    if (destination == 0x7ffe0000) {
        assert(process == 42 && size == 0x1000 && (permission == Perm_Rw || permission == Perm_R));
        return 0;
    }
    assert(process == 42 && destination >= 0x56789000 &&
           destination < 0x56789000 + RoMaxJit * 0x2000ULL &&
           (destination - 0x56789000) % 0x2000 == 0 &&
           size == 0x2000 && permission == Perm_Rx);
    return 0;
}

Result svcUnmapProcessCodeMemory(Handle process, u64 destination, u64 source, u64 size) {
    if (destination >= 0x10000000 && destination < 0x11000000) {
        assert(process == 42 && source == 0x50000000 + destination - 0x10000000 &&
               size && !(size & 0xfff) && size <= 0x11000000 - destination);
        if (g_dataUnmapResult) return g_dataUnmapResult;
        g_dataUnmapCount++;
        return 0;
    }
    if (destination >= 0xffe30000 && destination < 0xffff0000) {
        assert(process == 42 && source == 0x44440000 + destination - 0xffe30000 &&
               size && !(size & 0xfff) && destination + size <= 0xffff0000);
        if (g_dataUnmapResult) return g_dataUnmapResult;
        g_dataUnmapCount++;
        return 0;
    }
    if (destination == 0x7ffe0000) {
        assert(process == 42 && source == 0x22222000 && size == 0x1000);
        g_dataUnmapCount++;
        return 0;
    }
    assert(process == 42 && destination >= 0x56789000 &&
           destination < 0x56789000 + RoMaxJit * 0x2000ULL &&
           (destination - 0x56789000) % 0x2000 == 0 &&
           source == destination - 0x44444000 && size == 0x2000);
    g_jitUnmapCount++;
    return 0;
}

extern "C" void virtmemLock(void) {}
extern "C" void virtmemUnlock(void) {}
extern "C" void* virtmemFindAslr(size_t size, size_t guard_size) {
    assert(size <= sizeof(g_aliasMemory) && guard_size == 0x1000);
    return g_aliasMemory;
}
Result svcMapProcessMemory(void* destination, Handle process, u64 source, u64 size) {
    assert(destination == g_aliasMemory && process == 42 &&
           source == 0x56789000 && size == 0x2000);
    g_aliasMapCount++;
    return 0;
}
Result svcUnmapProcessMemory(void* destination, Handle process, u64 source, u64 size) {
    assert(destination == g_aliasMemory && process == 42 &&
           source == 0x56789000 && size == 0x2000);
    g_aliasUnmapCount++;
    return g_aliasUnmapResult;
}
Result svcQueryMemory(MemoryInfo* info, u32* page, u64 address) {
    assert(address == (u64)g_aliasMemory);
    memset(info, 0, sizeof(*info));
    info->addr = address;
    info->size = sizeof(g_aliasMemory);
    info->perm = Perm_Rw;
    *page = 0;
    return 0;
}
Result svcQueryProcessMemory(MemoryInfo* info, u32* page, Handle process, u64 address) {
    assert(process == 42);
    memset(info, 0, sizeof(*info));
    *page = 0;
    if (address >= 0x50000000 && address < 0x51000000) {
        info->addr = 0x50000000;
        info->size = 0x1000000;
        info->type = MemType_Heap;
        info->perm = Perm_Rw;
    } else if (address >= 0x10000000 && address < 0x11000000) {
        info->addr = 0x10000000;
        info->size = 0x1000000;
        info->type = MemType_Unmapped;
    } else if (address == 0x22222000 || address == 0x44440000) {
        info->addr = address;
        info->size = address == 0x22222000 ? 0x1000 : 0x1c0000;
        info->type = MemType_Heap;
        info->perm = Perm_Rw;
    } else {
        assert(address == 0x7ffe0000 || address == 0xffe30000);
        info->addr = address;
        info->size = address == 0x7ffe0000 ? 0x1000 : 0x1c0000;
        info->type = MemType_Unmapped;
    }
    return 0;
}
extern "C" void armDCacheFlush(void* address, size_t size) {
    assert((address == g_aliasMemory || address == g_aliasMemory + 8) &&
           size == sizeof(u32));
    g_aliasFlushCount++;
}

// Sends one of the JIT commands that take a destination, source and size.
static void jitRequest(u32* words, u32 command, u64 destination, u64 source, u64 size);

Result roMapImage(Handle process, const RoImageRequest& request, RoLoadedImage* record,
                  const RoLoadedImage* existing, u32 existing_count, u64* base) {
    assert(process == 42 && request.source == 0x12345000 && request.size == 0x3000);
    assert(record >= existing && record < existing + existing_count);
    g_mapCount++;
    if (g_mapResult)
        return g_mapResult;
    // Each record gets an address of its own.
    *base = 0x45678000 + static_cast<u64>(record - existing) * 0x10000;
    record->base = *base;
    record->mapped = RoImageState_Ready | RoImageState_CodeMapped;
    return 0;
}

Result roUnmapImage(Handle process, RoLoadedImage* record) {
    assert(process == 42 && record->base >= 0x45678000 && (record->base & 0xffff) == 0x8000);
    g_unmapCount++;
    if (g_unmapResult && record->base == g_unmapFailureBase)
        return g_unmapResult;
    record->mapped = 0;
    record->base = 0;
    return 0;
}

// An ldr:ro request as the SDK sends it: RequestWithContext, PID, CMIF at word 8.
static void request(u32 words[64], u32 cmd_id, u32 num_data_words, u32 special, Handle handle) {
    memset(words, 0, 64 * sizeof(*words));
    words[0] = 6;
    words[1] = 0x80000000 | num_data_words;
    words[2] = special;
    words[3] = 213;
    words[5] = handle;
    words[8] = 0x49434653;
    words[9] = 1;
    words[10] = cmd_id;
}

int main(void) {
    RoSession sessions[2] = {0};
    u32 words[64];

    request(words, RoCmd_Initialize, 10, 3, 42);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].process_handle == 42);
    assert(sessions[0].process_id == 213 && g_closeCount == 0);

    // A second Initialize for the same process is rejected; its handle is closed.
    request(words, RoCmd_Initialize, 10, 3, 43);
    roDispatch(sessions, 2, 1, words);
    assert(words[6] == RoResult_BadRequest && g_closeCount == 1);
    assert(g_closed[0] == 43 && sessions[1].process_handle == 0);

    request(words, RoCmd_LoadNrr, 14, 1, 0);
    words[14] = 0x22345000;
    words[16] = 0x1000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].nrr_source[0] == 0x22345000);

    request(words, RoCmd_LoadNro, 18, 1, 0);
    words[14] = 0x12345000;
    words[16] = 0x3000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[1] == 10 && words[8] == 0x45678000);
    assert(g_mapCount == 1 && sessions[0].nro[0].base == 0x45678000);

    request(words, RoCmd_UnloadNro, 12, 1, 0);
    words[14] = 0x45678000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_unmapCount == 1 && sessions[0].nro[0].mapped == 0);

    request(words, RoCmd_LoadNro, 18, 1, 0);
    words[14] = 0x12345000;
    words[16] = 0x3000;
    g_mapResult = RoResult_InvalidNro;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidNro && words[1] == 8 && words[8] == 0);
    assert(g_mapCount == 2 && sessions[0].nro[0].mapped == 0);
    g_mapResult = 0;

    jitRequest(words, RoCmd_MapGuestData, 0x7ffe0000, 0x22222000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_dataMapCount == 1 && sessions[0].guest_data[0].size == 0x1000);
    jitRequest(words, RoCmd_MapGuestData, 0x7ffe0000, 0x22222000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_AlreadyLoaded && g_dataMapCount == 1);
    jitRequest(words, RoCmd_ProtectGuestData, 0x7ffe0000, 0x1000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0);
    jitRequest(words, RoCmd_UnmapGuestData, 0x7ffe0000, 0x22223000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_dataUnmapCount == 0);
    jitRequest(words, RoCmd_UnmapGuestData, 0x7ffe0000, 0x22222000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_dataUnmapCount == 1 && sessions[0].guest_data[0].size == 0);

    // Wine replaces just the header of a larger mapped native DLL, and later
    // removes sections from its middle. Keep the surviving ranges tracked.
    jitRequest(words, RoCmd_MapGuestData, 0xffe30000, 0x44440000, 0x1c0000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0x1c0000);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe30000, 0x44450000, 0x10000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_dataUnmapCount == 1);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe30000, 0x44440000, 0x10000);
    g_dataUnmapResult = RoResult_InvalidAddress;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidAddress && sessions[0].guest_data[0].size == 0x1c0000);
    g_dataUnmapResult = 0;
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe30000, 0x44440000, 0x10000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].destination == 0xffe40000 &&
           sessions[0].guest_data[0].source == 0x44450000 &&
           sessions[0].guest_data[0].size == 0x1b0000);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe80000, 0x44490000, 0x10000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0x40000 &&
           sessions[0].guest_data[1].destination == 0xffe90000 &&
           sessions[0].guest_data[1].size == 0x160000);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffee0000, 0x444f0000, 0x110000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[1].size == 0x50000);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe40000, 0x44450000, 0x40000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0);
    jitRequest(words, RoCmd_UnmapGuestData, 0xffe90000, 0x444a0000, 0x50000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[1].size == 0 && g_dataUnmapCount == 6);

    // Never hand invalid or overflowing ranges to the kernel.
    const u32 maps_before_invalid = g_dataMapCount;
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_dataMapCount == maps_before_invalid);
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0xfffff000, 0x2000);
    words[17] = 0xffffffff;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_dataMapCount == maps_before_invalid);
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0x1000);
    words[15] = 1;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_dataMapCount == maps_before_invalid);

    // If permission setup fails, fully unmap; if that rollback fails, retain
    // ownership and allow the caller to clean the stranded alias explicitly.
    g_dataPermissionResult = RoResult_InvalidAddress;
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0x7000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidAddress && sessions[0].guest_data[0].size == 0);
    g_dataUnmapResult = RoResult_AlreadyLoaded;
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0x7000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_AlreadyLoaded &&
           sessions[0].guest_data[0].size == 0x7000 &&
           sessions[0].guest_data[0].permission == Perm_None);
    g_dataUnmapResult = 0;
    jitRequest(words, RoCmd_UnmapGuestData, 0x10000000, 0x50000000, 0x7000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0);
    g_dataPermissionResult = 0;

    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0x7000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].permission == Perm_Rw);
    // A different destination must not reborrow the same source.
    jitRequest(words, RoCmd_MapGuestData, 0x10008000, 0x50000000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidAddress);
    jitRequest(words, RoCmd_MapGuestData, 0x10001000, 0x50008000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_AlreadyLoaded);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10002000, 0x2000, Perm_R);
    g_dataPermissionResult = RoResult_InvalidAddress;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidAddress &&
           sessions[0].guest_data[0].size == 0x7000 &&
           sessions[0].guest_data[1].size == 0);
    g_dataPermissionResult = 0;
    jitRequest(words, RoCmd_ProtectGuestData, 0x10002000, 0x2000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0x2000 &&
           sessions[0].guest_data[1].destination == 0x10002000 &&
           sessions[0].guest_data[1].source == 0x50002000 &&
           sessions[0].guest_data[1].permission == Perm_R &&
           sessions[0].guest_data[2].destination == 0x10004000 &&
           sessions[0].guest_data[2].permission == Perm_Rw);
    const u32 permission_calls = g_dataPermissionCount;
    jitRequest(words, RoCmd_ProtectGuestData, 0x10002000, 0x2000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_dataPermissionCount == permission_calls);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10003000, 0x1000, Perm_None);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[1].size == 0x1000 &&
           sessions[0].guest_data[3].permission == Perm_None &&
           g_lastDataPermissionAddress == 0x10003000 &&
           g_lastDataPermissionSize == 0x1000 && g_lastDataPermission == Perm_None);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10002000, 0x1000, Perm_Rx);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest);
    // Return all pieces (the physical pages are not recycled until unmap).
    const u32 guest_pieces = 4;
    for (u32 i = 0; i < guest_pieces; i++) {
        const RoGuestDataMapping part = sessions[0].guest_data[i];
        jitRequest(words, RoCmd_UnmapGuestData, part.destination, part.source, part.size);
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && sessions[0].guest_data[i].size == 0);
    }

    // A single request can cover adjacent pieces with different permissions.
    // UnmapCodeMemory supports this even when the kernel stores separate
    // memory-state blocks for the corresponding aliases.
    jitRequest(words, RoCmd_MapGuestData, 0x10000000, 0x50000000, 0x5000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10001000, 0x1000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[1].permission == Perm_R);
    const u32 before_cross_protect = g_dataPermissionCount;
    jitRequest(words, RoCmd_ProtectGuestData, 0x10000000, 0x5000, Perm_None);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_dataPermissionCount == before_cross_protect + 1 &&
           sessions[0].guest_data[0].permission == Perm_None &&
           sessions[0].guest_data[1].permission == Perm_None &&
           sessions[0].guest_data[2].permission == Perm_None);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10000000, 0x5000, Perm_None);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_dataPermissionCount == before_cross_protect + 1);
    jitRequest(words, RoCmd_UnmapGuestData, 0x10000000, 0x50000000, 0x3000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0 &&
           sessions[0].guest_data[1].size == 0 &&
           sessions[0].guest_data[2].destination == 0x10003000 &&
           sessions[0].guest_data[2].size == 0x2000);
    jitRequest(words, RoCmd_UnmapGuestData, 0x10003000, 0x50003000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[2].size == 0);

    // Fill every slot, including the last; an interior split must fail before
    // changing the kernel when there is no spare slot for the right half.
    const u32 before_full = g_dataMapCount;
    for (u32 i = 0; i < RoMaxGuestData; i++) {
        const u64 destination = 0x10000000ull + 0x4000ull * i;
        jitRequest(words, RoCmd_MapGuestData, destination,
                   0x50000000ull + 0x4000ull * i, 0x4000);
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && sessions[0].guest_data[i].size == 0x4000);
    }
    assert(g_dataMapCount == before_full + RoMaxGuestData);
    jitRequest(words, RoCmd_MapGuestData, 0x10800000, 0x50800000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_OutOfAddressSpace &&
           g_dataMapCount == before_full + RoMaxGuestData);
    const u32 before_rejected_split = g_dataUnmapCount;
    const u32 before_rejected_protect = g_dataPermissionCount;
    jitRequest(words, RoCmd_ProtectGuestData, 0x10001000, 0x1000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_OutOfAddressSpace &&
           g_dataPermissionCount == before_rejected_protect &&
           sessions[0].guest_data[0].permission == Perm_Rw);
    jitRequest(words, RoCmd_ProtectGuestData, 0x10000000, 0x4000, Perm_R);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].permission == Perm_R);
    jitRequest(words, RoCmd_UnmapGuestData, 0x10001000, 0x50001000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_OutOfAddressSpace &&
           g_dataUnmapCount == before_rejected_split);
    // A prefix removal needs no new record, even when the table is full.
    jitRequest(words, RoCmd_UnmapGuestData, 0x10000000, 0x50000000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0x3000);
    jitRequest(words, RoCmd_UnmapGuestData, 0x10004000, 0x50004000, 0x4000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[1].size == 0);
    jitRequest(words, RoCmd_UnmapGuestData, 0x10002000, 0x50002000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].guest_data[0].size == 0x1000 &&
           sessions[0].guest_data[1].destination == 0x10003000 &&
           sessions[0].guest_data[1].size == 0x1000);
    for (u32 i = 0; i < RoMaxGuestData; i++) {
        const RoGuestDataMapping part = sessions[0].guest_data[i];
        assert(part.size);
        jitRequest(words, RoCmd_UnmapGuestData, part.destination, part.source, part.size);
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && sessions[0].guest_data[i].size == 0);
    }


    // The loader releases a program and its libraries in one request. An
    // image that cannot be unmapped stays recorded, and the rest are removed.
    for (u32 i = 0; i < 3; i++) {
        request(words, RoCmd_LoadNro, 18, 1, 0);
        words[14] = 0x12345000;
        words[16] = 0x3000;
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && words[8] == 0x45678000 + i * 0x10000ULL);
    }
    g_unmapResult = RoResult_InvalidAddress;
    g_unmapFailureBase = 0x45688000;
    const u32 unmaps_before_release = g_unmapCount;
    request(words, RoCmd_ReleaseNros, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_InvalidAddress && g_unmapCount == unmaps_before_release + 3);
    assert(sessions[0].nro[0].mapped == 0 && sessions[0].nro[1].mapped != 0 &&
           sessions[0].nro[2].mapped == 0);
    g_unmapResult = 0;
    request(words, RoCmd_ReleaseNros, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 1 && sessions[0].nro[1].mapped == 0);
    request(words, RoCmd_ReleaseNros, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 0 && g_unmapCount == unmaps_before_release + 4);

    // The number of NROs has no fixed limit: the records grow, each image
    // gets a record of its own, and a freed record is used again.
    constexpr u32 ManyNros = 300;
    for (u32 i = 0; i < ManyNros; i++) {
        request(words, RoCmd_LoadNro, 18, 1, 0);
        words[14] = 0x12345000;
        words[16] = 0x3000;
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && words[8] == 0x45678000 + i * 0x10000ULL);
    }
    assert(sessions[0].nro_capacity >= ManyNros);
    request(words, RoCmd_UnloadNro, 12, 1, 0);
    words[14] = 0x45678000 + 5 * 0x10000ULL;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].nro[5].mapped == 0);
    request(words, RoCmd_LoadNro, 18, 1, 0);
    words[14] = 0x12345000;
    words[16] = 0x3000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 0x45678000 + 5 * 0x10000ULL);
    request(words, RoCmd_ReleaseNros, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == ManyNros);

    // An unaligned range is rejected before any system call.
    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345800, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_jitMapCount == 0);

    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_jitMapCount == 1 && sessions[0].jit[0].size == 0x2000);

    request(words, RoCmd_MapJitAlias, 14, 1, 0);
    words[14] = 0x56789000;
    words[16] = 0x2000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == (u32)(u64)g_aliasMemory);
    assert(words[10] == 0 && words[11] == Perm_Rw && words[12] == 0);
    assert(g_aliasMapCount == 1 && sessions[0].jit[0].alias == g_aliasMemory);

    const u32 replacement = 0x52800560;
    memset(words, 0, sizeof(words));
    HipcRequest publish = hipcMakeRequestInline(words,
        .type = CmifCommandType_RequestWithContext,
        .num_send_buffers = 1,
        .num_data_words = 16,
        .send_pid = true);
    words[3] = 213;
    publish.send_buffers[0] = hipcMakeBuffer(&replacement, sizeof(replacement),
                                             HipcBufferMode_Normal);
    CmifInHeader* publish_header = (CmifInHeader*)cmifGetAlignedDataStart(publish.data_words, words);
    publish_header->magic = CMIF_IN_HEADER_MAGIC;
    publish_header->version = 1;
    publish_header->command_id = RoCmd_PublishJitAlias;
    u64* publish_args = (u64*)(publish_header + 1);
    publish_args[1] = 0x56789000;
    publish_args[2] = 0;
    publish_args[3] = sizeof(replacement);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && *(u32*)g_aliasMemory == replacement && g_aliasFlushCount == 1);

    KaihenJitRange ranges[2] = {{0, 4}, {8, 4}};
    u32 batch_bytes[2] = {0x52800540, 0xd65f03c0};
    memset(words, 0, sizeof(words));
    HipcRequest batch = hipcMakeRequestInline(words,
        .type = CmifCommandType_RequestWithContext,
        .num_send_buffers = 2,
        .num_data_words = 14,
        .send_pid = true);
    words[3] = 213;
    batch.send_buffers[0] = hipcMakeBuffer(ranges, sizeof(ranges), HipcBufferMode_Normal);
    batch.send_buffers[1] = hipcMakeBuffer(batch_bytes, sizeof(batch_bytes),
                                          HipcBufferMode_Normal);
    CmifInHeader* batch_header = (CmifInHeader*)cmifGetAlignedDataStart(batch.data_words, words);
    batch_header->magic = CMIF_IN_HEADER_MAGIC;
    batch_header->version = 1;
    batch_header->command_id = RoCmd_PublishJitRanges;
    u64* batch_args = (u64*)(batch_header + 1);
    batch_args[1] = 0x56789000;
    batch_args[2] = 2;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && *(u32*)g_aliasMemory == batch_bytes[0] &&
           *(u32*)(g_aliasMemory + 8) == batch_bytes[1] && g_aliasFlushCount == 3);

    ranges[1].offset = 0x3000;
    batch_bytes[0] = 0x11111111;
    memset(words, 0, sizeof(words));
    batch = hipcMakeRequestInline(words,
        .type = CmifCommandType_RequestWithContext,
        .num_send_buffers = 2,
        .num_data_words = 14,
        .send_pid = true);
    words[3] = 213;
    batch.send_buffers[0] = hipcMakeBuffer(ranges, sizeof(ranges), HipcBufferMode_Normal);
    batch.send_buffers[1] = hipcMakeBuffer(batch_bytes, sizeof(batch_bytes),
                                          HipcBufferMode_Normal);
    batch_header = (CmifInHeader*)cmifGetAlignedDataStart(batch.data_words, words);
    batch_header->magic = CMIF_IN_HEADER_MAGIC;
    batch_header->version = 1;
    batch_header->command_id = RoCmd_PublishJitRanges;
    batch_args = (u64*)(batch_header + 1);
    batch_args[1] = 0x56789000;
    batch_args[2] = 2;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && *(u32*)g_aliasMemory == 0x52800540 &&
           g_aliasFlushCount == 3);

    // Only a recorded mapping can be unmapped.
    jitRequest(words, RoCmd_UnmapJitCode, 0x56789000, 0x12345000, 0x1000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_BadRequest && g_jitUnmapCount == 0);

    jitRequest(words, RoCmd_UnmapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_jitUnmapCount == 1 && g_aliasUnmapCount == 1 &&
           sessions[0].jit[0].size == 0);

    // The loader releases what an NRO left mapped.
    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    jitRequest(words, RoCmd_MapJitCode, 0x5678b000, 0x12347000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_jitMapCount == 3);
    request(words, RoCmd_MapJitAlias, 14, 1, 0);
    words[14] = 0x56789000;
    words[16] = 0x2000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_aliasMapCount == 2);
    request(words, RoCmd_ReleaseJitCode, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 2 && g_jitUnmapCount == 3 &&
           g_aliasUnmapCount == 2);
    assert(sessions[0].jit[0].size == 0 && sessions[0].jit[1].size == 0);
    request(words, RoCmd_ReleaseJitCode, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 0 && g_jitUnmapCount == 3);

    // All 512 client JIT slots can be used, the next map fails without
    // touching the kernel, and ReleaseJitCode makes every slot reusable.
    const u32 maps_before_capacity_test = g_jitMapCount;
    for (u32 i = 0; i < RoMaxJit; i++) {
        const u64 destination = 0x56789000ULL + i * 0x2000ULL;
        jitRequest(words, RoCmd_MapJitCode, destination,
                   destination - 0x44444000ULL, 0x2000);
        roDispatch(sessions, 2, 0, words);
        assert(words[6] == 0 && sessions[0].jit[i].destination == destination);
    }
    assert(g_jitMapCount == maps_before_capacity_test + RoMaxJit);
    jitRequest(words, RoCmd_MapJitCode, 0x60000000, 0x1bbbc000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == RoResult_OutOfAddressSpace &&
           g_jitMapCount == maps_before_capacity_test + RoMaxJit);

    request(words, RoCmd_ReleaseJitCode, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == RoMaxJit);
    for (u32 i = 0; i < RoMaxJit; i++)
        assert(sessions[0].jit[i].size == 0);
    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].jit[0].size == 0x2000);
    request(words, RoCmd_ReleaseJitCode, 10, 1, 0);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 1);

    request(words, RoCmd_UnloadNrr, 12, 1, 0);
    words[14] = 0x22345000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].nrr_size[0] == 0);

    // Closing a client removes a retained RO alias before dropping its
    // process handle. Like stock RO, it leaves executable game code mapped.
    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    request(words, RoCmd_MapJitAlias, 14, 1, 0);
    words[14] = 0x56789000;
    words[16] = 0x2000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_aliasMapCount == 3);

    assert(R_SUCCEEDED(roSessionClose(&sessions[0])));
    assert(g_aliasUnmapCount == 3 &&
           g_jitUnmapCount == 3 + RoMaxJit + 1);
    assert(g_closeCount == 2 && g_closed[1] == 42);
    assert(sessions[0].process_handle == 0);
    request(words, RoCmd_ProvisionHenControl, 10, 3, 55);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && words[8] == 321 && g_controlHandle == 55);
    assert(g_closeCount == 2);
    request(words, RoCmd_Initialize, 10, 3, 42);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0);
    request(words, RoCmd_GetHomebrewSession, 10, 1, 0);
    Handle copied = roDispatch(sessions, 2, 0, words);
    assert(copied == 77 && words[2] == 2 && words[3] == 77);
    assert(g_closeCount == 2);
    svcCloseHandle(copied); // The server closes only its reply-side reference.
    assert(g_closeCount == 3 && g_closed[2] == 77);
    // The same borrowed ldr:ro session can be initialized again by an NRO.
    request(words, RoCmd_Initialize, 10, 3, 43);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].process_handle == 42);
    assert(g_closeCount == 4 && g_closed[3] == 43);

    // A view that cannot be unmapped does not keep the process alive: the
    // process handle is still closed, the context is cleared for the next
    // client, and the failure is counted.
    jitRequest(words, RoCmd_MapJitCode, 0x56789000, 0x12345000, 0x2000);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0);
    request(words, RoCmd_MapJitAlias, 14, 1, 0);
    words[14] = 0x56789000;
    words[16] = 0x2000;
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && g_aliasMapCount == 4);
    g_aliasUnmapResult = KERNELRESULT(InvalidState);
    assert(roGetDiagnostics().cleanup_failures == 0);
    assert(roSessionClose(&sessions[0]) == g_aliasUnmapResult);
    assert(g_closeCount == 5 && g_closed[4] == 42);
    assert(sessions[0].process_handle == 0 && sessions[0].process_id == 0);
    assert(sessions[0].jit[0].size == 0 && sessions[0].jit[0].alias == nullptr);
    const RoDiagnostics diagnostics = roGetDiagnostics();
    assert(diagnostics.cleanup_failures == 1 &&
           diagnostics.last_cleanup_result == g_aliasUnmapResult);

    // The cleared context serves the next client.
    request(words, RoCmd_Initialize, 10, 3, 42);
    roDispatch(sessions, 2, 0, words);
    assert(words[6] == 0 && sessions[0].process_handle == 42);
    // Cleanup walks every surviving guest-data piece, even after the process
    // has exited. A failed unmap is reported and the handle is still closed.
    RoSession cleanup = {};
    cleanup.process_id = 213;
    cleanup.process_handle = 42;
    cleanup.guest_data[0] = RoGuestDataMapping{0x10000000, 0x50000000, 0x1000, Perm_Rw};
    assert(roSessionClose(&cleanup) == 0 && cleanup.process_handle == 0 &&
           cleanup.guest_data[0].size == 0);
    cleanup.process_id = 213;
    cleanup.process_handle = 42;
    cleanup.guest_data[0] = RoGuestDataMapping{0x10000000, 0x50000000, 0x1000, Perm_Rw};
    cleanup.guest_data[1] = RoGuestDataMapping{0x10001000, 0x50001000, 0x1000, Perm_R};
    g_dataUnmapResult = RoResult_InvalidAddress;
    const u32 cleanup_failures_before = roGetDiagnostics().cleanup_failures;
    assert(roSessionClose(&cleanup) == RoResult_InvalidAddress &&
           cleanup.process_handle == 0 && cleanup.process_id == 0 &&
           cleanup.guest_data[0].size == 0 && cleanup.guest_data[1].size == 0);
    assert(roGetDiagnostics().cleanup_failures == cleanup_failures_before + 1 &&
           roGetDiagnostics().last_cleanup_result == RoResult_InvalidAddress);
    g_dataUnmapResult = 0;
    return 0;
}

static void jitRequest(u32* words, u32 command, u64 destination, u64 source, u64 size) {
    request(words, command, 16, 1, 0);
    words[14] = static_cast<u32>(destination);
    words[16] = static_cast<u32>(source);
    words[18] = static_cast<u32>(size);
}
