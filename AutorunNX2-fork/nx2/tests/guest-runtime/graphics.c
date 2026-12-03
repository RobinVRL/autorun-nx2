/* Independent AMD64 graphics/presentation probe. No Unity dependencies. */
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <GL/gl.h>
#include <d3d11.h>
#include <dxgi.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

static HANDLE log_file = INVALID_HANDLE_VALUE;
static unsigned failures;
static void log_msg(const char *fmt, ...)
{
    char b[512]; DWORD n; va_list args;
    va_start(args,fmt); vsnprintf(b,sizeof(b)-3,fmt,args); va_end(args);
    strcat(b,"\r\n");
    HANDLE out=GetStdHandle(STD_OUTPUT_HANDLE);
    if(out && out!=INVALID_HANDLE_VALUE) WriteFile(out,b,(DWORD)strlen(b),&n,NULL);
    if(log_file!=INVALID_HANDLE_VALUE) {
        WriteFile(log_file,b,(DWORD)strlen(b),&n,NULL);
        FlushFileBuffers(log_file);
    }
}
static void check(const char *name, BOOL ok)
{
    log_msg("[%s] %s",ok?"PASS":"FAIL",name);
    if(!ok) ++failures;
}
static LRESULT CALLBACK window_proc(HWND w,UINT m,WPARAM a,LPARAM b)
{
    if(m==WM_ERASEBKGND) return 1;
    if(m==WM_CLOSE) { PostQuitMessage(0); return 0; }
    return DefWindowProcA(w,m,a,b);
}
static BOOL pump(void)
{
    MSG m;
    while(PeekMessageA(&m,NULL,0,0,PM_REMOVE)) {
        if(m.message==WM_QUIT) return FALSE;
        TranslateMessage(&m); DispatchMessageA(&m);
    }
    return TRUE;
}
static HWND make_window(const char *title)
{
    HWND w=CreateWindowExA(0,"NX2GraphicsProbe",title,WS_OVERLAPPEDWINDOW|WS_VISIBLE,
        30,30,800,480,NULL,NULL,GetModuleHandleA(NULL),NULL);
    if(w) { ShowWindow(w,SW_SHOW); UpdateWindow(w); }
    return w;
}
static BOOL gdi_test(HWND w)
{
    HDC dc=GetDC(w); RECT r; BOOL ok=TRUE;
    HBRUSH brush=CreateSolidBrush(RGB(230,30,30));
    if(!dc || !brush) ok=FALSE;
    log_msg("[BEGIN] GDI RED screen (8 seconds)");
    for(unsigned i=0;ok && i<80 && pump();i++) {
        GetClientRect(w,&r);
        if(!FillRect(dc,&r,brush)) { ok=FALSE; break; }
        GdiFlush(); Sleep(100);
    }
    if(brush) DeleteObject(brush);
    if(dc) ReleaseDC(w,dc);
    check("GDI FillRect",ok);
    return ok;
}
static void gl_test(HWND w)
{
    HDC dc=GetDC(w); HGLRC ctx=NULL;
    PIXELFORMATDESCRIPTOR p={0};
    p.nSize=sizeof(p); p.nVersion=1;
    p.dwFlags=PFD_DRAW_TO_WINDOW|PFD_SUPPORT_OPENGL|PFD_DOUBLEBUFFER;
    p.iPixelType=PFD_TYPE_RGBA; p.cColorBits=32; p.cDepthBits=24;
    log_msg("[BEGIN] OpenGL pixel format");
    int pf=dc?ChoosePixelFormat(dc,&p):0;
    if(!pf || !SetPixelFormat(dc,pf,&p)) { check("OpenGL pixel format",FALSE); goto done; }
    check("OpenGL pixel format",TRUE);
    log_msg("[BEGIN] wglCreateContext");
    ctx=wglCreateContext(dc);
    if(!ctx || !wglMakeCurrent(dc,ctx)) { check("OpenGL context",FALSE); goto done; }
    check("OpenGL context",TRUE);
    log_msg("[GL] vendor=%s renderer=%s version=%s",glGetString(GL_VENDOR),glGetString(GL_RENDERER),glGetString(GL_VERSION));
    log_msg("[BEGIN] OpenGL GREEN screen (8 seconds)");
    unsigned frames=0;
    for(unsigned i=0;i<80 && pump();i++) {
        RECT r; GetClientRect(w,&r); glViewport(0,0,r.right,r.bottom);
        glClearColor(0.05f,0.85f,0.1f,1); glClear(GL_COLOR_BUFFER_BIT);
        if(!i) log_msg("[BEGIN] first SwapBuffers");
        if(!SwapBuffers(dc)) { log_msg("[FAIL] SwapBuffers error=%lu",(unsigned long)GetLastError()); break; }
        if(!i) log_msg("[RETURN] first SwapBuffers");
        ++frames; Sleep(100);
    }
    log_msg("[GL] successful swaps=%u error=0x%x",frames,glGetError());
    check("OpenGL SwapBuffers",frames==80);
done:
    if(ctx) { wglMakeCurrent(NULL,NULL); wglDeleteContext(ctx); }
    if(dc) ReleaseDC(w,dc);
}
typedef HRESULT (WINAPI *create_fn)(IDXGIAdapter*,D3D_DRIVER_TYPE,HMODULE,UINT,
    const D3D_FEATURE_LEVEL*,UINT,UINT,const DXGI_SWAP_CHAIN_DESC*,IDXGISwapChain**,
    ID3D11Device**,D3D_FEATURE_LEVEL*,ID3D11DeviceContext**);
