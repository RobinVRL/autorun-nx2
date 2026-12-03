#!/usr/bin/env python3
"""Compile the production WinNX EGL surface owner selection and release logic."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "winnx_opengl.c").read_text()
start = source.index("    pthread_mutex_lock( &nx_screen_mutex );", source.index("static BOOL nx_surface_create("))
end = source.index("    if (!(window = wine_nx_gl_acquire_window()))", start)
select = source[start:end]
assert "nx_screen_hwnd == hwnd" in select
assert "nx_screen_refs++;" in select
destroy = source[source.index("    if (nx_screen_refs && !--nx_screen_refs)", source.index("static void nx_drawable_destroy(")):]
destroy = destroy[:destroy.index("    pthread_mutex_unlock( &nx_screen_mutex );")]
assert "nx_screen_hwnd = NULL;" in destroy
assert "p_eglDestroySurface" in destroy and "wine_nx_gl_release_window" in destroy

fixture = r"""
#include <assert.h>
#include <stdio.h>
#include <pthread.h>
#define TRUE 1
#define FALSE 0
typedef int BOOL;
typedef void *HWND;
typedef void *EGLSurface;
struct opengl_drawable { EGLSurface surface; };
struct nx_gl_drawable { struct opengl_drawable base; BOOL screen; };
static pthread_mutex_t nx_screen_mutex = PTHREAD_MUTEX_INITIALIZER;
static EGLSurface nx_screen_surface;
static unsigned nx_screen_refs;
static int nx_screen_format;
static HWND nx_screen_hwnd;
static struct nx_gl_drawable *gl;
static struct opengl_drawable **drawable;
static HWND hwnd;
static int format;
static int error_count;
static int destroyed, returned;
struct egl_platform { void *display; };
static struct egl_platform display;
static struct egl_platform *egl = &display;
struct opengl_funcs { int (*p_eglDestroySurface)(void *, EGLSurface); };
static int destroy_surface(void *display, EGLSurface surface)
{
    (void)display;
    assert(surface);
    destroyed++;
    return TRUE;
}
static struct opengl_funcs glfuncs = {destroy_surface};
static struct opengl_funcs *funcs = &glfuncs;
static void wine_nx_gl_release_window(void)
{
    assert(destroyed > returned);
    returned++;
}
#define TRACE(...) ((void)0)
#define ERR(...) (++error_count)
static const char *unused;
static BOOL select_surface(void)
{
"""
fixture += select
fixture += r"""
    return FALSE;
err:
    return FALSE;
}
static void release_one(void)
{
    EGLSurface surface = NULL;
    pthread_mutex_lock(&nx_screen_mutex);
"""
fixture += destroy
fixture += r"""
    pthread_mutex_unlock(&nx_screen_mutex);
}
int main(void)
{
    int window_a, window_b, native_surface;
    struct opengl_drawable *selected = NULL;
    struct nx_gl_drawable first = {0}, second = {0}, third = {0};
    unused = NULL;
    drawable = &selected;
    nx_screen_surface = &native_surface;
    nx_screen_format = 5;
    nx_screen_hwnd = &window_a;
    nx_screen_refs = 1;
    hwnd = &window_a;
    format = 5;
    gl = &first;
    assert(select_surface() == TRUE);
    assert(first.screen && first.base.surface == &native_surface && nx_screen_refs == 2);
    gl = &second;
    hwnd = &window_b;
    assert(select_surface() == FALSE);
    assert(!second.screen && nx_screen_refs == 2 && error_count == 1);
    hwnd = &window_a;
    format = 6;
    gl = &third;
    assert(select_surface() == FALSE && nx_screen_refs == 2 && error_count == 2);
    release_one();
    assert(nx_screen_hwnd == &window_a && nx_screen_refs == 1 && !destroyed);
    release_one();
    assert(!nx_screen_surface && !nx_screen_hwnd && nx_screen_refs == 0);
    assert(destroyed == 1 && returned == 1);
    puts("NX2 OpenGL window ownership PASS");
    return 0;
}
"""

cc = os.environ.get("CC") or shutil.which("gcc") or shutil.which("clang")
if not cc:
    raise RuntimeError("host compiler missing")
with tempfile.TemporaryDirectory(prefix="nx2-gl-owner-") as directory:
    path = Path(directory) / "owner.c"
    exe = Path(directory) / ("owner.exe" if os.name == "nt" else "owner")
    path.write_text(fixture)
    subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread", str(path), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
