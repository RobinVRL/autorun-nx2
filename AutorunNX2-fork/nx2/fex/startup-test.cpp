#include "nx2_trace.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <initializer_list>
using NTSTATUS = int;
constexpr int STATUS_SUCCESS=0, STATUS_NO_MEMORY=1, STATUS_DLL_INIT_FAILED=2;
constexpr unsigned MEM_COMMIT=1, MEM_RESERVE=2, MEM_TOP_DOWN=4;
constexpr unsigned PAGE_READWRITE=4, PAGE_EXECUTE_READ=32, PAGE_EXECUTE_READWRITE=64;
static uint8_t page[4096];
static bool allocationFails;
static uintptr_t exportAddress;
static void* X64ReturnInstr;
static uintptr_t NtDllBase=0x100000;
static uint32_t table[64];
static uint32_t* NtDllRedirectionLUT=table;
static uint32_t NtDllRedirectionLUTSize=64;
namespace Exception { uintptr_t KiUserExceptionDispatcher; }
namespace FEXCore::Utils { constexpr unsigned FEX_PAGE_SIZE=4096; }
namespace FEXCore::Allocator { void HorizonTrace(uint64_t, uint64_t=0) {} }
void* VirtualAlloc(void*, unsigned size, unsigned flags, unsigned protection) {
  if (size!=sizeof(page) || flags!=(MEM_COMMIT|MEM_RESERVE|MEM_TOP_DOWN) || protection!=PAGE_READWRITE) std::abort();
  return allocationFails ? nullptr : page;
}
void* GetProcAddress(void*, const char*) { return reinterpret_cast<void*>(exportAddress); }
struct Tracker {
  void HandleMemoryProtectionNotification(uint64_t address, uint64_t size, unsigned protection) {
    if (address!=reinterpret_cast<uintptr_t>(page) || size!=sizeof(page) || protection!=PAGE_EXECUTE_READ || page[0]!=0xc3)
      std::abort();
  }
} tracker;
static Tracker* InvalidationTracker=&tracker;
static NTSTATUS startup() {
  void* NtDll=nullptr;
// STARTUP_UNDER_TEST
  return STATUS_SUCCESS;
}
int main() {
  table[8]=0x1234;
  exportAddress=NtDllBase+8;
  if (startup()!=STATUS_SUCCESS || page[0]!=0xc3 || Exception::KiUserExceptionDispatcher!=NtDllBase+0x1234) return 1;
  allocationFails=true;
  if (startup()!=STATUS_NO_MEMORY) return 2;
  allocationFails=false;
  for (auto address : {uintptr_t(0), NtDllBase-1, NtDllBase+64, NtDllBase+7}) {
    exportAddress=address;
    if (startup()!=STATUS_DLL_INIT_FAILED) return 3;
  }
  exportAddress=NtDllBase+8;
  NtDllRedirectionLUT=nullptr;
  if (startup()!=STATUS_DLL_INIT_FAILED) return 4;
  std::puts("PASS: actual startup block uses RW, writes before notification, and rejects invalid allocation/export/LUT cases");
}
