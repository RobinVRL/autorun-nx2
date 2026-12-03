/* SPDX-License-Identifier: MIT
 * Autorun NX2 platform bring-up. Real Horizon and kaiHEN calls only.
 *
 * This diagnostic target is not the Wine runtime and does not execute PE
 * programs. Keep its results distinct from tests of upstream Wine.
 */
#include <switch.h>
#include <kaihen.h>

#include <errno.h>
#include <inttypes.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static FILE *report_file;

static void report(const char *fmt, ...)
{
    va_list args;
    va_start(args, fmt);
    va_list copy;
    va_copy(copy, args);
    vprintf(fmt, args);
    putchar('\n');
    fflush(stdout);
    if (report_file)
    {
        vfprintf(report_file, fmt, copy);
        fputc('\n', report_file);
        fflush(report_file);
    }
    va_end(copy);
    va_end(args);
}

static void probe_info(const char *name, u32 key)
{
    u64 value = 0;
    Result rc = svcGetInfo(&value, key, CUR_PROCESS_HANDLE, 0);
    if (R_SUCCEEDED(rc)) report("[INFO] %s=0x%" PRIx64 " (%" PRIu64 ")", name, value, value);
    else report("[INFO] %s error=0x%08x", name, rc);
}

static volatile unsigned thread_result;

static void thread_entry(void *arg)
{
    (void)arg;
    __atomic_store_n(&thread_result, 42u, __ATOMIC_RELEASE);
}

static void probe_threads(void)
{
    Thread thread;
    Result rc = threadCreate(&thread, thread_entry, NULL, NULL, 0x4000, 0x2c, -2);
    if (R_FAILED(rc))
    {
        report("[THREAD] create error=0x%08x", rc);
        return;
    }

    Result start = threadStart(&thread);
    Result wait = R_SUCCEEDED(start) ? threadWaitForExit(&thread) : start;
    unsigned observed = __atomic_load_n(&thread_result, __ATOMIC_ACQUIRE);
    Result close = threadClose(&thread);
    report("[THREAD] start=0x%08x wait=0x%08x close=0x%08x value=%u pass=%u",
           start, wait, close, observed,
           R_SUCCEEDED(start) && R_SUCCEEDED(wait) && R_SUCCEEDED(close) && observed == 42u);
}

static void probe_reserved_address(void)
{
    void *address;
    VirtmemReservation *reservation = NULL;
    virtmemLock();
    address = virtmemFindAslr(0x1000, 0x1000);
    if (address) reservation = virtmemAddReservation(address, 0x1000);
    virtmemUnlock();

    report("[VM] aslr_candidate=%p reservation=%s", address,
           reservation ? "created" : "unavailable");
    if (reservation)
    {
        virtmemLock();
        virtmemRemoveReservation(reservation);
        virtmemUnlock();
    }
    /* Reservation is a libounce bookkeeping operation, not a fixed-address map. */
    report("[VM] fixed_mapping=NOT_TESTED exception_delivery=NOT_TESTED");
}

static void probe_fixed_low_physical(void)
{
    const uintptr_t target = 0x7ffe0000;
    const size_t size = 0x1000;
    MemoryInfo before, after;
    u32 page_info = 0;
    Result rc, query_rc, unmap_rc;

    if (!envIsSyscallHinted(0x2c) || !envIsSyscallHinted(0x2d))
    {
        report("[LOWMAP] physical map/unmap syscall not hinted; skipped");
        return;
    }
    rc = svcQueryMemory(&before, &page_info, target);
    if (R_FAILED(rc) || before.type != MemType_Unmapped)
    {
        report("[LOWMAP] destination query=0x%08x type=0x%x; skipped", rc,
               R_SUCCEEDED(rc) ? before.type : 0u);
        return;
    }
    rc = svcMapPhysicalMemory((void *)target, size);
    if (R_FAILED(rc))
    {
        report("[LOWMAP] svcMapPhysicalMemory(0x7ffe0000) failed rc=0x%08x", rc);
        return;
    }
    query_rc = svcQueryMemory(&after, &page_info, target);
    bool mapped_rw = R_SUCCEEDED(query_rc) && after.addr <= target &&
                     target - after.addr < after.size && (after.perm & Perm_Rw) == Perm_Rw;
    bool roundtrip = false;
    if (mapped_rw)
    {
        volatile u32 *word = (volatile u32 *)target;
        *word = 0x4e583250u;
        roundtrip = *word == 0x4e583250u;
        *word = 0;
    }
    unmap_rc = svcUnmapPhysicalMemory((void *)target, size);
    report("[LOWMAP] fixed 0x7ffe0000 map=0x%08x query=0x%08x type=0x%x perm=0x%x rw=%u roundtrip=%u unmap=0x%08x",
           rc, query_rc, R_SUCCEEDED(query_rc) ? after.type : 0u,
           R_SUCCEEDED(query_rc) ? after.perm : 0u, mapped_rw, roundtrip, unmap_rc);
}

