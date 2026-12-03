#pragma once
#include <stdint.h>
int nx2_vm_available(void);
int nx2_vm_selftest(void (*report)(const char*));
uint32_t nx2_vm_map(uint32_t process, uint64_t dst, uint64_t src, uint64_t size);
uint32_t nx2_vm_unmap(uint32_t process, uint64_t dst, uint64_t src, uint64_t size);
uint32_t nx2_vm_protect(uint32_t process, uint64_t dst, uint64_t size, uint32_t permission);
