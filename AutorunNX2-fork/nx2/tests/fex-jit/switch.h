#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t Result;
typedef struct { uint64_t addr,size; uint32_t perm; } MemoryInfo;
#define Perm_Rx 5
Result svcQueryMemory(MemoryInfo*,uint32_t*,uint64_t);
typedef enum { JitType_SetProcessMemoryPermission, JitType_CodeMemory } JitType;
typedef struct { JitType type; void *src_addr, *rx_addr, *rw_addr; size_t size; bool is_executable; } Jit;
#define R_FAILED(x) ((x)!=0)
#define R_SUCCEEDED(x) ((x)==0)
Result jitCreate(Jit*,size_t);
Result jitClose(Jit*);
Result jitTransitionToWritable(Jit*);
Result jitTransitionToExecutable(Jit*);
static inline void *jitGetRxAddr(Jit *j) { return j->rx_addr; }
static inline void *jitGetRwAddr(Jit *j) { return j->rw_addr; }
void armICacheInvalidate(void*,size_t);
