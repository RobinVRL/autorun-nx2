#include <CodeEmitter/Emitter.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>

alignas(4096) static unsigned char rx[8192], rw[8192];
static bool coherent;
namespace FEXCore::Allocator {
void* HorizonWritableAddress(const void* p) {
  if (!p || coherent) return const_cast<void*>(p);
  auto offset = reinterpret_cast<uintptr_t>(p) - reinterpret_cast<uintptr_t>(rx);
  if (offset >= sizeof(rx)) std::abort();
  return rw + offset;
}
void HorizonFlushICache(void*, size_t) {}
}
using Type = ARMEmitter::ForwardLabel::InstType;
static uint32_t fix(Type type, uint32_t opcode, size_t target, bool shared) {
  coherent = shared;
  std::memset(rx, 0, sizeof(rx));
  std::memset(rw, 0xa5, sizeof(rw));
  ARMEmitter::Emitter emitter(rx, sizeof(rx));
  emitter.dc32(opcode);
  if (type == Type::LONG_ADDRESS_GEN) { emitter.dc32(0); emitter.dc32(0); }
  emitter.SetCursorOffset(target);
  ARMEmitter::ForwardLabel::Reference ref {rx, type};
  if (!emitter.Bind(&ref)) std::abort();
  uint32_t result;
  std::memcpy(&result, (shared ? rx : rw) + (type == Type::LONG_ADDRESS_GEN ? 8 : 0), 4);
  if (!shared) for (unsigned char byte : rx) if (byte) std::abort();
  return result;
}
int main() {
  struct Case { const char* name; Type type; uint32_t opcode, expected; size_t target; };
  const Case cases[] = {
    {"ADR", Type::ADR, 0x10000005, 0x10000405, 128},
    {"ADRP", Type::ADRP, 0x90000005, 0xb0000005, 4096},
    {"B", Type::B, 0x14000000, 0x14000020, 128},
    {"BL", Type::B, 0x94000000, 0x94000020, 128},
    {"B.cond", Type::BC, 0x54000001, 0x54000401, 128},
    {"CBZ", Type::BC, 0xb4000009, 0xb4000409, 128},
    {"CBNZ", Type::BC, 0xb5000009, 0xb5000409, 128},
    {"TBZ", Type::TEST_BRANCH, 0x3608000b, 0x3608040b, 128},
    {"TBNZ", Type::TEST_BRANCH, 0x3708000b, 0x3708040b, 128},
    {"LDR literal", Type::RELATIVE_LOAD, 0x58000007, 0x58000407, 128},
    {"long address register", Type::LONG_ADDRESS_GEN, 21, 0x100003d5, 128},
  };
  for (const auto& test : cases) {
    const uint32_t shared = fix(test.type, test.opcode, test.target, true);
    const uint32_t staged = fix(test.type, test.opcode, test.target, false);
    if (shared != test.expected || staged != test.expected) {
      std::fprintf(stderr, "%s: expected %08x shared=%08x staged=%08x\n",
                   test.name, test.expected, shared, staged);
      return 1;
    }
  }
  std::puts("PASS: 11 FEX label cases, coherent and separate staging; RX untouched before publication");
}
