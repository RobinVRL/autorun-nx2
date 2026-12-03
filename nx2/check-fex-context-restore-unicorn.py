#!/usr/bin/env python3
"""Execute the actual NX2 FEX exception-restoration assembly in Unicorn.

The older source/object checks prove that the right offset names and stores
exist; this checks the instructions actually reconstruct the entire ARM64
guest context before the Horizon svcReturnFromException call.  It does not
substitute for a console test of the kernel SVC or exception-entry delivery.
"""

import pathlib
import re
import shutil
import subprocess
import tempfile

from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn import arm64_const as regs


ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSEMBLY = ROOT / "upstream/horizon-wine/source/fex_context.S"
CODE_BASE = 0x1000000
DATA_BASE = 0x1100000
DUMP = 0x2001000
CONTEXT = 0x2011000


def assemble():
    clang = shutil.which("clang")
    nm = shutil.which("llvm-nm")
    objcopy = shutil.which("llvm-objcopy")
    assert clang and nm and objcopy, "clang/llvm-nm/llvm-objcopy are required"
    with tempfile.TemporaryDirectory(prefix="nx2-fex-unicorn-") as tmp:
        directory = pathlib.Path(tmp)
        support = directory / "support.S"
        elf = directory / "fex.elf"
        binary = directory / "fex.bin"
        support.write_text("""
.text
.global __real___libnx_exception_entry
__real___libnx_exception_entry: b .
.global __libnx_exception_returnentry
__libnx_exception_returnentry: b .
.bss
.balign 16
.global wine_nx_arm64ec_preloader_probe
wine_nx_arm64ec_preloader_probe: .skip 128
.balign 16
.global wine_nx_fex_exception_slots
wine_nx_fex_exception_slots: .skip 6144
""")
        subprocess.run([clang, "--target=aarch64-none-elf", "-fuse-ld=lld", "-nostdlib",
                        "-D__SWITCH2__", f"-Wl,-Ttext=0x{CODE_BASE:x}",
                        f"-Wl,-Tdata=0x{DATA_BASE:x}",
                        "-Wl,--entry=__wrap___libnx_exception_entry",
                        str(ASSEMBLY), str(support), "-o", str(elf)], check=True)
        symbols = subprocess.check_output([nm, str(elf)], text=True)
        values = {match.group(2): int(match.group(1), 16)
                  for line in symbols.splitlines()
                  if (match := re.match(r"^([0-9a-fA-F]+)\s+\w\s+(\S+)$", line))}
        subprocess.run([objcopy, "-O", "binary", "-j", ".text", str(elf),
                        str(binary)], check=True)
        return values, binary.read_bytes()


def put64(uc, address, value):
    uc.mem_write(address, value.to_bytes(8, "little"))


def put32(uc, address, value):
    uc.mem_write(address, value.to_bytes(4, "little"))


def get64(uc, address):
    return int.from_bytes(uc.mem_read(address, 8), "little")