static void probe_jit(void)
{
    Jit code = {0};
    Result rc = jitCreate(&code, 0x1000);
    if (R_FAILED(rc))
    {
        report("[JIT] create error=0x%08x", rc);
        return;
    }
    report("[JIT] created type=%u rw=%p rx=%p", (unsigned)code.type,
           jitGetRwAddr(&code), jitGetRxAddr(&code));

    rc = jitTransitionToWritable(&code);
    if (R_SUCCEEDED(rc) && jitGetRwAddr(&code))
    {
        /* AArch64: mov w0, #42 ; ret. Test instructions, not a fake result. */
        const uint32_t program[] = {0x52800540u, 0xd65f03c0u};
        memcpy(jitGetRwAddr(&code), program, sizeof(program));
        rc = jitTransitionToExecutable(&code);
        if (R_SUCCEEDED(rc) && jitGetRxAddr(&code))
        {
            MemoryInfo info;
            u32 pageinfo = 0;
            Result query = svcQueryMemory(&info, &pageinfo, (u64)jitGetRxAddr(&code));
            report("[JIT] rx_query=0x%08x perm=%u", query, R_SUCCEEDED(query) ? info.perm : 0u);
            if (R_SUCCEEDED(query) && (info.perm & Perm_X))
            {
                typedef int (*jit_func)(void);
                jit_func execute;
                void *rx = jitGetRxAddr(&code);
                __builtin___clear_cache((char *)rx, (char *)rx + sizeof(program));
                memcpy(&execute, &rx, sizeof(execute));
                int value = execute();
                report("[JIT] executed value=%d pass=%u", value, value == 42);
            }
            else report("[JIT] executable_permission=unverified; execution skipped");
        }
    }
    if (R_FAILED(rc)) report("[JIT] transition error=0x%08x", rc);
    report("[JIT] close=0x%08x", jitClose(&code));
}

static void probe_kaihen(void)
{
    Service ro, hen;
    Result rc = kaihenGetRoSession(&ro);
    if (R_FAILED(rc))
    {
        report("[HEN] ldr:ro unavailable error=0x%08x", rc);
        return;
    }
    rc = kaihenOpenHomebrewSession(&ro, &hen);
    if (R_FAILED(rc))
    {
        report("[HEN] session error=0x%08x", rc);
        return;
    }
    HenStatus status = {0};
    rc = henGetStatus(&hen, &status);
    if (R_SUCCEEDED(rc))
        report("[HEN] protocol=%u expected=%u", status.protocol_version, HEN_PROTOCOL_VERSION);
    else report("[HEN] status error=0x%08x", rc);
    serviceClose(&hen);
}

