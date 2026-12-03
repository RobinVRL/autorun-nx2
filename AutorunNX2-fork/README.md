# AutorunNX2

An attempt at porting [Autorun](https://github.com/autorunhq/autorun) to Nintendo Switch 2.

The goal is to bring Autorun's Windows compatibility layer to the Switch 2 as a standalone homebrew application, without requiring an NSP forwarder. The project is still experimental and is not ready for playing Windows games.

## What works so far

- The native launcher builds and runs on the Switch 2.
- The runtime can detect the available CPU cores and query the console's memory.
- Native JIT code allocation, execution and cleanup have been tested successfully.
- Wine's host-side memory initialization and bookkeeping work in hardware tests, including simultaneous allocations totaling 208 MiB.
- Basic guest memory allocation, reading, writing, protection checks and release work in a limited diagnostic environment.
- The Box64 interpreter can fetch and decode test instructions across separate guest memory pages and reject inaccessible instruction data.
- The build produces a single NRO launcher alongside its required runtime files, with an included incremental FTP transfer tool.

## What doesn't work yet

Windows applications and games cannot currently be launched successfully with this version. The guest memory implementation is still limited to diagnostic tests and is not ready for general Windows execution.

## What's left

- Complete guest memory support and connect it to Wine and the CPU translators, including Box64 memory operands and stack access.
- Get a basic Windows executable running before moving on to more complex applications and games.
- Finish and validate thread handling, exceptions and general Windows compatibility.
- Test graphics through OunceVK and DXVK, audio, input and performance in actual Windows applications.
- Investigate an occasional stall when returning to the launcher after diagnostic tests.

## Building

Run BuildV2.bat on Windows with the Switch 2 libounce/devkitPro SDK, OunceVK, MSYS2, Python 3.11+, Git, CMake and make installed. Regular MSYS2 host GCC and PE build tools are needed for the shared Wine DLL build; set NX2_PE_BASH if MSYS2 is installed outside C:\msys64. The scripts fetch pinned upstream source and verified dependency bundles and build the required components. First build may require substantial downloads.

Output: `ReleaseV2/switch/AutorunV2/AutorunV2.nro`.

## Transferring to your Switch 2

You can copy the contents of `ReleaseV2/switch` to the `switch` folder on your SD card manually, or use the included FTP transfer script.

1. Connect your PC and Switch 2 to the same local network.
2. Start an FTP server on your Switch 2 that exposes the SD card.
3. Note the IP address and port shown by the FTP server. For example, if it shows IP `192.168.1.50` and port `1337`, your FTP endpoint is `ftp://192.168.1.50:1337`. These are example values; use your own console's address and server port.
4. After a successful build, double-click `TransferV2.bat`.
5. When asked for the FTP endpoint, type your own address in the format above and press Enter.

No source changes are required. To supply the address directly, open Command Prompt in the repository folder and run:

```bat
TransferV2.bat -Endpoint ftp://192.168.1.50:1337
```

Replace `192.168.1.50` and `1337` with your console's actual IP and FTP port. To remember your address for future double-click launches, you can optionally run this once in Command Prompt and then open a new terminal or restart Explorer/sign out and back in so it inherits the updated environment:

```bat
setx AUTORUNNX2_FTP "ftp://192.168.1.50:1337"
```

Use `-Preview` to list pending files without uploading, or `-Full` to resend all manifest files. The script verifies local file hashes and resumes incremental transfers for the same FTP endpoint. The destination on your SD card is `/switch/AutorunV2`. If you replace or erase your SD card, use `-Full` rather than relying on the previous transfer history.

Keep FTP on your trusted local network; the transfer script uses plain FTP, not encrypted FTP.

The checked-in V2 source is the working source tree; no V1 build or release directory is required. Generated binaries, caches and logs are excluded. This standalone build layout has not yet been tested end to end.

Upstream licenses apply. No commercial game files are included.