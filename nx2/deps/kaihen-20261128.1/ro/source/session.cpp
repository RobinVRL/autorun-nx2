// SPDX-License-Identifier: GPL-2.0-only
// RO's ldr:ro client contexts: NRR records, NRO loading, the JIT commands
// and the homebrew session courier.
extern "C" {
#include <switch/kernel/svc.h>
#include <switch/kernel/virtmem.h>
#include <switch/arm/cache.h>
}
#include <cstdlib>
#include <cstring>
#include "switch/sf/hipc.h"
#include "switch/sf/cmif.h"
#include "control.h"
#include "session.h"

namespace {

constexpr u64 PageMask = 0xfff;

RoDiagnostics g_ro_diagnostics = {};
RoGuestVmDiagnostics g_guest_vm_diagnostics = {RoGuestVmDiagnosticsVersion, 7, RoMaxGuestData};

/// What a command returns besides its result. Each part is sent only when
/// the command succeeds.
struct CommandReply {
    u64 value = 0;
    bool has_value = false;
    Handle handle = INVALID_HANDLE; ///< Copied to the client; RO closes its own reference after sending.
    KaihenJitAliasInfo alias = {};
    bool has_alias = false;
};

void recordRequest(const RoSession* session, void* base) {
    const HipcParsedRequest request = hipcParseRequest(base);
    g_ro_diagnostics.ldr_requests++;
    g_ro_diagnostics.last_port = session->port_index;
    g_ro_diagnostics.last_type = request.meta.type;
    g_ro_diagnostics.last_data_words = request.meta.num_data_words;
    g_ro_diagnostics.last_copy_handles = request.meta.num_copy_handles;
    g_ro_diagnostics.last_move_handles = request.meta.num_move_handles;
    g_ro_diagnostics.last_command = UINT32_MAX;
    std::memcpy(g_ro_diagnostics.last_request, base, sizeof(g_ro_diagnostics.last_request));

    const u8* end = reinterpret_cast<const u8*>(request.data.data_words + request.meta.num_data_words);
    const auto* header = static_cast<const CmifInHeader*>(cmifGetAlignedDataStart(request.data.data_words, base));
    if (end <= static_cast<const u8*>(base) + 0x100 && reinterpret_cast<const u8*>(header + 1) <= end &&
        header->magic == CMIF_IN_HEADER_MAGIC)
        g_ro_diagnostics.last_command = header->command_id;
}

/// Closes the handles that a request carried. Ownership comes from the HIPC
/// header, even when the decoder rejects the command.
void closeRequestHandles(void* base) {
    const HipcParsedRequest request = hipcParseRequest(base);
    for (u32 i = 0; i < request.meta.num_copy_handles; i++) {
        if (request.data.copy_handles[i])
            svcCloseHandle(request.data.copy_handles[i]);
    }
    for (u32 i = 0; i < request.meta.num_move_handles; i++) {
        if (request.data.move_handles[i])
            svcCloseHandle(request.data.move_handles[i]);
    }
}

bool isPageRange(u64 address, u64 size) {
    return address && size && !((address | size) & PageMask) && size <= UINT64_MAX - address;
}

//-----------------------------------------------------------------------------
// Initialize and NRR/NRO
//-----------------------------------------------------------------------------

/// Binds the client context to the sender's process. The copied handle must
/// be the sender's, and no other context may hold that process.
Result initialize(RoSession* sessions, u32 num_sessions, u32 index, const RoRequest& request) {
    RoSession* s = &sessions[index];
    u64 pid = 0;
    Result rc = svcGetProcessId(&pid, request.process);
    if (R_SUCCEEDED(rc) && pid != request.pid)
        rc = RoResult_BadRequest;

    // A context initialized again keeps its handle; the new copy is closed.
    if (R_SUCCEEDED(rc) && s->process_handle) {
        svcCloseHandle(request.process);
        return s->process_id == pid ? 0 : RoResult_BadRequest;
    }
    for (u32 i = 0; R_SUCCEEDED(rc) && i < num_sessions; i++) {
        if (i != index && sessions[i].process_handle && sessions[i].process_id == pid)
            rc = RoResult_BadRequest;
    }
    if (R_FAILED(rc)) {
        svcCloseHandle(request.process);
        return rc;
    }

    s->process_id = pid;
    s->process_handle = request.process;
    return 0;
}

Result loadNrr(RoSession* s, u64 source, u64 size) {
    if (!source || !size || ((source | size) & PageMask) || source + size < source)
        return RoResult_BadRequest;

    u32 free_slot = RoMaxNrr;
    for (u32 i = 0; i < RoMaxNrr; i++) {
        if (s->nrr_size[i] && s->nrr_source[i] == source)
            return RoResult_BadRequest;
        if (!s->nrr_size[i] && free_slot == RoMaxNrr)
            free_slot = i;
    }
    if (free_slot == RoMaxNrr)
        return RoResult_TooManyNrr;

    s->nrr_source[free_slot] = source;
    s->nrr_size[free_slot] = size;
    return 0;
}

Result unloadNrr(RoSession* s, u64 source) {
    for (u32 i = 0; i < RoMaxNrr; i++) {
        if (s->nrr_size[i] && s->nrr_source[i] == source) {
            s->nrr_source[i] = 0;
            s->nrr_size[i] = 0;
            return 0;
        }
    }
    return RoResult_NotRegistered;
}

/// Finds a free NRO record of the context. When all are in use, the array
/// grows to twice its size. Returns nullptr when RO has no memory for that.
RoLoadedImage* acquireNroRecord(RoSession* s) {
    for (u32 i = 0; i < s->nro_capacity; i++) {
        if (!s->nro[i].mapped)
            return &s->nro[i];
    }

    constexpr u32 InitialCapacity = 8;
    const u32 capacity = s->nro_capacity ? s->nro_capacity * 2 : InitialCapacity;
    auto* grown = static_cast<RoLoadedImage*>(std::realloc(s->nro, capacity * sizeof(RoLoadedImage)));
    if (!grown)
        return nullptr;
    std::memset(grown + s->nro_capacity, 0, (capacity - s->nro_capacity) * sizeof(RoLoadedImage));

    RoLoadedImage* record = grown + s->nro_capacity;
    s->nro = grown;
    s->nro_capacity = capacity;
    return record;
}

Result loadNro(RoSession* s, const RoRequest& request, CommandReply* reply) {
    const RoImageRequest image = {request.args[0], request.args[1], request.args[2], request.args[3]};
    RoLoadedImage* record = acquireNroRecord(s);
    if (!record)
        return RoResult_TooManyNro;

    const Result rc = roMapImage(s->process_handle, image, record, s->nro, s->nro_capacity, &reply->value);
    reply->has_value = true;
    return rc;
}

Result unloadNro(RoSession* s, u64 base) {
    for (u32 i = 0; i < s->nro_capacity; i++) {
        if ((s->nro[i].mapped & RoImageState_Ready) && s->nro[i].base == base)
            return roUnmapImage(s->process_handle, &s->nro[i]);
    }
    return RoResult_NotLoaded;
}

/// Unloads all NROs of the context, and what a failed load left mapped. An
/// image that cannot be unmapped stays recorded; the reply value counts the
/// images removed, and the result is the last failure.
Result releaseNros(RoSession* s, CommandReply* reply) {
    Result last_failure = 0;
    u64 count = 0;
    for (u32 i = 0; i < s->nro_capacity; i++) {
        RoLoadedImage& image = s->nro[i];
        if (!image.mapped)
            continue;
        const Result rc = roUnmapImage(s->process_handle, &image);
        if (R_SUCCEEDED(rc))
            count++;
        else
            last_failure = rc;
    }
    reply->value = count;
    reply->has_value = true;
    return last_failure;
}

//-----------------------------------------------------------------------------
// JIT code
//-----------------------------------------------------------------------------

RoJitMapping* findJitMapping(RoSession* s, u64 destination, u64 size) {
    for (RoJitMapping& entry : s->jit) {
        if (entry.size && entry.destination == destination && entry.size == size)
            return &entry;
    }
    return nullptr;
}

RoJitMapping* findJitAlias(RoSession* s, u64 destination) {
    for (RoJitMapping& entry : s->jit) {
        if (entry.destination == destination && entry.alias)
            return &entry;
    }
    return nullptr;
}

/// Maps the process's own pages at @p source to @p destination as RX code.
/// The source pages stay inaccessible until the mapping is unmapped.
Result mapJitCode(RoSession* s, u64 destination, u64 source, u64 size) {
    if (!isPageRange(destination, size) || !isPageRange(source, size))
        return RoResult_BadRequest;

    RoJitMapping* entry = nullptr;
    for (RoJitMapping& candidate : s->jit) {
        if (!candidate.size) {
            entry = &candidate;
            break;
        }
    }
    if (!entry)
        return RoResult_OutOfAddressSpace;

    Result rc = svcMapProcessCodeMemory(s->process_handle, destination, source, size);
    if (R_FAILED(rc))
        return rc;
    rc = svcSetProcessMemoryPermission(s->process_handle, destination, size, Perm_Rx);
    if (R_FAILED(rc)) {
        svcUnmapProcessCodeMemory(s->process_handle, destination, source, size);
        return rc;
    }

    *entry = RoJitMapping{destination, source, size, nullptr};
    return 0;
}

/// Maps a writable view of a JIT mapping into RO and keeps it, so that the
/// client can publish code into it with PublishJitAlias and PublishJitRanges.
Result mapJitAlias(RoSession* s, u64 destination, u64 size, CommandReply* reply) {
    if (!isPageRange(destination, size))
        return RoResult_BadRequest;
    RoJitMapping* entry = findJitMapping(s, destination, size);
    if (!entry || entry->alias)
        return RoResult_BadRequest;

    virtmemLock();
    void* local = virtmemFindAslr(size, 0x1000);
    if (!local) {
        virtmemUnlock();
        return RoResult_OutOfAddressSpace;
    }
    Result rc = svcMapProcessMemory(local, s->process_handle, destination, size);
    virtmemUnlock();
    if (R_FAILED(rc))
        return rc;
    entry->alias = local;

    // The view must be writable; otherwise it is of no use and is removed.
    MemoryInfo info = {};
    u32 page = 0;
    rc = svcQueryMemory(&info, &page, reinterpret_cast<u64>(local));
    if (R_SUCCEEDED(rc) && !(info.perm & Perm_W))
        rc = RoResult_BadRequest;
    if (R_FAILED(rc)) {
        const Result unmap_rc = svcUnmapProcessMemory(local, s->process_handle, destination, size);
        if (R_FAILED(unmap_rc))
            return unmap_rc;
        entry->alias = nullptr;
        return rc;
    }

    reply->alias = KaihenJitAliasInfo{reinterpret_cast<u64>(local), info.type, info.perm, info.attr, 0};
    reply->has_alias = true;
    return 0;
}

void publish(void* target, const void* bytes, u64 size) {
    std::memcpy(target, bytes, size);
    armDCacheFlush(target, size);
}

Result publishJitAlias(RoSession* s, u64 destination, u64 offset, u64 size, const RoRequest& request) {
    if (!request.input || !size || size != request.input_size)
        return RoResult_BadRequest;
    RoJitMapping* entry = findJitAlias(s, destination);
    if (!entry || offset > entry->size || size > entry->size - offset)
        return RoResult_BadRequest;

    publish(static_cast<u8*>(entry->alias) + offset, request.input, size);
    return 0;
}

/// Copies several ranges into a JIT view. All ranges are checked before any
/// is written: each lies in the mapping, and together they use exactly the
/// payload.
Result publishJitRanges(RoSession* s, u64 destination, u64 count, const RoRequest& request) {
    if (!request.ranges || !request.input || !count ||
        count > request.ranges_size / sizeof(KaihenJitRange) ||
        request.ranges_size != count * sizeof(KaihenJitRange))
        return RoResult_BadRequest;
    RoJitMapping* entry = findJitAlias(s, destination);
    if (!entry)
        return RoResult_BadRequest;

    const auto* ranges = static_cast<const KaihenJitRange*>(request.ranges);
    u64 payload_size = 0;
    for (u64 i = 0; i < count; i++) {
        const KaihenJitRange range = ranges[i];
        if (!range.size || range.offset > entry->size || range.size > entry->size - range.offset ||
            range.size > request.input_size - payload_size)
            return RoResult_BadRequest;
        payload_size += range.size;
    }
    if (payload_size != request.input_size)
        return RoResult_BadRequest;

    const auto* payload = static_cast<const u8*>(request.input);
    for (u64 i = 0; i < count; i++) {
        const KaihenJitRange range = ranges[i];
        publish(static_cast<u8*>(entry->alias) + range.offset, payload, range.size);
        payload += range.size;
    }
    return 0;
}

/// Unmaps RO's view of a JIT mapping, if any, then the mapping.
Result unmapJitEntry(RoSession* s, RoJitMapping* entry) {
    if (entry->alias) {
        const Result rc = svcUnmapProcessMemory(entry->alias, s->process_handle, entry->destination, entry->size);
        if (R_FAILED(rc))
            return rc;
        entry->alias = nullptr;
    }
    const Result rc = svcUnmapProcessCodeMemory(s->process_handle, entry->destination, entry->source, entry->size);
    if (R_SUCCEEDED(rc))
        *entry = RoJitMapping{};
    return rc;
}

/// Unmaps a mapping that mapJitCode made, so the request cannot unmap an NRO.
Result unmapJitCode(RoSession* s, u64 destination, u64 source, u64 size) {
    RoJitMapping* entry = findJitMapping(s, destination, size);
    if (!entry || entry->source != source)
        return RoResult_BadRequest;
    return unmapJitEntry(s, entry);
}

/// Unmaps all JIT code of the context. An entry that fails stays recorded;
/// the reply value counts the mappings removed, and the result is the last
/// failure.
Result releaseJitCode(RoSession* s, CommandReply* reply) {
    Result last_failure = 0;
    u64 count = 0;
    for (RoJitMapping& entry : s->jit) {
        if (!entry.size)
            continue;
        const Result rc = unmapJitEntry(s, &entry);
        if (R_SUCCEEDED(rc))
            count++;
        else
            last_failure = rc;
    }
    reply->value = count;
    reply->has_value = true;
    return last_failure;
}

//-----------------------------------------------------------------------------
// Dispatch
//-----------------------------------------------------------------------------

// Fixed low guest data. RO already owns the client's process handle and the
// code-memory SVCs; the game-role NRO has neither. Keep these mappings separate
// from executable JIT records so one command cannot unmap the other kind.
// `svcUnmapProcessCodeMemory` accepts any subrange of a mapped code alias.
// Keep each subrange's original source offset and permissions in sync after
// the kernel splits it. All bookkeeping capacity is reserved before an SVC.
RoGuestDataMapping* freeGuestDataSlot(RoSession* s) {
    for (RoGuestDataMapping& entry : s->guest_data)
        if (!entry.size) return &entry;
    return nullptr;
}

RoGuestDataMapping* guestDataAt(RoSession* s, u64 destination) {
    for (RoGuestDataMapping& entry : s->guest_data)
        if (entry.size && destination >= entry.destination &&
            destination - entry.destination < entry.size) return &entry;
    return nullptr;
}

// Split a live alias without invoking the kernel. Only call after the SVC has
// succeeded (or to split permissions after it has succeeded).
void splitGuestDataMapping(RoGuestDataMapping& entry, u64 destination, u64 size,
                           RoGuestDataMapping* right) {
    const u64 offset = destination - entry.destination;
    const u64 right_size = entry.size - offset - size;
    if (right_size && right)
        *right = RoGuestDataMapping{destination + size, entry.source + offset + size,
                                    right_size, entry.permission};
    if (offset) entry.size = offset;
    else if (right_size) entry = RoGuestDataMapping{destination + size, entry.source + size,
                                                    right_size, entry.permission};
    else entry = RoGuestDataMapping{};
}

Result mapGuestData(RoSession* s, u64 destination, u64 source, u64 size) {
    if (!isPageRange(destination, size) || !isPageRange(source, size) ||
        destination < 0x200000 || destination >= 0x100000000ull ||
        size > 0x100000000ull - destination)
        return RoResult_BadRequest;

    RoGuestDataMapping* slot = nullptr;
    for (RoGuestDataMapping& entry : s->guest_data) {
        if (!entry.size && !slot) slot = &entry;
        if (entry.size) {
            if (destination < entry.destination + entry.size &&
                entry.destination < destination + size)
                return RoResult_AlreadyLoaded;
            // One borrowed heap range cannot be lent to two code views.
            if (source < entry.source + entry.size && entry.source < source + size)
                return RoResult_InvalidAddress;
        }
    }
    if (!slot) return RoResult_OutOfAddressSpace;

    // Only the caller's plain RW heap may be lent. Check every covering
    // memory region, not just the first page of a possibly large request.
    for (u64 cursor = source; cursor < source + size;) {
        MemoryInfo info = {};
        u32 page = 0;
        const Result rc = svcQueryProcessMemory(&info, &page, s->process_handle, cursor);
        if (R_FAILED(rc)) return rc;
        if (info.type != MemType_Heap || info.perm != Perm_Rw || info.attr ||
            info.ipc_refcount || info.device_refcount || !info.size ||
            info.addr > cursor || info.addr > UINT64_MAX - info.size ||
            info.addr + info.size <= cursor)
            return RoResult_InvalidAddress;
        cursor = info.addr + info.size < source + size ? info.addr + info.size : source + size;
    }
    MemoryInfo target = {};
    u32 page = 0;
    Result rc = svcQueryProcessMemory(&target, &page, s->process_handle, destination);
    if (R_FAILED(rc)) return rc;
    if (target.type != MemType_Unmapped || target.addr > destination ||
        !target.size || target.addr > UINT64_MAX - target.size ||
        size > target.addr + target.size - destination)
        return RoResult_InvalidAddress;

    rc = svcMapProcessCodeMemory(s->process_handle, destination, source, size);
    if (R_FAILED(rc)) return rc;
    *slot = RoGuestDataMapping{destination, source, size, Perm_None};
    rc = svcSetProcessMemoryPermission(s->process_handle, destination, size, Perm_Rw);
    if (R_FAILED(rc)) {
        // Preserve ownership if rollback fails: the source is still lent.
        const Result undo = svcUnmapProcessCodeMemory(s->process_handle, destination, source, size);
        if (R_SUCCEEDED(undo)) *slot = RoGuestDataMapping{};
        return R_FAILED(undo) ? undo : rc;
    }
    slot->permission = Perm_Rw;
    return 0;
}

Result unmapGuestData(RoSession* s, u64 destination, u64 source, u64 size) {
    if (!isPageRange(destination, size) || !isPageRange(source, size) ||
        destination < 0x200000 || destination >= 0x100000000ull ||
        size > 0x100000000ull - destination)
        return RoResult_BadRequest;
    const u64 end = destination + size;
    u64 cursor = destination;
    bool needs_slot = false;
    // The caller may remove one range spanning adjacent, independently
    // reprotected parts of an original mapping. Check the entire source alias
    // relation before asking the kernel to unmap any page.
    while (cursor < end) {
        RoGuestDataMapping* entry = guestDataAt(s, cursor);
        if (!entry || entry->source + cursor - entry->destination !=
                          source + cursor - destination) return RoResult_BadRequest;
        const u64 available = entry->size - (cursor - entry->destination);
        const u64 part_size = available < end - cursor ? available : end - cursor;
        if (cursor != entry->destination && part_size != available) needs_slot = true;
        cursor += part_size;
    }
    if (needs_slot && !freeGuestDataSlot(s)) return RoResult_OutOfAddressSpace;

    const Result rc = svcUnmapProcessCodeMemory(s->process_handle, destination, source, size);
    if (R_FAILED(rc)) return rc;
    for (RoGuestDataMapping& entry : s->guest_data) {
        if (!entry.size || entry.destination >= end ||
            entry.destination + entry.size <= destination) continue;
        const u64 begin = entry.destination > destination ? entry.destination : destination;
        const u64 finish = entry.destination + entry.size < end ?
                           entry.destination + entry.size : end;
        RoGuestDataMapping* right = begin != entry.destination &&
                                    finish != entry.destination + entry.size ?
                                    freeGuestDataSlot(s) : nullptr;
        splitGuestDataMapping(entry, begin, finish - begin, right);
    }
    return 0;
}

Result protectGuestData(RoSession* s, u64 destination, u64 size, u64 permission) {
    if (!isPageRange(destination, size) ||
        destination < 0x200000 || destination >= 0x100000000ull ||
        size > 0x100000000ull - destination ||
        (permission != Perm_None && permission != Perm_R && permission != Perm_Rw))
        return RoResult_BadRequest;
    const u64 end = destination + size;
    u64 cursor = destination;
    u32 needed_slots = 0;
    bool changed = false;
    while (cursor < end) {
        RoGuestDataMapping* entry = guestDataAt(s, cursor);
        if (!entry) return RoResult_BadRequest;
        const u64 offset = cursor - entry->destination;
        const u64 available = entry->size - offset;
        const u64 part_size = available < end - cursor ? available : end - cursor;
        if (entry->permission != permission) {
            changed = true;
            if (offset) needed_slots++;
            if (part_size < available) needed_slots++;
        }
        cursor += part_size;
    }
    if (!changed) return 0;
    u32 free_slots = 0;
    for (const RoGuestDataMapping& entry : s->guest_data)
        if (!entry.size) free_slots++;
    if (needed_slots > free_slots) return RoResult_OutOfAddressSpace;

    const Result rc = svcSetProcessMemoryPermission(s->process_handle, destination, size,
                                                     static_cast<u32>(permission));
    if (R_FAILED(rc)) return rc;
    for (RoGuestDataMapping& entry : s->guest_data) {
        if (!entry.size || entry.permission == permission || entry.destination >= end ||
            entry.destination + entry.size <= destination) continue;
        const RoGuestDataMapping original = entry;
        const u64 begin = original.destination > destination ? original.destination : destination;
        const u64 finish = original.destination + original.size < end ?
                           original.destination + original.size : end;
        const u64 offset = begin - original.destination;
        const u64 part_size = finish - begin;
        const u64 tail = original.size - offset - part_size;
        RoGuestDataMapping* middle = nullptr;
        RoGuestDataMapping* right = nullptr;
        for (RoGuestDataMapping& candidate : s->guest_data) {
            if (candidate.size) continue;
            if (offset && !middle) middle = &candidate;
            else if (tail && !right) right = &candidate;
            if ((!offset || middle) && (!tail || right)) break;
        }
        if (offset) {
            entry.size = offset;
            *middle = RoGuestDataMapping{begin, original.source + offset, part_size,
                                         static_cast<u32>(permission)};
        } else {
            entry.size = part_size;
            entry.permission = static_cast<u32>(permission);
        }
        if (tail)
            *right = RoGuestDataMapping{finish, original.source + offset + part_size,
                                        tail, original.permission};
    }
    return 0;
}

/// Runs a command of an initialized client context.
Result runClientCommand(RoSession* s, const RoRequest& request, CommandReply* reply) {
    const u64* args = request.args;
    switch (request.cmd_id) {
    case RoCmd_LoadNro:
        return loadNro(s, request, reply);
    case RoCmd_UnloadNro:
        return unloadNro(s, args[0]);
    case RoCmd_LoadNrr:
        return loadNrr(s, args[0], args[1]);
    case RoCmd_UnloadNrr:
        return unloadNrr(s, args[0]);
    case RoCmd_GetHomebrewSession:
        return roControlCreateHomebrewSession(s->process_handle, &reply->handle);
    case RoCmd_MapJitCode:
        return mapJitCode(s, args[0], args[1], args[2]);
    case RoCmd_UnmapJitCode:
        return unmapJitCode(s, args[0], args[1], args[2]);
    case RoCmd_ReleaseJitCode:
        return releaseJitCode(s, reply);
    case RoCmd_MapJitAlias:
        return mapJitAlias(s, args[0], args[1], reply);
    case RoCmd_PublishJitAlias:
        return publishJitAlias(s, args[0], args[1], args[2], request);
    case RoCmd_PublishJitRanges:
        return publishJitRanges(s, args[0], args[1], request);
    case RoCmd_ReleaseNros:
        return releaseNros(s, reply);
    case RoCmd_MapGuestData:
    case RoCmd_UnmapGuestData:
    case RoCmd_ProtectGuestData: {
        RoGuestVmDiagnostics& diagnostics = g_guest_vm_diagnostics;
        diagnostics.last_command = request.cmd_id;
        diagnostics.last_destination = args[0];
        diagnostics.last_source = request.cmd_id == RoCmd_ProtectGuestData ? 0 : args[1];
        diagnostics.last_size = request.cmd_id == RoCmd_ProtectGuestData ? args[1] : args[2];
        Result rc;
        if (request.cmd_id == RoCmd_MapGuestData) {
            diagnostics.attempts_map++;
            rc = mapGuestData(s, args[0], args[1], args[2]);
        } else if (request.cmd_id == RoCmd_UnmapGuestData) {
            diagnostics.attempts_unmap++;
            rc = unmapGuestData(s, args[0], args[1], args[2]);
        } else {
            diagnostics.attempts_protect++;
            rc = protectGuestData(s, args[0], args[1], args[2]);
        }
        diagnostics.last_result = rc;
        if (R_FAILED(rc)) diagnostics.failed_calls++;
        return rc;
    }
    default:
        return RoResult_BadRequest;
    }
}

Result runCommand(RoSession* sessions, u32 num_sessions, u32 index, const RoRequest& request,
                  CommandReply* reply) {
    RoSession* s = &sessions[index];
    if (request.cmd_id == RoCmd_ProvisionHenControl) {
        reply->has_value = true;
        return roControlAdopt(request.process, &reply->value);
    }
    if (request.cmd_id == RoCmd_Initialize)
        return initialize(sessions, num_sessions, index, request);
    if (!s->process_handle || s->process_id != request.pid)
        return RoResult_BadRequest;
    return runClientCommand(s, request, reply);
}

void writeCommandReply(void* base, Result rc, const CommandReply& reply) {
    if (reply.handle != INVALID_HANDLE)
        roWriteHandleReply(base, rc, reply.handle);
    else if (reply.has_alias)
        roWriteJitAliasReply(base, rc, &reply.alias);
    else
        roWriteReply(base, rc, reply.value, reply.has_value);
}

} // namespace