int main(void)
{
    consoleInit(NULL);
    report("Autorun NX2 platform probe: filesystem diagnostics");
    /* libounce/libnx's default __appInit mounts sdmc before main().
     * A second fsdevMountSdmc attempts to register an already-used name;
     * fsdevMountDevice rejects it, reporting a misleading OutOfMemory.
     * Only mount when no sdmc device exists. */
    bool existing_sdmc = fsdevGetDeviceFileSystem("sdmc") != NULL;
    report("[FS] startup sdmc mount=%s", existing_sdmc ? "present" : "absent");
    Result sd = 0;
    if (!existing_sdmc)
    {
        sd = fsdevMountSdmc();
        report("[FS] explicit mount result=0x%08x last_fs_result=0x%08x",
               sd, fsdevGetLastResult());
    }
    else report("[FS] reusing startup mount; duplicate mount skipped");
    if (fsdevGetDeviceFileSystem("sdmc"))
    {
        int parent_rc = mkdir("sdmc:/switch/autorun-nx2", 0777);
        int parent_errno = errno;
        int logs_rc = mkdir("sdmc:/switch/autorun-nx2/logs", 0777);
        int logs_errno = errno;
        report_file = fopen("sdmc:/switch/autorun-nx2/logs/platform-probe.log", "w");
        int file_errno = errno;
        report("[FS] mkdir_parent=%d errno=%d mkdir_logs=%d errno=%d fopen=%s errno=%d",
               parent_rc, parent_errno, logs_rc, logs_errno,
               report_file ? "ok" : "failed", file_errno);
        if (!report_file)
        {
            report_file = fopen("sdmc:/platform-probe.log", "w");
            report("[FS] fallback sdmc:/platform-probe.log=%s errno=%d",
                   report_file ? "ok" : "failed", errno);
        }
    }
    else report("[FS] sdmc could not be mounted; platform results will be on-screen only");

    report("Autorun NX2: native platform probe (Wine not initialized)");
    report("[FS] sdmc_mount=0x%08x log=%s", sd, report_file ? "open" : "unavailable");
    probe_kaihen();
    report("[VM] Wine legacy mapping prerequisites: set_perm_73=%u map_code_77=%u unmap_code_78=%u own_process_handle=%u",
           (unsigned)envIsSyscallHinted(0x73), (unsigned)envIsSyscallHinted(0x77),
           (unsigned)envIsSyscallHinted(0x78), (unsigned)(envGetOwnProcessHandle() != INVALID_HANDLE));
    report("[VM] NX2 mapping hints: set_perm_02=%u map_memory_04=%u unmap_memory_05=%u map_shared_13=%u map_physical_2c=%u create_shared_50=%u map_transfer_51=%u",
           (unsigned)envIsSyscallHinted(0x02), (unsigned)envIsSyscallHinted(0x04),
           (unsigned)envIsSyscallHinted(0x05), (unsigned)envIsSyscallHinted(0x13),
           (unsigned)envIsSyscallHinted(0x2c), (unsigned)envIsSyscallHinted(0x50),
           (unsigned)envIsSyscallHinted(0x51));
    report("[VM] syscall hints are loader metadata, not proof of successful kernel calls");
    probe_info("aslr_base", InfoType_AslrRegionAddress);
    probe_info("aslr_size", InfoType_AslrRegionSize);
    probe_info("alias_base", InfoType_AliasRegionAddress);
    probe_info("alias_size", InfoType_AliasRegionSize);
    probe_info("stack_base", InfoType_StackRegionAddress);
    probe_info("stack_size", InfoType_StackRegionSize);
    probe_info("address_space_size", InfoType_AddressSpaceSize);
    probe_info("total_memory", InfoType_TotalMemorySize);
    probe_info("used_memory", InfoType_UsedMemorySize);
    probe_reserved_address();
    probe_fixed_low_physical();
    probe_threads();
    probe_jit();
    report("[WINE] PE32=NOT_TESTED PE32+=NOT_TESTED graphics=NOT_TESTED");
    report("[END] Press PLUS to exit.");

    PadState pad;
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    padInitializeDefault(&pad);
    while (appletMainLoop())
    {
        padUpdate(&pad);
        consoleUpdate(NULL);
        if (padGetButtonsDown(&pad) & HidNpadButton_Plus) break;
    }
    if (report_file) fclose(report_file);
    /* The runtime's __appExit owns automatic FS cleanup. Do not unmount
     * a device on which it still expects to perform shutdown I/O. */
    consoleExit(NULL);
    return 0;
}