def run_case(symbols, code, armed):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    # ld.lld keeps .bss close to .text when there is no initialized .data.
    # Include both sections rather than assuming the -Tdata hint fixes .bss.
    uc.mem_map(CODE_BASE, 0x40000)
    uc.mem_write(CODE_BASE, code)
    uc.mem_map(DATA_BASE, 0x20000)
    uc.mem_map(0x2000000, 0x40000)

    probe = symbols["wine_nx_arm64ec_preloader_probe"]
    assert CODE_BASE <= probe < CODE_BASE + 0x40000, f"probe mapped at 0x{probe:x}"
    assert symbols["wine_nx_fex_exception_slots"] + 6144 < CODE_BASE + 0x40000

    for i in range(29):
        put64(uc, CONTEXT + 8 + i * 8, 0x112233440000 + i * 0x101)
    put64(uc, CONTEXT + 240, 0xABCDEF1)
    put64(uc, CONTEXT + 248, 0xABCDEF2)
    put64(uc, CONTEXT + 256, 0xABCDEF3)
    put64(uc, CONTEXT + 264, 0xABCDEF4)
    put32(uc, CONTEXT + 4, 0x400017)
    put32(uc, CONTEXT + 784, 0x800000)
    put32(uc, CONTEXT + 788, 0x08000000)
    for i in range(32):
        uc.mem_write(CONTEXT + 272 + i * 16, (0x1234560000 + i).to_bytes(16, "little"))

    put64(uc, DUMP, CONTEXT)
    put64(uc, DUMP + 88, symbols["wine_nx_fex_continue_context"])
    uc.reg_write(regs.UC_ARM64_REG_X1, DUMP)
    uc.reg_write(regs.UC_ARM64_REG_X18, 0x1234)
    uc.reg_write(regs.UC_ARM64_REG_SP, 0x202FFF0)
    uc.reg_write(regs.UC_ARM64_REG_TPIDRRO_EL0, 0x12345600)
    if armed:
        put32(uc, probe + 60, 1)
        put64(uc, probe + 72, 0x12345600)

    interrupts = []

    def interrupt(emu, number, unused):
        pc = emu.reg_read(regs.UC_ARM64_REG_PC)
        # Unicorn reports PC one instruction after an SVC exception.
        interrupts.append((number, pc, int.from_bytes(emu.mem_read(pc - 4, 4), "little")))
        emu.emu_stop()

    uc.hook_add(UC_HOOK_INTR, interrupt)
    uc.emu_start(symbols["__wrap___libnx_exception_entry"], CODE_BASE + 0x10000,
                 count=500)
    assert len(interrupts) == 1 and interrupts[0][0] == 2 and interrupts[0][2] == 0xd4000501, (
        f"expected Horizon svc #0x28, got {interrupts}"
    )
    assert uc.reg_read(regs.UC_ARM64_REG_X0) == 0, "SVC requires x0=0"
    for i in range(9):
        assert get64(uc, DUMP + i * 8) == get64(uc, CONTEXT + 8 + i * 8), f"dump x{i}"
    for i in range(9, 30):
        register = getattr(regs, f"UC_ARM64_REG_X{i}")
        expected = get64(uc, CONTEXT + 8 + i * 8) if i < 29 else 0xABCDEF1
        assert uc.reg_read(register) == expected, f"register x{i} mismatch"
    assert get64(uc, DUMP + 72) == 0xABCDEF2
    assert get64(uc, DUMP + 80) == 0xABCDEF3
    assert get64(uc, DUMP + 88) == 0xABCDEF4
    assert int.from_bytes(uc.mem_read(DUMP + 96, 4), "little") == 0x400017
    assert uc.reg_read(regs.UC_ARM64_REG_FPCR) == 0x800000
    assert uc.reg_read(regs.UC_ARM64_REG_FPSR) == 0x08000000
    for i in range(32):
        observed = uc.reg_read(getattr(regs, f"UC_ARM64_REG_Q{i}"))
        assert observed == 0x1234560000 + i, f"SIMD q{i}"
    assert int.from_bytes(uc.mem_read(probe + 60, 4), "little") == (3 if armed else 0)
    print(f"FEX compiled restore {'armed' if armed else 'unarmed'}: x0-x29, "
          "SP/LR/PC, FPCR/FPSR, q0-q31, SVC and probe PASS")


