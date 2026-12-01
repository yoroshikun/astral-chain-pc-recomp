# iOS port work

Status: the game boots in the iOS Simulator but draws nothing there; no device build has run yet. On 2026-12-01
the macOS port, built for the iOS Simulator (iOS 27.0, iPad Pro 13-inch (M5)) with the player's files in the app,
launched, translated its 533 shaders with the Mac's translator, started the guest and played its audio for over
5,400 frames at the 60 fps patch. The screen stays black because the Simulator's GPU cannot run the renderer's
pipelines (below).

## Build and run in the Simulator

```sh
tools/build_deps_ios.sh sim                                   # SDL3, Opus, libvpx, zstd, MoltenVK -> toolchain/ios-sim
.venv/bin/python tools/build_game.py --target ios-sim         # -> build/ios-sim-v101/astralchain
xcrun simctl boot <udid>
.venv/bin/python tools/package_ios.py --target ios-sim --link-host --install <udid>
xcrun simctl launch --console-pty <udid> io.github.astralchainrecomp.game
```

Without `--link-host`, `package_ios.py` puts the whole RomFS (9.6 GB for 1.0.1) into the app as an APFS clone, which
takes no extra disk space on the same volume. Installing such an app into a Simulator on another disk copies it.
`--link-host` leaves the RomFS out of the app and `--install` links the Mac's RomFS into the app's Documents
instead. The Simulator installer refuses symbolic links inside the bundle that point outside it, so the links go
into Documents. Xcode 27 has no Simulator.app; DeviceHub (Xcode.app/Contents/Applications) shows default-set devices
only, so a device in a custom `simctl --set` stays headless.

## How the port works

- `build_game.py --target ios-sim|ios` compiles the same generated C and runtime with the iOS SDK. MoltenVK is
  linked statically in place of the Vulkan loader, and SDL3 is static with its UIKit driver.
- `main` calls `SDL_RunApp`, which starts UIKit (scene lifecycle, which iOS 27 requires) and calls the game from its
  run loop. The first thread then serves `plat_main_run` as on macOS, and SDL's event wait pumps UIKit's run loop.
- `platform/ios.c`: the app's Documents stand for the folder of the executable (`plat_exe_path`). At each launch
  every entry of the bundle's `game/` folder gets a link there. Logs, saves, settings and new shaders are written
  to Documents, which the Files app shows.
- Code that iOS lacks: `mach_vm.h` (the `vm_map.h` calls with the same 64-bit arguments), `libproc.h` (the
  `kern.proc` sysctl), MetalFX in the Simulator (stubs), and starting programs (`plat_spawn`, `plat_restart`
  report failure). The Simulator starts the Mac's shader translator, but only at its path on the Mac: a copy inside
  the app gets EACCES.
- The Simulator's executable is signed ad hoc without entitlements. A Simulator app is a Mac process, and the Mac
  refuses an ad hoc signature claiming restricted entitlements ("Security policy issue").

## Why the Simulator shows nothing

The Simulator's Metal device reports GPU family Apple 2 only. MoltenVK therefore reports no `shaderInt64` and no
`textureCompressionBC`, and refuses `VK_DYNAMIC_STATE_VERTEX_INPUT_BINDING_STRIDE`, which every pipeline of this
renderer uses (it needs Apple 4). A Simulator build logs the two missing features and goes on (`vk_device.c`). The
pipelines then fail, so nothing is drawn. Making the Simulator draw would need pipelines keyed by vertex stride,
decoding BC textures, and translated shaders without 64-bit integers. Devices with an A14 or newer (Apple 7+) have
all three, so this is a Simulator limit only.

## What a device needs

1. **Address space, the blocker.** Guest addresses equal host addresses, and the lifted code holds absolute
   addresses: the modules sit at 0x70_0000_0000 (448 GiB, `recomp/layout.py`), followed by the kernel region and
   the host-function window up to 0x73_0000_0000 (`runtime/host.h`). XNU caps an iOS process at
   `MACH_VM_JUMBO_ADDRESS` = 63 GiB even with `extended-virtual-addressing` or `increased-memory-limit`. Beyond that
   needs `com.apple.kernel.large-file-virtual-addressing`, which is Apple-private (`osfmk/mach/arm/vm_param.h`,
   `osfmk/vm/vm_map.c` `vm_map_range_configure`, `bsd/kern/kern_exec.c`). The jumbo map also leaves free only the
   default range (about 4-15.5 GiB, less the shared region) and one random 10 GiB data range. Other ports measured
   about 13 GiB usable ([ScarletNX #561](https://github.com/scarletnx/ScarletNX/pull/561),
   [LAS Recomp #238](https://github.com/peiikai/LASRecomp/pull/238)).

   The guest needs a new layout below about 15 GiB: the recompiler emits another `FIRST_BASE`, and the RomFS address
   the game parses (`ROMFS_BASES`, a constant in the game's code) is patched or relocated with it. The guest also
   needs much less room: today the RomFS window takes 9.6 GiB of address space, the stack and heap block 6 GiB and
   the alias region at least 8 GiB, against the 3.3 GiB the game maps. LAS Recomp's approach is a runtime-chosen base
   (`DYN_BASE`, `plat_place_guest` walking the map for a gap). That needs the lifter to add a base to every absolute
   address.
2. **Shaders without a child process.** iOS starts no programs. Either every shader is in the bundled cache under
   the device's own cache keys (host options differ per GPU: the Simulator's gave `f64=0 sg=1,1,1`), or the
   translator is built with .NET NativeAOT as a static library for `ios-arm64` and called in process.
3. **Signing.** `runtime/platform/ios.entitlements` asks for `increased-memory-limit` (any team) and
   `extended-virtual-addressing` (paid teams). `package_ios.py --target ios --sign <identity> --profile
   <profile>` signs. This Mac has only a Developer ID certificate, which cannot sign for devices.
4. **Lifecycle and input.** Stop rendering in the background (iOS kills GPU work there), add touch controls, and
   save on `applicationWillResignActive`. Game controllers already come through SDL3's GameController support.
