# iOS port work

Status: the game runs on an iPhone. On 2026-12-01 an iPhone Air (A19 Pro, iOS 27) played the title movies and the
title screen at a mean of 58.9 fps over the first minute, with on-screen controls and the in-game menu. The iOS
Simulator boots the game too but draws nothing (below).

## Build and run on a device

```sh
tools/build_deps_ios.sh device                                 # -> toolchain/ios
.venv/bin/python tools/build_game.py --target ios              # -> build/ios-v101/astralchain
.venv/bin/python tools/package_ios.py --target ios --no-romfs --state <mac build of this branch> \
    --bundle-id <id> --sign "Apple Development: ..." --profile <profile>.mobileprovision
xcrun devicectl device install app --device <udid> build/ios-v101/AstralChain.app
# once: the RomFS into the app's Documents, which survives reinstalls (about 6 minutes over USB)
xcrun devicectl device copy to --device <udid> --domain-type appDataContainer --domain-identifier <id> \
    --source build/extracted/v101/romfs --destination Documents/romfs
xcrun devicectl device process launch --device <udid> --console <id>
```

Without `--no-romfs` the RomFS goes inside the app (9.7 GB, about 5 minutes per install). The profile must grant
`increased-memory-limit` and `extended-virtual-addressing`. Xcode's automatic signing makes one: build any app with
that bundle id, `ios.entitlements` as its entitlements and `-allowProvisioningUpdates`. `--state` names a Mac build
of the same branch that ran once (its boot prewarm translates the 533 stored shaders): the iPhone starts no
translator, and its shader cache keys equal the Mac's because both report `f64=0 sbuf=16 sg=32,32,32 gather=8
fragment-contract`.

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

## Address space on a device

XNU's source caps an iOS process at 63 GiB (`MACH_VM_JUMBO_ADDRESS`). The iPhone Air on iOS 27 differs: with the two
memory entitlements, a probe app found everything below 448 GiB taken (the shared region, a data range, the GPU
carve-out) and 448-512 GiB free. That is the window the macOS layout uses, so the guest keeps its fixed addresses.
The alias region is capped at 16 GiB there (`memory.c`), and guest threads get 64 MiB host stacks instead of 256
(`kernel.c`), so the threads' stacks fit beside the guest. Other devices and iOS versions are not checked.

## Controls

`touch.c` draws a Switch controller over the game while no gamepad is connected (setting `touch_controls`: auto, 1,
0). It has two sticks, the face buttons, the D-pad, L/R/ZL/ZR, the stick clicks, Minus, Plus, and "=", which opens
the in-game menu. While the menu is open, a finger works it as the mouse. Gamepads come through SDL3.

## Open

- Lifecycle: stop rendering in the background (iOS kills GPU work there) and save when the app is left.
- The layout of the controls is a first guess, made without trying it in play.