/* Read the actual D3D11 resource, independently of Wine's swapchain scaler.
 * Use a matching staging texture and a blocking Map after CopyResource.
 * The clear is issued through the real D3D11 API, not a host override. */
static BOOL read_texture(ID3D11Device *dev, ID3D11DeviceContext *ctx,
                         ID3D11Texture2D *tex, const char *label, const float *expected)
{
    D3D11_TEXTURE2D_DESC d;
    ID3D11Texture2D *staging=NULL;
    D3D11_MAPPED_SUBRESOURCE m={0};
    HRESULT hr;
    BOOL ok=FALSE;
    ID3D11Texture2D_GetDesc(tex,&d);
    log_msg("[D3D READ] %s size=%ux%u format=%u samples=%u bind=%#x usage=%u",label,d.Width,d.Height,d.Format,d.SampleDesc.Count,d.BindFlags,d.Usage);
    if(d.Format!=DXGI_FORMAT_R8G8B8A8_UNORM || d.SampleDesc.Count!=1 || !d.Width || !d.Height) {
        log_msg("[D3D READ] unsupported texture format/layout");
        return FALSE;
    }
    d.Usage=D3D11_USAGE_STAGING;
    d.BindFlags=0;
    d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    d.MiscFlags=0;
    hr=ID3D11Device_CreateTexture2D(dev,&d,NULL,&staging);
    log_msg("[D3D READ] %s staging hr=%08lx",label,(unsigned long)hr);
    if(FAILED(hr) || !staging) return FALSE;
    ID3D11DeviceContext_CopyResource(ctx,(ID3D11Resource*)staging,(ID3D11Resource*)tex);
    ID3D11DeviceContext_Flush(ctx);
    log_msg("[D3D READ] %s Map begin",label);
    hr=ID3D11DeviceContext_Map(ctx,(ID3D11Resource*)staging,0,D3D11_MAP_READ,0,&m);
    log_msg("[D3D READ] %s Map hr=%08lx",label,(unsigned long)hr);
    if(SUCCEEDED(hr)) {
        if(m.pData && m.RowPitch>=d.Width*4) {
            const unsigned char *p=(const unsigned char*)m.pData+(d.Height/2)*m.RowPitch+(d.Width/2)*4;
            ok=TRUE;
            for(unsigned k=0;k<4;k++) {
                int delta=(int)p[k]-(int)(expected[k]*255.0f+0.5f);
                if(delta < -2 || delta > 2) ok=FALSE;
            }
            log_msg("[D3D READ] %s RGBA=%02x %02x %02x %02x expected=%02x %02x %02x %02x rowpitch=%u match=%u",label,p[0],p[1],p[2],p[3],
                (unsigned)(expected[0]*255.0f+0.5f),(unsigned)(expected[1]*255.0f+0.5f),(unsigned)(expected[2]*255.0f+0.5f),(unsigned)(expected[3]*255.0f+0.5f),m.RowPitch,ok);
        }
        ID3D11DeviceContext_Unmap(ctx,(ID3D11Resource*)staging,0);
    }
    ID3D11Texture2D_Release(staging);
    return ok;
}
static void offscreen_d3d(ID3D11Device *dev, ID3D11DeviceContext *ctx)
{
    D3D11_TEXTURE2D_DESC d={0};
    ID3D11Texture2D *tex=NULL;
    ID3D11RenderTargetView *rt=NULL;
    const float red[]={0.85f,0.1f,0.05f,1};
    HRESULT hr;
    d.Width=64; d.Height=64; d.MipLevels=1; d.ArraySize=1;
    d.Format=DXGI_FORMAT_R8G8B8A8_UNORM; d.SampleDesc.Count=1;
    d.Usage=D3D11_USAGE_DEFAULT; d.BindFlags=D3D11_BIND_RENDER_TARGET;
    hr=ID3D11Device_CreateTexture2D(dev,&d,NULL,&tex);
    log_msg("[D3D READ] offscreen texture hr=%08lx",(unsigned long)hr);
    if(SUCCEEDED(hr) && tex) {
        hr=ID3D11Device_CreateRenderTargetView(dev,(ID3D11Resource*)tex,NULL,&rt);
        if(SUCCEEDED(hr) && rt) {
            ID3D11DeviceContext_ClearRenderTargetView(ctx,rt,red);
            check("D3D11 offscreen clear readback",read_texture(dev,ctx,tex,"offscreen RED",red));
        } else check("D3D11 offscreen RTV",FALSE);
    } else check("D3D11 offscreen texture",FALSE);
    if(rt) ID3D11RenderTargetView_Release(rt);
    if(tex) ID3D11Texture2D_Release(tex);
}
static void d3d_test(HWND w)
{
    IDXGISwapChain *swap=NULL; ID3D11Device *dev=NULL;
    ID3D11DeviceContext *ctx=NULL; ID3D11Texture2D *tex=NULL;
    ID3D11RenderTargetView *rt=NULL;
    DXGI_SWAP_CHAIN_DESC desc={0}; D3D_FEATURE_LEVEL actual=0;
    D3D_FEATURE_LEVEL requested[]={D3D_FEATURE_LEVEL_11_0,D3D_FEATURE_LEVEL_10_1,D3D_FEATURE_LEVEL_10_0};
    const float blue[]={0.05f,0.15f,0.95f,1};
    HMODULE dll; create_fn create; HRESULT hr;
    log_msg("[BEGIN] LoadLibrary d3d11.dll");
    dll=LoadLibraryA("d3d11.dll");
    if(!dll) { check("LoadLibrary d3d11.dll",FALSE); return; }
    create=(create_fn)(void*)GetProcAddress(dll,"D3D11CreateDeviceAndSwapChain");
    if(!create) { check("D3D11CreateDeviceAndSwapChain export",FALSE); goto done; }
    desc.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BufferDesc.Width=640; desc.BufferDesc.Height=360;
    desc.SampleDesc.Count=1; desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount=1; desc.OutputWindow=w; desc.Windowed=TRUE;
    desc.SwapEffect=DXGI_SWAP_EFFECT_DISCARD;
    log_msg("[BEGIN] D3D11CreateDeviceAndSwapChain");
    hr=create(NULL,D3D_DRIVER_TYPE_HARDWARE,NULL,0,requested,3,D3D11_SDK_VERSION,&desc,&swap,&dev,&actual,&ctx);
    log_msg("[RETURN] D3D11CreateDeviceAndSwapChain hr=0x%08lx feature=0x%x",(unsigned long)hr,actual);
    if(FAILED(hr) || !swap || !dev || !ctx) { check("D3D11 device and swap chain",FALSE); goto done; }
    check("D3D11 device and swap chain",TRUE);
    log_msg("[BEGIN] GetBuffer");
    hr=IDXGISwapChain_GetBuffer(swap,0,&IID_ID3D11Texture2D,(void**)&tex);
    log_msg("[RETURN] GetBuffer hr=0x%08lx",(unsigned long)hr);
    if(FAILED(hr) || !tex) { check("D3D11 GetBuffer",FALSE); goto done; }
    log_msg("[BEGIN] CreateRenderTargetView");
    hr=ID3D11Device_CreateRenderTargetView(dev,(ID3D11Resource*)tex,NULL,&rt);
    log_msg("[RETURN] CreateRenderTargetView hr=0x%08lx",(unsigned long)hr);
    if(FAILED(hr) || !rt) { check("D3D11 render target",FALSE); goto done; }
    offscreen_d3d(dev,ctx);
    log_msg("[BEGIN] D3D11 BLUE screen (8 seconds)");
    unsigned frames=0;
    for(unsigned i=0;i<80 && pump();i++) {
        if(!i) log_msg("[BEGIN] first ClearRenderTargetView");
        ID3D11DeviceContext_ClearRenderTargetView(ctx,rt,blue);
        if(i==0 || i==30) check("D3D11 backbuffer clear readback",read_texture(dev,ctx,tex,"backbuffer BLUE",blue));
        if(!i) log_msg("[BEGIN] first Present");
        hr=IDXGISwapChain_Present(swap,0,0);
        if(!i || FAILED(hr)) log_msg("[RETURN] Present hr=0x%08lx",(unsigned long)hr);
        if(hr!=S_OK) break;
        ++frames; Sleep(100);
    }
    log_msg("[D3D11] successful presents=%u",frames);
    check("D3D11 Present",frames==80);
done:
    if(rt) ID3D11RenderTargetView_Release(rt);
    if(tex) ID3D11Texture2D_Release(tex);
    if(ctx) ID3D11DeviceContext_Release(ctx);
    if(swap) IDXGISwapChain_Release(swap);
    if(dev) ID3D11Device_Release(dev);
    FreeLibrary(dll);
}