def run_capture(symbols, code, nested=False):
    """Exercise the other production SVC: saving interrupted live x9-x29."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(CODE_BASE, 0x40000)
    uc.mem_write(CODE_BASE, code)
    uc.mem_map(0x2000000, 0x40000)
    tls = 0x12345600
    slot = symbols["wine_nx_fex_exception_slots"]
    base = 0x2030000
    frame = base + 0x3c00 if nested else base
    expected_sp = base + 0x4000 if nested else 0x2020000
    uc.reg_write(regs.UC_ARM64_REG_TPIDRRO_EL0, tls)
    uc.reg_write(regs.UC_ARM64_REG_X0, 0x42)
    uc.reg_write(regs.UC_ARM64_REG_X1, DUMP)
    put64(uc, slot, tls)
    put64(uc, slot + 8, base)
    put64(uc, slot + 16, base + 0x8000)

    for i in range(9):
        put64(uc, DUMP + 8 * i, 0x101000 + i)
    for i in range(9, 30):
        uc.reg_write(getattr(regs, f"UC_ARM64_REG_X{i}"), 0x202000 + i)
    for i in range(32):
        uc.reg_write(getattr(regs, f"UC_ARM64_REG_Q{i}"), 0x303000 + i)
    uc.reg_write(regs.UC_ARM64_REG_FPCR, 0x800000)
    uc.reg_write(regs.UC_ARM64_REG_FPSR, 0x08000000)
    put64(uc, DUMP + 72, 0xFEED0001)
    put64(uc, DUMP + 80, expected_sp)
    put64(uc, DUMP + 88, 0xFEED0003)
    put32(uc, DUMP + 96, 0x400001)
    put32(uc, DUMP + 100, 0x400002)
    put32(uc, DUMP + 104, 0x400003)
    put32(uc, DUMP + 108, 0x400004)
    put64(uc, DUMP + 112, 0xFEED0005)

    interrupts = []

    def interrupt(emu, number, unused):
        pc = emu.reg_read(regs.UC_ARM64_REG_PC)
        interrupts.append((number, int.from_bytes(emu.mem_read(pc - 4, 4), "little")))
        emu.emu_stop()

    uc.hook_add(UC_HOOK_INTR, interrupt)
    uc.emu_start(symbols["__wrap___libnx_exception_entry"], CODE_BASE + 0x10000,
                 count=3000)
    assert interrupts == [(2, 0xd4000501)], f"capture SVC mismatch: {interrupts}"
    assert get64(uc, DUMP) == frame, "dump register x0 must point at captured FEX frame"
    # When interrupted on the exception stack, the wrapper reserves a frame
    # below that SP. Otherwise the return trampoline uses the whole stack.
    assert get64(uc, DUMP + 80) == (frame if nested else base + 0x8000), (
        "unexpected exception return stack"
    )
    assert get64(uc, DUMP + 88) == symbols["__libnx_exception_returnentry"]
    assert int.from_bytes(uc.mem_read(frame, 4), "little") == 0x42
    assert int.from_bytes(uc.mem_read(frame + 4, 4), "little") == 0x800000
    assert int.from_bytes(uc.mem_read(frame + 8, 4), "little") == 0x08000000
    assert int.from_bytes(uc.mem_read(frame + 12, 4), "little") == 0xfec0
    for i in range(29):
        expected = (0x101000 + i) if i < 9 else (0x202000 + i)
        assert get64(uc, frame + 16 + i * 8) == expected, f"saved x{i}"
    assert get64(uc, frame + 256) == 0xFEED0001
    assert get64(uc, frame + 264) == expected_sp
    assert get64(uc, frame + 272) == 0xFEED0003
    for i in range(32):
        observed = int.from_bytes(uc.mem_read(frame + 288 + 16 * i, 16), "little")
        assert observed == 0x303000 + i, f"saved SIMD q{i}"
    assert [int.from_bytes(uc.mem_read(frame + 800 + 4 * i, 4), "little")
            for i in range(4)] == [0x400001, 0x400002, 0x400003, 0x400004]
    assert get64(uc, frame + 816) == 0xFEED0005
    print(f"FEX compiled capture ({'nested' if nested else 'first'}): x0-x29, "
          "SP/LR/PC, FPCR/FPSR, q0-q31, "
          "ESR/FAR and returnentry SVC PASS")


def run_preloader_fault(symbols, code):
    """Exercise the first real exception snapshot without a registered slot."""
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(CODE_BASE, 0x40000)
    uc.mem_write(CODE_BASE, code)
    uc.mem_map(0x2000000, 0x40000)
    probe = symbols["wine_nx_arm64ec_preloader_probe"]
    token = 0x12345600
    pc = 0xffefd568
    far = 0xffefd569
    sp = 0x8014fc70
    teb = 0xc5a8000
    esr = 0x8600000d
    put32(uc, probe + 60, 1)
    put64(uc, probe + 72, token)
    put64(uc, DUMP + 80, sp)
    put64(uc, DUMP + 88, pc)
    put32(uc, DUMP + 108, esr)
    put64(uc, DUMP + 112, far)
    uc.reg_write(regs.UC_ARM64_REG_TPIDRRO_EL0, token)
    uc.reg_write(regs.UC_ARM64_REG_X0, 0x42)
    uc.reg_write(regs.UC_ARM64_REG_X1, DUMP)
    uc.reg_write(regs.UC_ARM64_REG_X18, teb)

    reached = []

    def code_hook(emu, address, size, unused):
        if address == symbols["__real___libnx_exception_entry"]:
            reached.append(address)
            emu.emu_stop()

    uc.hook_add(UC_HOOK_CODE, code_hook)
    uc.emu_start(symbols["__wrap___libnx_exception_entry"], CODE_BASE + 0x10000,
                 count=2500)
    assert reached == [symbols["__real___libnx_exception_entry"]]
    assert get64(uc, probe + 24) == pc
    assert get64(uc, probe + 32) == far
    assert get64(uc, probe + 40) == sp
    assert get64(uc, probe + 48) == teb
    assert int.from_bytes(uc.mem_read(probe + 56, 4), "little") == esr
    assert int.from_bytes(uc.mem_read(probe + 60, 4), "little") == 1
    assert int.from_bytes(uc.mem_read(probe + 64, 4), "little") == 1
    assert uc.reg_read(regs.UC_ARM64_REG_X0) == 0x42
    assert uc.reg_read(regs.UC_ARM64_REG_X1) == DUMP
    print("ARM64EC compiled preloader first-fault snapshot and libnx fallthrough PASS")


if __name__ == "__main__":
    symbols, code = assemble()
    run_case(symbols, code, False)
    run_case(symbols, code, True)
    run_capture(symbols, code)
    run_capture(symbols, code, nested=True)
    run_preloader_fault(symbols, code)
