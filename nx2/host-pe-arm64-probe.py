"""Execute packaged ARM64 PE ntdll RtlCreateHeap to its first external dependency.

This intentionally does not stub Wine syscalls. It reports the first actual
instruction, memory, or service boundary reached by the PE image on a host.
"""
import argparse
import ast
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dll", type=pathlib.Path)
    parser.add_argument("--base", type=lambda value: int(value, 0), default=None)
    parser.add_argument("--entry-rva", type=lambda value: int(value, 0), default=None)
    parser.add_argument("--mock-syscalls", action="store_true")
    parser.add_argument("--probe-allocate", action="store_true")
    parser.add_argument("--use-thunk", action="store_true")
    parser.add_argument("--hardware-layout", action="store_true")
    parser.add_argument("--use-dispatcher", action="store_true")
    parser.add_argument("--limit", type=int, default=200000)
    args = parser.parse_args()
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_MEM_INVALID, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1,
        UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5,
        UC_ARM64_REG_X6, UC_ARM64_REG_X7, UC_ARM64_REG_X8, UC_ARM64_REG_X16,
        UC_ARM64_REG_X18, UC_ARM64_REG_X23, UC_ARM64_REG_X24,
        UC_ARM64_REG_X28, UC_ARM64_REG_X30,
    )
    import pefile

    pe = pefile.PE(str(args.dll))
    assert pe.FILE_HEADER.Machine == 0xAA64, "expected ARM64X/ARM64 PE ntdll"
    if args.base is not None:
        pe.relocate_image(args.base)
    exports = {e.name: e.address for e in pe.DIRECTORY_ENTRY_EXPORT.symbols if e.name}
    entry = pe.OPTIONAL_HEADER.ImageBase + (args.entry_rva if args.entry_rva is not None
                                           else exports[b"RtlCreateHeap"])
    allocate = pe.OPTIONAL_HEADER.ImageBase + exports[b"NtAllocateVirtualMemory"]
    base = pe.OPTIONAL_HEADER.ImageBase
    end = base + pe.OPTIONAL_HEADER.SizeOfImage
    stack = 0x33d081b000 if args.hardware_layout else 0x700000000
    stack_size = 0x110000 if args.hardware_layout else 0x100000
    initial_sp = 0x33d091bfa0 if args.hardware_layout else stack + 0x80000
    teb = 0xc5a8000 if args.hardware_layout else 0x710000000
    ret = 0x720000000
    peb = 0xc5ac000 if args.hardware_layout else 0x730000000
    thunk = 0x600000000
    dispatcher = 0x600010000
    dispatcher_size = 0
    syscall_entry = None
    current_teb_entry = None
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(base, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFF) & ~0xFFF)
    uc.mem_write(base, pe.get_memory_mapped_image())
    regions = [(stack, stack_size), (teb, 0x10000), (ret, 0x1000)]
    if not args.hardware_layout:
        regions.append((peb, 0x10000))
    for address, size in regions:
        uc.mem_map(address, size)
    uc.mem_write(teb + 0x60, peb.to_bytes(8, "little"))
    uc.mem_write(ret, b"\x1f\x20\x03\xd5")  # nop sentinel
    if args.use_thunk:
        source = (pathlib.Path(__file__).resolve().parents[1] /
                  "upstream/dlls/ntdll/loader.c").read_text()
        fragment = source.split('".global wine_nx_invoke_pe_bootstrap_abi\\n"', 1)[1]
        fragment = '".global wine_nx_invoke_pe_bootstrap_abi\\n"' + fragment.split(');', 1)[0]
        assembly = "".join(ast.literal_eval(token) for token in
                           re.findall(r'"(?:\\.|[^"\\])*"', fragment))
        with tempfile.TemporaryDirectory(prefix="nx2-pe-thunk-") as directory:
            asm = pathlib.Path(directory) / "thunk.S"
            obj = pathlib.Path(directory) / "thunk.o"
            binary = pathlib.Path(directory) / "thunk.bin"
            asm.write_text(".text\n" + assembly)
            subprocess.run([shutil.which("clang"), "--target=aarch64-none-elf",
                            "-c", str(asm), "-o", str(obj)], check=True)
            subprocess.run([shutil.which("llvm-objcopy"), "-O", "binary",
                            str(obj), str(binary)], check=True)
            thunk_code = binary.read_bytes()
        uc.mem_map(thunk, 0x1000)
        uc.mem_write(thunk, thunk_code)
    if args.use_dispatcher:
        assert args.mock_syscalls
        source = (pathlib.Path(__file__).resolve().parents[1] /
                  "upstream/dlls/ntdll/unix/signal_arm64.c").read_text()
        fragment = source.split('".global __wine_syscall_dispatcher\\n"', 1)[1]
        fragment = '".global __wine_syscall_dispatcher\\n"' + fragment.split(');', 1)[0]
        assembly = "".join(ast.literal_eval(token) for token in
                           re.findall(r'"(?:\\.|[^"\\])*"', fragment))
        stubs = ("\n.text\n.global wine_nx_do_syscall\n"
                 "wine_nx_do_syscall: ret\n"
                 ".global wine_nx_current_teb\n"
                 "wine_nx_current_teb: ret\n"
                 ".data\n.balign 8\n.global wine_nx_arm64ec_dispatch_ret\n"
                 "wine_nx_arm64ec_dispatch_ret: .quad 0\n")
        with tempfile.TemporaryDirectory(prefix="nx2-pe-dispatcher-") as directory:
            asm = pathlib.Path(directory) / "dispatcher.S"
            elf = pathlib.Path(directory) / "dispatcher.elf"
            binary = pathlib.Path(directory) / "dispatcher.bin"
            asm.write_text(".text\n" + assembly + stubs)
            subprocess.run([shutil.which("clang"), "--target=aarch64-none-elf",
                            "-fuse-ld=lld", "-nostdlib", f"-Wl,-Ttext=0x{dispatcher:x}",
                            "-Wl,--entry=__wine_syscall_dispatcher", str(asm),
                            "-o", str(elf)], check=True)
            symbols = subprocess.check_output([shutil.which("llvm-nm"), str(elf)],
                                              text=True)
            addresses = {parts[2]: int(parts[0], 16) for line in symbols.splitlines()
                         if len(parts := line.split()) == 3}
            syscall_entry = addresses["wine_nx_do_syscall"]
            current_teb_entry = addresses["wine_nx_current_teb"]
            dispatcher = addresses["__wine_syscall_dispatcher"]
            subprocess.run([shutil.which("llvm-objcopy"), "-O", "binary",
                            str(elf), str(binary)], check=True)
            dispatcher_code = binary.read_bytes()
        dispatcher_size = (len(dispatcher_code) + 0xfff) & ~0xfff
        uc.mem_map(dispatcher, dispatcher_size)
        uc.mem_write(dispatcher, dispatcher_code)
        slot = int.from_bytes(uc.mem_read(allocate + 0x18, 8), "little")
        uc.mem_write(slot, dispatcher.to_bytes(8, "little"))
    uc.reg_write(UC_ARM64_REG_SP, initial_sp)
    uc.reg_write(UC_ARM64_REG_X18, teb)
    uc.reg_write(UC_ARM64_REG_X30, ret)
    for reg, value in ((UC_ARM64_REG_X0, entry if args.use_thunk else
                       (stack + 0x1000 if args.entry_rva is not None else 2)),
                       (UC_ARM64_REG_X1, teb if args.use_thunk else 0),
                       (UC_ARM64_REG_X2, 0), (UC_ARM64_REG_X3, 0),
                       (UC_ARM64_REG_X4, 0), (UC_ARM64_REG_X5, 0)):
        uc.reg_write(reg, value)
    if args.use_thunk:
        uc.reg_write(UC_ARM64_REG_X2, 2)
        uc.reg_write(UC_ARM64_REG_X6, 0)
        uc.reg_write(UC_ARM64_REG_X7, 0)
        for reg, value in ((UC_ARM64_REG_X18, 0x1818),
                           (UC_ARM64_REG_X23, 0x2323),
                           (UC_ARM64_REG_X24, 0x2424),
                           (UC_ARM64_REG_X28, 0x2828)):
            uc.reg_write(reg, value)
    state = {"instructions": 0, "last": 0, "boundary": None,
             "allocations": 0, "next_allocation": 0x740000000,
             "dispatcher_calls": 0, "dispatcher_abi_ok": True}

    def mock_allocate(emu, base_ptr, size_ptr):
        requested = int.from_bytes(emu.mem_read(base_ptr, 8), "little")
        size = int.from_bytes(emu.mem_read(size_ptr, 8), "little")
        if requested:
            state["boundary"] = f"fixed allocation requested addr=0x{requested:x} size=0x{size:x}"
            emu.emu_stop()
            return False
        length = (max(size, 1) + 0xfff) & ~0xfff
        allocated = state["next_allocation"]
        emu.mem_map(allocated, length)
        emu.mem_write(base_ptr, allocated.to_bytes(8, "little"))
        emu.mem_write(size_ptr, length.to_bytes(8, "little"))
        emu.reg_write(UC_ARM64_REG_X0, 0)
        state["next_allocation"] += length + 0x1000
        state["allocations"] += 1
        return True

    def code_hook(emu, address, size, unused):
        state["instructions"] += 1
        state["last"] = address
        if address == ret:
            state["boundary"] = "returned"
            emu.emu_stop()
        elif not base <= address < end and not (args.use_thunk and thunk <= address < thunk + 0x1000) and not (args.use_dispatcher and dispatcher <= address < dispatcher + dispatcher_size):
            state["boundary"] = f"external code 0x{address:x}"
            emu.emu_stop()
        elif args.use_dispatcher and address == syscall_entry:
            index = int.from_bytes(emu.mem_read(emu.reg_read(UC_ARM64_REG_SP) + 8, 8), "little")
            state["dispatcher_calls"] += 1
            state["dispatcher_abi_ok"] &= (emu.reg_read(UC_ARM64_REG_X1) == 0xffffffffffffffff and
                                           emu.reg_read(UC_ARM64_REG_X18) == teb and
                                           emu.reg_read(UC_ARM64_REG_SP) % 16 == 0)
            if index == 24 and mock_allocate(emu, emu.reg_read(UC_ARM64_REG_X2),
                                             emu.reg_read(UC_ARM64_REG_X4)):
                emu.reg_write(UC_ARM64_REG_PC, emu.reg_read(UC_ARM64_REG_X30))
            else:
                state["boundary"] = f"unsupported Unix syscall index={index}"
                emu.emu_stop()
        elif args.use_dispatcher and address == current_teb_entry:
            emu.reg_write(UC_ARM64_REG_X0, teb)
            emu.reg_write(UC_ARM64_REG_PC, emu.reg_read(UC_ARM64_REG_X30))
        elif args.entry_rva is None and address == allocate + 0x10:
            index = emu.reg_read(UC_ARM64_REG_X8)
            target = emu.reg_read(UC_ARM64_REG_X16)
            if args.use_dispatcher:
                pass
            elif args.mock_syscalls and index == 24 and target == 0:
                if mock_allocate(emu, emu.reg_read(UC_ARM64_REG_X1),
                                 emu.reg_read(UC_ARM64_REG_X3)):
                    emu.reg_write(UC_ARM64_REG_PC, address + 4)
            else:
                state["boundary"] = f"NtAllocateVirtualMemory dispatcher call index={index} target=0x{target:x}"
                emu.emu_stop()

    def memory_hook(emu, access, address, size, value, unused):
        state["boundary"] = f"invalid memory access={access} addr=0x{address:x} size={size} pc=0x{emu.reg_read(UC_ARM64_REG_PC):x}"
        return False

    uc.hook_add(UC_HOOK_CODE, code_hook)
    uc.hook_add(UC_HOOK_MEM_INVALID, memory_hook)
    try:
        uc.emu_start(thunk if args.use_thunk else entry, ret, count=args.limit)
    except Exception as exc:
        if state["boundary"] is None:
            state["boundary"] = f"emulator error: {exc}"
    if state["boundary"] is None:
        state["boundary"] = ("returned" if uc.reg_read(UC_ARM64_REG_PC) == ret
                             else "instruction limit")
    heap = uc.reg_read(UC_ARM64_REG_X0)
    print(f"machine=0x{pe.FILE_HEADER.Machine:x} image=0x{base:x} entry=0x{entry:x}")
    print(f"instructions={state['instructions']} last_pc=0x{state['last']:x}")
    print(f"mock_allocations={state['allocations']}")
    if args.use_dispatcher:
        print(f"dispatcher_calls={state['dispatcher_calls']} abi={'pass' if state['dispatcher_abi_ok'] else 'fail'}")
        assert state["dispatcher_calls"] >= 1 and state["dispatcher_abi_ok"]
    print(f"boundary={state['boundary']}")
    print(f"x0=0x{uc.reg_read(UC_ARM64_REG_X0):x} sp=0x{uc.reg_read(UC_ARM64_REG_SP):x} x18=0x{uc.reg_read(UC_ARM64_REG_X18):x}")
    if args.use_thunk:
        preserved = ((uc.reg_read(UC_ARM64_REG_X18), uc.reg_read(UC_ARM64_REG_X23),
                      uc.reg_read(UC_ARM64_REG_X24), uc.reg_read(UC_ARM64_REG_X28)) ==
                     (0x1818, 0x2323, 0x2424, 0x2828))
        print("thunk_registers=" + ("pass" if preserved else "fail"))
        assert preserved and state["boundary"] == "returned" and heap
    if args.probe_allocate:
        assert args.mock_syscalls and state["boundary"] == "returned" and heap
        state.update(instructions=0, last=0, boundary=None)
        uc.reg_write(UC_ARM64_REG_SP, initial_sp)
        uc.reg_write(UC_ARM64_REG_X30, ret)
        uc.reg_write(UC_ARM64_REG_X18, teb)
        uc.reg_write(UC_ARM64_REG_X0, heap)
        uc.reg_write(UC_ARM64_REG_X1, 0)
        uc.reg_write(UC_ARM64_REG_X2, 64)
        try:
            uc.emu_start(base + exports[b"RtlAllocateHeap"], ret, count=args.limit)
        except Exception as exc:
            if state["boundary"] is None:
                state["boundary"] = f"emulator error: {exc}"
        if state["boundary"] is None:
            state["boundary"] = ("returned" if uc.reg_read(UC_ARM64_REG_PC) == ret
                                 else "instruction limit")
        allocation = uc.reg_read(UC_ARM64_REG_X0)
        print(f"RtlAllocateHeap instructions={state['instructions']} "
              f"boundary={state['boundary']} result=0x{allocation:x}")
        if state["boundary"] == "returned" and allocation:
            payload = bytes(range(64))
            uc.mem_write(allocation, payload)
            assert bytes(uc.mem_read(allocation, 64)) == payload
            print("RtlAllocateHeap payload_write_read=pass")


if __name__ == "__main__":
    main()
