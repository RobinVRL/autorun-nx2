"""Exercise the production stall-watcher startup with mocked libnx results."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
if sys.platform == "win32":
    subprocess.run(["wsl.exe", "python3", "nx2/check-stall-watch-lifecycle.py"],
                   cwd=root, check=True)
    raise SystemExit(0)

source = (root / "upstream/horizon-wine/source/runtime.c").read_text()
start = source.index("static void start_stall_watch(")
pos = source.index("{", start) + 1
depth = 1
while depth:
    depth += (source[pos] == "{") - (source[pos] == "}")
    pos += 1
function = source[start:pos]

test = r'''
#include <assert.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdio.h>
typedef unsigned int Result;
typedef struct { int dummy; } Thread;
#define R_FAILED(rc) ((rc) != 0)
static Thread stall_watch_thread;
static int stall_watch_running, create_calls, start_calls, close_calls, logs;
static Result create_rc, start_rc;
static void stall_watch(void *arg) { (void)arg; }
static Result threadCreate(Thread *thread, void (*entry)(void *), void *arg,
                           void *stack, size_t stack_size, int priority, int core) {
    (void)thread; (void)entry; (void)arg; (void)stack;
    assert(stack_size == 0x8000 && priority == 0x38 && core == -2);
    create_calls++;
    return create_rc;
}
static Result threadStart(Thread *thread) { (void)thread; start_calls++; return start_rc; }
static void threadClose(Thread *thread) { (void)thread; close_calls++; }
static void log_line(const char *format, ...) { (void)format; logs++; }
''' + function + r'''
int main(void) {
    create_rc = 7;
    start_stall_watch();
    assert(!stall_watch_running && create_calls == 1 && !start_calls && !close_calls && logs == 1);
    create_rc = 0; start_rc = 8;
    start_stall_watch();
    assert(!stall_watch_running && create_calls == 2 && start_calls == 1 && close_calls == 1 && logs == 2);
    start_rc = 0;
    start_stall_watch();
    assert(stall_watch_running && create_calls == 3 && start_calls == 2 && close_calls == 1 && logs == 3);
    puts("STALL_WATCH_OK: create failure, start failure, success");
}
'''
with tempfile.TemporaryDirectory(prefix="nx2-stall-watch-") as tmp:
    path = Path(tmp)
    (path / "test.c").write_text(test)
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", str(path / "test.c"),
                    "-o", str(path / "test")], check=True)
    subprocess.run([str(path / "test")], cwd=path, check=True)
