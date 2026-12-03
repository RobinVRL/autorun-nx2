#!/usr/bin/env python3
"""Exercise the production startup watchdog with mocked thread services."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


root = Path(__file__).resolve().parents[1]
source = (root / "upstream/horizon-wine/source/runtime.c").read_text()
start = source.index("static Handle pe_handoff_thread;")
end = source.index("\n#endif", start)
production = source[start:end]
profile = (root / "upstream/horizon-wine/source/thread_profile.c").read_text()
start = profile.index("int wine_nx_thread_context_available( void )")
end = profile.index("\n}", start) + 2
availability = profile[start:end]
assert "if (!wine_nx_try_lock_thread_context()) break;" in profile.split(
    "void wine_nx_threads_report_stalled( void )", 1)[1].split("static void report_modules", 1)[0]
loader = (root / "upstream/dlls/ntdll/loader.c").read_text()
signal = (root / "upstream/dlls/ntdll/unix/signal_arm64.c").read_text()
wow64 = source.split("static NTSTATUS runtime_start_wow64(", 1)[1]
bootstrap = wow64.index("status = wine_nx_loader_prepare_wow64(")
assert "runtime_set_wow64_main_priority();" in wow64[:bootstrap], (
    "Switch 2 must let the watchdog and workers run before the first native PE call"
)
heap_call = loader.index("real_heap = (HANDLE)wine_nx_call_pe_bootstrap(")
heap_probe = loader.index("__atomic_store_n( &wine_nx_native_pe_heap_probe, 1,")
assert loader.index("wine_nx_watch_native_pe_handoff( 1 );", heap_probe) < heap_call
heap_return = loader.index("stage=heap-call-return", heap_call)
assert loader.index("wine_nx_watch_native_pe_handoff( 0 );", heap_call) < heap_return
arm64ec = signal.index('"[AMD64] continuing ARM64EC loader context"')
assert signal.index("wine_nx_watch_native_pe_handoff( 1 );", arm64ec) < signal.index(
    "horizon_enter_pe_loader( &initial );", arm64ec)

fixture = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef unsigned int Handle, Result;
typedef uint64_t u64;
typedef struct { u64 x; } CpuRegister;
typedef struct { CpuRegister pc, cpu_gprs[29]; u64 sp, lr; } ThreadContext;
enum { ThreadActivity_Paused, ThreadActivity_Runnable };
#define R_FAILED(rc) ((rc) != 0)
static int stall_watch_running = 1;
static Handle current = 7;
static u64 now = 1000;
static unsigned int pauses, reads, resumes, logs;
static unsigned int armed_logs;
static unsigned int reason_logs;
static Result pause_error, read_error;
static unsigned int pause_failures, read_failures, yields;
static Handle last_paused, last_sampled, last_resumed;
static int paused, resume_failures, can_pause = 1, can_read_context = 1;
static int context_busy;
static int wine_nx_try_lock_thread_context(void)
{
    if (context_busy) return 0;
    context_busy = 1;
    return 1;
}
static void wine_nx_unlock_thread_context(void)
{
    assert(context_busy && !paused);
    context_busy = 0;
}
static char line[256];
static void (*after_pause_hook)(void);

static int envIsSyscallHinted(unsigned int number)
{
    assert(number == 0x32 || number == 0x33);
    return number == 0x32 ? can_pause : can_read_context;
}

static Handle threadGetCurHandle(void) { return current; }
static u64 armGetSystemTick(void) { return now; }
static u64 armTicksToNs(u64 elapsed) { return elapsed * 1000000; }

static Result svcSetThreadActivity(Handle thread, int activity)
{
    assert((thread == 7 || thread == 8) && can_pause);
    if (activity == ThreadActivity_Paused)
    {
        ++pauses;
        if (pause_error) return pause_error;
        if (pause_failures) { --pause_failures; return 0x1234; }
        last_paused = thread;
        paused = 1;
        if (after_pause_hook) after_pause_hook();
    }
    else
    {
        assert(paused && thread == last_paused);
        ++resumes;
        if (resume_failures)
        {
            --resume_failures;
            return 0x6789;
        }
        paused = 0;
        last_resumed = thread;
    }
    return 0;
}

static Result svcGetThreadContext3(ThreadContext *context, Handle thread)
{
    assert(thread == last_paused && paused && can_read_context);
    ++reads;
    last_sampled = thread;
    if (read_error) return read_error;
    if (read_failures) { --read_failures; return 0x5678; }
    *context = (ThreadContext){.pc = {0xffe6a688}, .sp = 0x80140000, .lr = 0x817a368};
    return 0;
}

static void log_line(const char *format, ...)
{
    va_list args;
    assert(!paused);
    ++logs;
    va_start(args, format);
    vsnprintf(line, sizeof(line), format, args);
    if (strstr(line, "[PE WATCH] armed")) ++armed_logs;
    if (strstr(line, "[PE WATCH] thread mismatch") ||
        strstr(line, "[PE WATCH] watcher inactive")) ++reason_logs;
    va_end(args);
}
static void svcSleepThread(int64_t time) { assert(time == 0); ++yields; }
'''

test = r'''
static void replace_watch_during_pause(void)
{
    /* Simulate another native thread arming a newer handoff after the old
       target has been paused. The sampler must resume its LOCAL old handle. */
    __atomic_store_n(&pe_handoff_started, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&pe_handoff_thread, 8, __ATOMIC_RELEASE);
    __atomic_store_n(&pe_handoff_started, now + 1, __ATOMIC_RELEASE);
    after_pause_hook = NULL;
}

int main(void)
{
    assert(!pe_handoff_thread);
    sample_pe_handoff();
    assert(!pauses);
    wine_nx_watch_native_pe_handoff(1);
    assert(armed_logs == 1);
    now += 249;
    sample_pe_handoff();
    assert(!pauses);
    now++;
    sample_pe_handoff();
    assert(pauses == 1 && reads == 1 && resumes == 1 && logs == 2);
    assert(strstr(line, "pc=0xffe6a688"));
    sample_pe_handoff();
    assert(pauses == 1);

    current = 8;
    stall_watch_running = 0;
    wine_nx_watch_native_pe_handoff(1);
    assert(reason_logs == 1 && !pe_handoff_started);
    stall_watch_running = 1;
    now += 300;
    sample_pe_handoff();
    assert(pauses == 1);
    current = 7;
    wine_nx_watch_native_pe_handoff(1);
    wine_nx_watch_native_pe_handoff(0);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 1);

    pause_error = 0x1234;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 2 && reads == 1 && resumes == 1);
    assert(pe_handoff_started != 0 && pe_handoff_retry == 1);
    assert(strstr(line, "armed"));
    pause_error = 0;
    sample_pe_handoff();
    assert(pauses == 3 && reads == 2 && resumes == 2);
    assert(!pe_handoff_started && strstr(line, "pc=0xffe6a688"));

    read_error = 0x5678;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 4 && reads == 7 && resumes == 3 && yields == 4);
    assert(strstr(line, "context rc=0x00005678"));

    read_error = 0;
    resume_failures = 1;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 5 && reads == 8 && resumes == 5);
    assert(strstr(line, "pc=0xffe6a688"));

    pause_failures = 3;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    sample_pe_handoff();
    sample_pe_handoff();
    assert(pauses == 8 && reads == 8 && pe_handoff_retry == 3);
    assert(pe_handoff_started != 0);
    sample_pe_handoff();
    assert(pauses == 9 && reads == 9 && !pe_handoff_started);
    assert(strstr(line, "pc=0xffe6a688"));

    pause_error = 0x3456;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    for (int i = 0; i < 4; i++) sample_pe_handoff();
    assert(pauses == 13 && reads == 9 && !pe_handoff_started);
    assert(strstr(line, "pause rc=0x00003456 after retries"));
    pause_error = 0;

    read_failures = 2;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 14 && reads == 12 && resumes == 7 && yields == 6);
    assert(strstr(line, "pc=0xffe6a688"));

    can_pause = 0;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 14 && reads == 12);
    assert(strstr(line, "thread context unavailable"));

    can_pause = 1;
    can_read_context = 0;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 14 && reads == 12);
    assert(strstr(line, "thread context unavailable"));

    /* An ARM64EC guest starts on a Wine-created thread, not the launcher
       thread which started the stall watcher. Capture that actual thread. */
    can_read_context = 1;
    current = 8;
    wine_nx_watch_native_pe_handoff(1);
    assert(pe_handoff_thread == 8 && armed_logs >= 2 && pe_handoff_started);
    current = 7;
    wine_nx_watch_native_pe_handoff(0); /* another thread may not cancel it */
    assert(pe_handoff_started);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 15 && reads == 13 && resumes == 8);
    assert(last_paused == 8 && last_sampled == 8 && last_resumed == 8);
    assert(!pe_handoff_started && strstr(line, "pc=0xffe6a688"));

    current = 8;
    wine_nx_watch_native_pe_handoff(1);
    assert(pe_handoff_started);
    wine_nx_watch_native_pe_handoff(0);
    assert(!pe_handoff_started);
    now += 300;
    sample_pe_handoff();
    assert(pauses == 15);

    current = 7;
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    after_pause_hook = replace_watch_during_pause;
    sample_pe_handoff();
    assert(pauses == 16 && reads == 13 && resumes == 9);
    assert(last_paused == 7 && last_resumed == 7);
    assert(pe_handoff_started == now + 1 && pe_handoff_thread == 8);
    /* The replaced watch is still live, not cleared by the old sampler. */
    now += 300;
    sample_pe_handoff();
    assert(pauses == 17 && reads == 14 && resumes == 10);
    assert(last_sampled == 8 && last_resumed == 8 && !pe_handoff_started);
    wine_nx_watch_native_pe_handoff(1);
    now += 300;
    context_busy = 1;
    sample_pe_handoff();
    assert(pauses == 17 && pe_handoff_started && !pe_handoff_retry);
    context_busy = 0;
    sample_pe_handoff();
    assert(pauses == 18 && !pe_handoff_started && !context_busy);
    puts("PE handoff watchdog: timing, routing, cancellation, resume, retries, unavailable services and profiler contention passed");
}
'''

cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not cc:
    raise SystemExit("A host C compiler is required")
with tempfile.TemporaryDirectory(prefix="nx2-pe-handoff-watch-") as directory:
    c = Path(directory) / "test.c"
    executable = c.with_suffix(".exe" if os.name == "nt" else ".bin")
    c.write_text(fixture + availability + "\n" + production + test)
    subprocess.run([cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", str(c),
                    "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