/* Match the observed game boundary: headless 11.1 device remains alive while
 * a separate 11.0 device is created and used by concurrent AMD64 workers.
 * Each immediate context is used by only one thread at any given time.
 * No shared resource, cross-device copy, or unsupported simultaneous context
 * access is required. Every critical stage is logged BEFORE entering it. */
typedef HRESULT (WINAPI *device_fn)(IDXGIAdapter*,D3D_DRIVER_TYPE,HMODULE,UINT,
    const D3D_FEATURE_LEVEL*,UINT,UINT,ID3D11Device**,D3D_FEATURE_LEVEL*,ID3D11DeviceContext**);
struct multi_worker {
    unsigned id;
    HANDLE start, ready;
    ID3D11Device *dev;
    ID3D11DeviceContext *ctx;
    BOOL ok;
    unsigned iterations;
};
static CRITICAL_SECTION multi_log_lock;
static void worker_stage(unsigned id,const char *stage,HRESULT hr)
{
    EnterCriticalSection(&multi_log_lock);
    log_msg("[MULTI] worker=%u %s hr=%08lx",id,stage,(unsigned long)hr);
    LeaveCriticalSection(&multi_log_lock);
}
static DWORD WINAPI multi_worker_main(void *arg)
{
    struct multi_worker *w=arg;
    D3D11_TEXTURE2D_DESC d={0};
    ID3D11Texture2D *tex=NULL;
    ID3D11RenderTargetView *rt=NULL;
    ID3D11Texture2D *staging=NULL;
    HRESULT hr=E_FAIL;
    const float color[4]={w->id?0.1f:0.9f,0.2f,w->id?0.9f:0.1f,1};
    worker_stage(w->id,"thread entered",S_OK);
    SetEvent(w->ready);
    if(WaitForSingleObject(w->start,10000)!=WAIT_OBJECT_0) goto done;
    d.Width=128; d.Height=128; d.MipLevels=1; d.ArraySize=1;
    d.Format=DXGI_FORMAT_R8G8B8A8_UNORM; d.SampleDesc.Count=1;
    d.Usage=D3D11_USAGE_DEFAULT; d.BindFlags=D3D11_BIND_RENDER_TARGET;
    worker_stage(w->id,"BEGIN texture",S_OK);
    hr=ID3D11Device_CreateTexture2D(w->dev,&d,NULL,&tex);
    worker_stage(w->id,"RETURN texture",hr);
    if(FAILED(hr)||!tex) goto done;
    worker_stage(w->id,"BEGIN RTV",S_OK);
    hr=ID3D11Device_CreateRenderTargetView(w->dev,(ID3D11Resource*)tex,NULL,&rt);
    worker_stage(w->id,"RETURN RTV",hr);
    if(FAILED(hr)||!rt) goto done;
    d.Usage=D3D11_USAGE_STAGING; d.BindFlags=0; d.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
    worker_stage(w->id,"BEGIN staging",S_OK);
    hr=ID3D11Device_CreateTexture2D(w->dev,&d,NULL,&staging);
    worker_stage(w->id,"RETURN staging",hr);
    if(FAILED(hr)||!staging) goto done;
    for(unsigned i=0;i<16;i++) {
        D3D11_MAPPED_SUBRESOURCE m={0};
        if(i==0) worker_stage(w->id,"BEGIN clear/copy/flush",S_OK);
        ID3D11DeviceContext_ClearRenderTargetView(w->ctx,rt,color);
        ID3D11DeviceContext_CopyResource(w->ctx,(ID3D11Resource*)staging,(ID3D11Resource*)tex);
        ID3D11DeviceContext_Flush(w->ctx);
        if(i==0) worker_stage(w->id,"BEGIN Map",S_OK);
        hr=ID3D11DeviceContext_Map(w->ctx,(ID3D11Resource*)staging,0,D3D11_MAP_READ,0,&m);
        if(i==0||FAILED(hr)) worker_stage(w->id,"RETURN Map",hr);
        if(FAILED(hr)) goto done;
        BOOL match=FALSE;
        if(m.pData && m.RowPitch>=128*4) {
            const unsigned char *p=(const unsigned char*)m.pData+64*m.RowPitch+64*4;
            match=TRUE;
            for(unsigned k=0;k<4;k++) {
                int delta=(int)p[k]-(int)(color[k]*255.0f+0.5f);
                if(delta < -2 || delta > 2) match=FALSE;
            }
        }
        ID3D11DeviceContext_Unmap(w->ctx,(ID3D11Resource*)staging,0);
        if(!match) { hr=E_FAIL; worker_stage(w->id,"pixel mismatch",hr); goto done; }
        w->iterations++;
        Sleep(1);
    }
    w->ok=TRUE;
done:
    worker_stage(w->id,"BEGIN resource release",hr);
    if(staging) ID3D11Texture2D_Release(staging);
    if(rt) ID3D11RenderTargetView_Release(rt);
    if(tex) ID3D11Texture2D_Release(tex);
    worker_stage(w->id,"END worker",w->ok?S_OK:E_FAIL);
    return w->ok?0:1;
}
static void multi_device_test(HWND window)
{
    HMODULE dll=NULL;
    device_fn create=NULL;
    create_fn create_swap=NULL;
    ID3D11Device *dev[2]={0};
    ID3D11DeviceContext *ctx[2]={0};
    IDXGISwapChain *swap=NULL;
    ID3D11Texture2D *back=NULL;
    ID3D11RenderTargetView *rt=NULL;
    HANDLE threads[2]={0}, start=NULL;
    struct multi_worker workers[2]={{0}};
    D3D_FEATURE_LEVEL level[2]={D3D_FEATURE_LEVEL_11_1,D3D_FEATURE_LEVEL_11_0};
    D3D_FEATURE_LEVEL actual=0;
    DXGI_SWAP_CHAIN_DESC desc={0};
    HRESULT hr;
    const float green[4]={0.05f,0.85f,0.15f,1};
    unsigned frames=0;
    InitializeCriticalSection(&multi_log_lock);
    log_msg("[BEGIN] MULTI two live devices, 11.1 then 11.0");
    dll=LoadLibraryA("d3d11.dll");
    if(!dll) { check("multi load d3d11",FALSE); goto done; }
    create=(device_fn)(void*)GetProcAddress(dll,"D3D11CreateDevice");
    create_swap=(create_fn)(void*)GetProcAddress(dll,"D3D11CreateDeviceAndSwapChain");
    if(!create||!create_swap) { check("multi exports",FALSE); goto done; }
    log_msg("[MULTI] BEGIN device 0 (11.1 headless)");
    hr=create(NULL,D3D_DRIVER_TYPE_HARDWARE,NULL,0,&level[0],1,D3D11_SDK_VERSION,&dev[0],&actual,&ctx[0]);
    log_msg("[MULTI] RETURN device 0 hr=%08lx feature=%x",(unsigned long)hr,actual);
    if(FAILED(hr)||!dev[0]||!ctx[0]||actual!=level[0]) { check("multi device 0",FALSE); goto done; }
    check("multi device 0 feature 11.1",TRUE);
    offscreen_d3d(dev[0],ctx[0]);

    /* Device 0 and its internal DXVK threads remain alive throughout. */
    desc.BufferDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BufferDesc.Width=640; desc.BufferDesc.Height=360;
    desc.SampleDesc.Count=1; desc.BufferUsage=DXGI_USAGE_RENDER_TARGET_OUTPUT;
    desc.BufferCount=1; desc.OutputWindow=window; desc.Windowed=TRUE;
    desc.SwapEffect=DXGI_SWAP_EFFECT_DISCARD;
    actual=0;
    log_msg("[MULTI] BEGIN device 1 (11.0 plus swapchain)");
    hr=create_swap(NULL,D3D_DRIVER_TYPE_HARDWARE,NULL,0,&level[1],1,D3D11_SDK_VERSION,&desc,&swap,&dev[1],&actual,&ctx[1]);
    log_msg("[MULTI] RETURN device 1 hr=%08lx feature=%x",(unsigned long)hr,actual);
    if(FAILED(hr)||!dev[1]||!ctx[1]||!swap||actual!=level[1]) { check("multi device 1",FALSE); goto done; }
    check("multi device 1 feature 11.0",TRUE);
    start=CreateEventW(NULL,TRUE,FALSE,NULL);
    if(!start) { check("multi start gate",FALSE); goto done; }
    for(unsigned i=0;i<2;i++) {
        workers[i].id=i; workers[i].start=start;
        workers[i].dev=dev[i]; workers[i].ctx=ctx[i];
        workers[i].ready=CreateEventW(NULL,TRUE,FALSE,NULL);
        if(!workers[i].ready) { check("multi ready event",FALSE); goto done; }
        log_msg("[MULTI] BEGIN CreateThread %u",i);
        threads[i]=CreateThread(NULL,0,multi_worker_main,&workers[i],0,NULL);
        if(!threads[i]) { check("multi worker creation",FALSE); goto done; }
        if(WaitForSingleObject(workers[i].ready,5000)!=WAIT_OBJECT_0) {
            check("multi worker ready",FALSE); goto done;
        }
        log_msg("[MULTI] worker %u ready",i);
    }
    log_msg("[MULTI] BEGIN concurrent resource workload");
    SetEvent(start);
    for(unsigned i=0;i<2;i++) {
        if(WaitForSingleObject(threads[i],20000)!=WAIT_OBJECT_0) {
            check("multi worker join",FALSE); goto done;
        }
        log_msg("[MULTI] worker %u iterations=%u",i,workers[i].iterations);
        check("multi worker readback",workers[i].ok && workers[i].iterations==16);
    }
    log_msg("[MULTI] BEGIN GetBuffer/RTV");
    hr=IDXGISwapChain_GetBuffer(swap,0,&IID_ID3D11Texture2D,(void**)&back);
    if(FAILED(hr)||!back) { check("multi backbuffer",FALSE); goto done; }
    hr=ID3D11Device_CreateRenderTargetView(dev[1],(ID3D11Resource*)back,NULL,&rt);
    if(FAILED(hr)||!rt) { check("multi backbuffer RTV",FALSE); goto done; }
    log_msg("[MULTI] BEGIN GREEN presentation with both devices alive");
    for(unsigned i=0;i<40 && pump();i++) {
        ID3D11DeviceContext_ClearRenderTargetView(ctx[1],rt,green);
        /* First present intentionally has no staging readback/forced flush. */
        if(!i) log_msg("[MULTI] BEGIN first unforced Present");
        hr=IDXGISwapChain_Present(swap,0,0);
        if(!i||hr!=S_OK) log_msg("[MULTI] RETURN Present hr=%08lx",(unsigned long)hr);
        if(hr!=S_OK) break;
        frames++; Sleep(100);
    }
    log_msg("[MULTI] successful presents=%u",frames);
    check("multi presentation",frames==40);
    {
        const float blue[4]={0.05f,0.15f,0.95f,1};
        /* Compare against the previously visible v3 path on the same device.
         * Retain the same D3D11 backbuffer interface as the v3 probe. */
        unsigned forced=0;
        log_msg("[MULTI] BEGIN BLUE comparison: staging readback before every present");
        for(unsigned i=0;i<40 && pump();i++) {
            ID3D11DeviceContext_ClearRenderTargetView(ctx[1],rt,blue);
            if(!read_texture(dev[1],ctx[1],back,"forced BLUE",blue)) {
                check("multi forced backbuffer readback",FALSE); break;
            }
            hr=IDXGISwapChain_Present(swap,0,0);
            if(hr!=S_OK) { log_msg("[MULTI] forced Present hr=%08lx",(unsigned long)hr); break; }
            forced++; Sleep(100);
        }
        log_msg("[MULTI] forced presents=%u",forced);
        check("multi forced presentation",forced==40);
    }
done:
    if(start) SetEvent(start);
    for(unsigned i=0;i<2;i++) if(threads[i]) {
        /* Do not free a context while a worker might still access it. */
        if(WaitForSingleObject(threads[i],5000)!=WAIT_OBJECT_0) {
            check("multi cleanup worker join",FALSE);
            log_msg("[STOP] worker still alive; skip unsafe resource release");
            ExitProcess(1);
        }
        CloseHandle(threads[i]);
    }
    for(unsigned i=0;i<2;i++) if(workers[i].ready) CloseHandle(workers[i].ready);
    if(start) CloseHandle(start);
    log_msg("[MULTI] BEGIN release second device");
    if(rt) ID3D11RenderTargetView_Release(rt);
    if(back) ID3D11Texture2D_Release(back);
    if(ctx[1]) ID3D11DeviceContext_Release(ctx[1]);
    if(swap) IDXGISwapChain_Release(swap);
    if(dev[1]) ID3D11Device_Release(dev[1]);
    log_msg("[MULTI] BEGIN release first device");
    if(ctx[0]) ID3D11DeviceContext_Release(ctx[0]);
    if(dev[0]) ID3D11Device_Release(dev[0]);
    if(dll) FreeLibrary(dll);
    DeleteCriticalSection(&multi_log_lock);
    log_msg("[END] MULTI");
}