void roRecordAcceptedSession(u32 port_index) {
    if (port_index == 0)
        g_ro_diagnostics.accepted_ldr_set1++;
    else if (port_index == 1)
        g_ro_diagnostics.accepted_ldr_set2++;
    else if (port_index == 2)
        g_ro_diagnostics.accepted_dmnt++;
}

void roRecordImageRejection(const void* header, u64 image_size, u64 bss_size) {
    g_ro_diagnostics.image_rejections++;
    g_ro_diagnostics.last_image_size = image_size;
    g_ro_diagnostics.last_bss_size = bss_size;
    std::memcpy(g_ro_diagnostics.last_image_header, header, sizeof(g_ro_diagnostics.last_image_header));
}

RoDiagnostics roGetDiagnostics() {
    return g_ro_diagnostics;
}

RoGuestVmDiagnostics roGetGuestVmDiagnostics() {
    return g_guest_vm_diagnostics;
}

Result roSessionClose(RoSession* s) {
    // The process has usually exited. The kernel frees its memory only when
    // the last handle to it closes, so a failed unmap must not keep RO's
    // handle: it is closed below in every case. RO cannot remove a view that
    // failed without the handle; that view stays mapped in RO.
    Result last_failure = 0;
    for (RoGuestDataMapping& entry : s->guest_data) {
        if (!entry.size) continue;
        const Result rc = svcUnmapProcessCodeMemory(s->process_handle, entry.destination, entry.source, entry.size);
        if (R_FAILED(rc)) last_failure = rc;
        entry = RoGuestDataMapping{};
    }
    for (RoJitMapping& entry : s->jit) {
        if (!entry.alias)
            continue;
        const Result rc = svcUnmapProcessMemory(entry.alias, s->process_handle, entry.destination, entry.size);
        if (R_FAILED(rc))
            last_failure = rc;
        entry.alias = nullptr;
    }
    for (u32 i = 0; i < s->nro_capacity; i++) {
        RoLoadedImage& image = s->nro[i];
        if (image.mapped && !(image.mapped & RoImageState_Ready)) {
            const Result rc = roUnmapImage(s->process_handle, &image);
            if (R_FAILED(rc))
                last_failure = rc;
        }
    }
    if (R_FAILED(last_failure)) {
        g_ro_diagnostics.cleanup_failures++;
        g_ro_diagnostics.last_cleanup_result = last_failure;
    }

    if (s->process_handle)
        svcCloseHandle(s->process_handle);
    s->process_handle = 0;
    s->process_id = 0;

    // As in stock RO's teardown, loaded NROs stay mapped: the process may
    // still be running them.
    for (u32 i = 0; i < RoMaxNrr; i++) {
        s->nrr_source[i] = 0;
        s->nrr_size[i] = 0;
    }
    std::free(s->nro);
    s->nro = nullptr;
    s->nro_capacity = 0;
    for (RoJitMapping& entry : s->jit)
        entry = RoJitMapping{};
    for (RoGuestDataMapping& entry : s->guest_data)
        entry = RoGuestDataMapping{};
    return last_failure;
}

Handle roDispatch(RoSession* sessions, u32 num_sessions, u32 index, void* base) {
    recordRequest(&sessions[index], base);
    if (roReplyQueryPointerBufferSize(base))
        return INVALID_HANDLE;

    RoRequest request;
    if (!roParseRequest(base, &request)) {
        g_ro_diagnostics.rejected_requests++;
        g_ro_diagnostics.last_result = RoResult_BadRequest;
        closeRequestHandles(base);
        roWriteReply(base, RoResult_BadRequest, 0, false);
        return INVALID_HANDLE;
    }

    g_ro_diagnostics.parsed_requests++;
    CommandReply reply;
    const Result rc = runCommand(sessions, num_sessions, index, request, &reply);
    g_ro_diagnostics.last_result = rc;
    writeCommandReply(base, rc, reply);
    return reply.handle;
}
