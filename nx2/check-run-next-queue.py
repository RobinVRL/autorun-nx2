"""Exercise production run-next queue functions with long, queued PE paths."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
if sys.platform == "win32":
    subprocess.run(["wsl.exe", "python3", "nx2/check-run-next-queue.py"], cwd=root, check=True)
    raise SystemExit(0)

source = (root / "upstream/horizon-wine/source/runtime.c").read_text()


def function(marker):
    start = source.index(marker)
    pos = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[pos] == "{") - (source[pos] == "}")
        pos += 1
    return source[start:pos]


functions = "\n\n".join(function(marker) for marker in (
    "static char *run_next_read(", "static int run_next_push(",
    "static int run_next_pop("))
test = r'''
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define RUN_NEXT "run-next.txt"
static void trim_line(char *s) { size_t n = strlen(s); while (n && (s[n-1] == '\r' || s[n-1] == '\n')) s[--n] = 0; }
''' + functions + r'''
int main(void) {
    char a[1002], b[1002], c[1002], out[1100], too_long[601];
    memset(a, 'a', 1000); a[1000] = 0;
    memset(b, 'b', 1000); b[1000] = 0;
    memset(c, 'c', 1000); c[1000] = 0;
    assert(run_next_push(a) && run_next_push(b) && run_next_push(c));
    assert(run_next_pop(out, sizeof(out)) && !strcmp(out, c));
    assert(run_next_pop(out, sizeof(out)) && !strcmp(out, b));
    assert(run_next_pop(out, sizeof(out)) && !strcmp(out, a));
    assert(access(RUN_NEXT, F_OK) != 0);
    memset(too_long, 'x', 600); too_long[600] = 0;
    assert(run_next_push(too_long));
    assert(!run_next_pop(out, 512));
    assert(access(RUN_NEXT, F_OK) == 0);
    assert(run_next_pop(out, sizeof(out)) && !strcmp(out, too_long));
    FILE *file = fopen(RUN_NEXT, "wb");
    assert(file);
    for (int i = 0; i < 65537; i++) assert(fputc('z', file) != EOF);
    assert(!fclose(file));
    assert(!run_next_push(a) && !run_next_pop(out, sizeof(out)));
    file = fopen(RUN_NEXT, "rb");
    assert(file);
    assert(!fseek(file, 0, SEEK_END) && ftell(file) == 65537);
    assert(!fclose(file));
    puts("RUN_NEXT_OK: complete queue, retained oversized target");
}
'''
with tempfile.TemporaryDirectory(prefix="nx2-run-next-") as tmp:
    path = Path(tmp)
    (path / "test.c").write_text(test)
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-fsanitize=address,undefined", str(path / "test.c"),
                    "-o", str(path / "test")], check=True)
    subprocess.run([str(path / "test")], cwd=path, check=True)