int main(int argc,char **argv)
{
    WNDCLASSA wc={0}; char path[MAX_PATH]; HWND w;
    DWORD len=GetModuleFileNameA(NULL,path,sizeof(path));
    if(len && len<sizeof(path)) {
        char *p=strrchr(path,'\\');
        if(p && (size_t)(p-path)+sizeof("\\NX2GraphicsProbe.log")<sizeof(path)) {
            strcpy(p+1,"NX2GraphicsProbe.log");
            log_file=CreateFileA(path,GENERIC_WRITE,FILE_SHARE_READ,NULL,CREATE_ALWAYS,FILE_ATTRIBUTE_NORMAL,NULL);
        }
    }
    log_msg("[BEGIN] NX2 AMD64 Graphics Probe v5 (unforced vs forced presentation)");
    wc.lpfnWndProc=window_proc; wc.hInstance=GetModuleHandleA(NULL);
    wc.style=CS_OWNDC; wc.lpszClassName="NX2GraphicsProbe";
    wc.hCursor=LoadCursorA(NULL,IDC_ARROW);
    if(!RegisterClassA(&wc)) { check("RegisterClass",FALSE); goto finish; }
    const char *names[]={"GDI RED","OpenGL GREEN","D3D11 BLUE"};
    const char *modes[]={"gdi","gl","d3d11"};
    /* Default multi-device test. Explicit d3d11 retains the v3 baseline;
     * all retains the original red/green/blue sequence. */
    const char *mode=argc>1?argv[1]:"multi";
    log_msg("[MODE] %s",mode);
    if(!strcmp(mode,"multi")) {
        w=make_window("D3D11 MULTI GREEN");
        if(!w) check("multi window",FALSE);
        else { multi_device_test(w); DestroyWindow(w); }
        goto finish;
    }
    if(strcmp(mode,"all") && strcmp(mode,"gdi") && strcmp(mode,"gl") && strcmp(mode,"d3d11")) {
        check("unknown probe mode",FALSE); goto finish;
    }
    for(unsigned i=0;i<3;i++) {
        if(strcmp(mode,"all") && strcmp(mode,modes[i])) continue;
        log_msg("[BEGIN] window %s",names[i]);
        w=make_window(names[i]);
        if(!w) { check("CreateWindow",FALSE); continue; }
        if(i==0) gdi_test(w);
        else if(i==1) gl_test(w);
        else d3d_test(w);
        DestroyWindow(w);
        log_msg("[END] %s",names[i]);
    }
finish:
    log_msg("[END] failures=%u",failures);
    if(log_file!=INVALID_HANDLE_VALUE) CloseHandle(log_file);
    return failures?1:0;
}
