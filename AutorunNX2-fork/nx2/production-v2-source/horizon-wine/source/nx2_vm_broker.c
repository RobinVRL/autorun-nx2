/* Experimental caller-bound RO VM transport. Kernel result codes propagate. */
#include <switch.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include "nx2_vm_broker.h"

static Service vm_ro;
static int vm_mode; /* 0 unknown, 1 direct, 2 broker, -1 unavailable */

int nx2_vm_available(void)
{
    if (vm_mode) return vm_mode > 0;
    if (envIsSyscallHinted(0x73) && envIsSyscallHinted(0x77) &&
        envIsSyscallHinted(0x78) && envGetOwnProcessHandle() != INVALID_HANDLE)
    {
        vm_mode = 1;
        return 1;
    }
    vm_mode = -1;
    return 0;
}

static Result request(u32 command, u64 a, u64 b, u64 c)
{
    const struct { u64 pid, a, b, c; } in = {0, a, b, c};
    return serviceDispatchIn(&vm_ro, command, in, .in_send_pid = true);
}
uint32_t nx2_vm_map(uint32_t process, uint64_t dst, uint64_t src, uint64_t size)
{
    if (!nx2_vm_available()) return MAKERESULT(Module_Libnx, LibnxError_NotFound);
    return vm_mode == 1 ? svcMapProcessCodeMemory(process, dst, src, size) : request(65101, dst, src, size);
}
uint32_t nx2_vm_unmap(uint32_t process, uint64_t dst, uint64_t src, uint64_t size)
{
    if (!nx2_vm_available()) return MAKERESULT(Module_Libnx, LibnxError_NotFound);
    return vm_mode == 1 ? svcUnmapProcessCodeMemory(process, dst, src, size) : request(65102, dst, src, size);
}
uint32_t nx2_vm_protect(uint32_t process, uint64_t dst, uint64_t size, uint32_t permission)
{
    if (!nx2_vm_available()) return MAKERESULT(Module_Libnx, LibnxError_NotFound);
    return vm_mode == 1 ? svcSetProcessMemoryPermission(process, dst, size, permission) : request(65103, dst, size, permission);
}

/* Run through the same transport Wine will use, before guest threads exist.
 * This tests actual mappings rather than interpreting permission hints. */
static Result check_permission(u64 address, size_t size, u32 permission)
{
    u64 end = address + size;
    while (address < end)
    {
        MemoryInfo info;
        u32 page;
        Result rc = svcQueryMemory(&info, &page, address);
        if (R_FAILED(rc)) return rc;
        if (info.perm != permission || !info.size || info.addr > address ||
            info.addr + info.size <= address)
            return MAKERESULT(Module_Libnx, LibnxError_BadInput);
        address = info.addr + info.size;
    }
    return 0;
}

int nx2_vm_selftest(void (*report)(const char*))
{
    const size_t size = 0x3000;
    Handle process = envGetOwnProcessHandle();
    unsigned char* source = aligned_alloc(0x1000, size);
    void* address = NULL;
    VirtmemReservation* reservation = NULL;
    unsigned mapped = 0;
    Result rc = 0;
    char line[192];
    if (!source) { report("[VM TEST] backing allocation failed"); return -1; }
    memset(source, 0, size);
    virtmemLock();
    address = virtmemFindCodeMemory(size, 0x1000);
    if (address) reservation = virtmemAddReservation(address, size);
    virtmemUnlock();
    if (!reservation) { free(source); report("[VM TEST] address reservation failed"); return -1; }
    const u64 dst = (u64)address, src = (u64)source;
#define VM_STEP(name, expression) do { \
        report("[VM TEST] " name " begin"); \
        rc = (expression); \
        snprintf(line, sizeof(line), "[VM TEST] %s result=0x%x", name, rc); \
        report(line); \
        if (R_FAILED(rc)) goto cleanup; \
    } while (0)
    VM_STEP("map writable backing", nx2_vm_map(process, dst, src, size));
    mapped = 7;
    VM_STEP("set RW", nx2_vm_protect(process, dst, size, Perm_Rw));
    VM_STEP("verify RW permissions", check_permission(dst, size, Perm_Rw));
    report("[VM TEST] writing three mapped pages");
    for (unsigned i = 0; i < 3; i++) ((volatile unsigned char*)address)[i * 0x1000] = (unsigned char)(0x11 * (i + 1));
    VM_STEP("unmap middle page", nx2_vm_unmap(process, dst + 0x1000, src + 0x1000, 0x1000));
    mapped = 5;
    if (source[0x1000] != 0x22) { rc = 0x10003; report("[VM TEST] source coherence failed"); goto cleanup; }
    VM_STEP("unmap first page", nx2_vm_unmap(process, dst, src, 0x1000));
    mapped = 4;
    VM_STEP("unmap last page", nx2_vm_unmap(process, dst + 0x2000, src + 0x2000, 0x1000));
    mapped = 0;
    VM_STEP("remap read-only backing", nx2_vm_map(process, dst, src, size));
    mapped = 7;
    VM_STEP("set R", nx2_vm_protect(process, dst, size, Perm_R));
    VM_STEP("verify R permissions", check_permission(dst, size, Perm_R));
    report("[VM TEST] reading protected data");
    if (((volatile unsigned char*)address)[0] != 0x11 || ((volatile unsigned char*)address)[0x2000] != 0x33)
    { rc = 0x10003; report("[VM TEST] mapped data mismatch"); goto cleanup; }
    VM_STEP("unmap read-only backing", nx2_vm_unmap(process, dst, src, size));
    mapped = 0;
    for (unsigned pass = 0; pass < 2; pass++)
    {
        /* mov w0, #(0x5a + pass); ret */
        uint32_t code[] = {0x52800000u | ((0x5au + pass) << 5), 0xd65f03c0u};
        memcpy(source, code, sizeof(code));
        armDCacheFlush(source, 0x1000);
        VM_STEP("map executable backing", nx2_vm_map(process, dst, src, 0x1000));
        mapped = 1;
        VM_STEP("set RX", nx2_vm_protect(process, dst, 0x1000, Perm_Rx));
        VM_STEP("verify RX permissions", check_permission(dst, 0x1000, Perm_Rx));
        armICacheInvalidate(address, 0x1000);
        report("[VM TEST] invoking native code");
        unsigned value = ((unsigned (*)(void))address)();
        if (value != 0x5a + pass) { rc = 0x10003; report("[VM TEST] executable result mismatch"); goto cleanup; }
        VM_STEP("unmap executable backing", nx2_vm_unmap(process, dst, src, 0x1000));
        mapped = 0;
    }
    report("[VM TEST] PASS: RW, partial unmap, coherence, R, RX, execution and republication");
cleanup:
    if (mapped == 7)
    {
        Result cleanup_rc = nx2_vm_unmap(process, dst, src, size);
        if (R_SUCCEEDED(cleanup_rc)) mapped = 0;
    }
    else for (unsigned i = 0; i < 3; i++) if (mapped & (1u << i))
    {
        Result cleanup_rc = nx2_vm_unmap(process, dst + i * 0x1000, src + i * 0x1000, 0x1000);
        if (R_SUCCEEDED(cleanup_rc)) mapped &= ~(1u << i);
    }
    if (mapped) { report("[VM TEST] cleanup incomplete; retaining backing and reservation"); return -1; }
    virtmemLock();
    virtmemRemoveReservation(reservation);
    virtmemUnlock();
    free(source);
    return R_SUCCEEDED(rc) ? 0 : -1;
#undef VM_STEP
}
