"""Bundle an iOS build into AstralChain.app with the player's game files inside (docs/ios.md).

    .venv/bin/python tools/package_ios.py --target ios-sim             # build/ios-sim-v101 -> build/ios-sim-v101/AstralChain.app
    .venv/bin/python tools/package_ios.py --target ios --sign "Apple Development: ..." --profile x.mobileprovision

The app holds the executable and, under game/, everything astralchain reads beside itself on the desktop: the
extracted ExeFS and RomFS (romfs.bin, about 9.6 GB for 1.0.1), romfs-index.bin, the UI catalogs (lang), the RomFS
patches, and the prepared shader state of a desktop build of the same version (--state, default build/<version>:
shader-cache and the pipeline files), which spares the device most translations. platform/ios.c links game/'s
entries into the app's Documents at each launch. RomFS and ExeFS are APFS clones where the source is on the same
volume (no second copy), else copies.

For the Simulator the macOS shader translator (build/xlate/ac_xlate) goes in too, as a link to the Mac's file: a
Simulator app can start a Mac program where it lies, though not a copy inside the app. An iPhone cannot, so there every shader must already be in the bundled cache (docs/ios.md).

The app contains game code and data derived from the game: for your own devices only, never publish or share it.
"""
import argparse
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = 'AstralChain.app'
BUNDLE_ID = 'io.github.astralchainrecomp.game'
STATE = ('pipeline-cache.bin', 'pipeline-keys.bin', 'shader-answers.bin', 'shader-programs.bin', 'shader-prepared.bin',
         'seed-answers.bin', 'seed-programs.bin')
ENTITLEMENTS = ROOT / 'runtime' / 'platform' / 'ios.entitlements'
PLATFORMS = {'ios-sim': ('iPhoneSimulator', 'iphonesimulator'), 'ios': ('iPhoneOS', 'iphoneos')}


def clone(src, dst):
    """dst as an APFS clone of src (cp -c), a copy where cloning is not possible."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        shutil.rmtree(dst) if dst.is_dir() and not dst.is_symlink() else dst.unlink()
    if subprocess.run(['cp', '-c', '-R', str(src), str(dst)], capture_output=True).returncode:
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)


def sdk_version(sdk):
    return subprocess.run(['xcrun', '--sdk', sdk, '--show-sdk-version'], capture_output=True, text=True,
                          check=True).stdout.strip()


def info_plist(target, version, bundle_id):
    platform, sdk = PLATFORMS[target]
    return {
        'CFBundleDevelopmentRegion': 'en',
        'CFBundleDisplayName': 'Astral Chain',
        'CFBundleExecutable': 'astralchain',
        'CFBundleIdentifier': bundle_id,
        'CFBundleInfoDictionaryVersion': '6.0',
        'CFBundleName': 'Astral Chain',
        'CFBundlePackageType': 'APPL',
        'CFBundleShortVersionString': version,
        'CFBundleVersion': version,
        'CFBundleSupportedPlatforms': [platform],
        'DTPlatformName': sdk,
        'DTSDKName': f'{sdk}{sdk_version(sdk)}',
        'MinimumOSVersion': '17.0',
        'LSRequiresIPhoneOS': True,
        'UIDeviceFamily': [1, 2],
        'UIRequiredDeviceCapabilities': ['arm64', 'metal'],
        'UISupportedInterfaceOrientations': ['UIInterfaceOrientationLandscapeLeft',
                                             'UIInterfaceOrientationLandscapeRight'],
        'UISupportedInterfaceOrientations~ipad': ['UIInterfaceOrientationLandscapeLeft',
                                                  'UIInterfaceOrientationLandscapeRight'],
        'UIRequiresFullScreen': True,
        'UIStatusBarHidden': True,
        'UILaunchScreen': {'UIColorName': '', 'UIImageRespectsSafeAreaInsets': False},
        # Documents (the data root, platform/ios.c) in the Files app: settings, logs, saves, screenshots
        'UIFileSharingEnabled': True,
        'LSSupportsOpeningDocumentsInPlace': True,
        'GCSupportsControllerUserInteraction': True,
        'GCSupportedGameControllers': [{'ProfileName': 'ExtendedGamepad'}],
        'UIApplicationSupportsIndirectInputEvents': True,
    }


def entitlements(profile, build):
    """An entitlements file for a device signature: what the provisioning profile grants (application and team
    identifiers, get-task-allow) and the memory entitlements, which it must grant too."""
    der = subprocess.run(['security', 'cms', '-D', '-i', str(profile)], capture_output=True, check=True).stdout
    granted = plistlib.loads(der)['Entitlements']
    with open(ENTITLEMENTS, 'rb') as f:
        wanted = plistlib.load(f)
    missing = [k for k in wanted if not granted.get(k)]
    if missing:
        print(f'package_ios: {profile.name} does not grant {", ".join(missing)}: left out', file=sys.stderr)
    keep = {k: v for k, v in granted.items() if k in ('application-identifier', 'com.apple.developer.team-identifier',
                                                       'get-task-allow')}
    keep.update({k: v for k, v in wanted.items() if granted.get(k)})
    path = build / 'entitlements.plist'
    with open(path, 'wb') as f:
        plistlib.dump(keep, f)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--target', choices=list(PLATFORMS), default='ios-sim')
    ap.add_argument('--version', default='v101')
    ap.add_argument('--build', type=Path, help='the iOS build (default build/<target>-<version>)')
    ap.add_argument('--state', type=Path, help='desktop build with the prepared shader state (default build/<version>)')
    ap.add_argument('--extracted', type=Path, help='extracted game files (default build/extracted/<version>)')
    ap.add_argument('--out', type=Path, help=f'the app (default <build>/{APP})')
    ap.add_argument('--no-romfs', action='store_true', help='leave romfs.bin out (copy it into Documents/romfs later)')
    ap.add_argument('--link-host', action='store_true',
                    help='Simulator only: leave the RomFS out of the app; --install links the Mac\'s into Documents (a '
                         '100 MB app, for a Simulator on a disk without room for the RomFS)')
    ap.add_argument('--install', metavar='UDID',
                    help='Simulator only: install the app on this booted Simulator device and link the Mac\'s '
                         'translator (and with --link-host the RomFS) into its Documents')
    ap.add_argument('--sign', help='codesign identity (default: ad hoc, which only the Simulator runs)')
    ap.add_argument('--profile', type=Path, help='provisioning profile (.mobileprovision) for --sign on a device')
    ap.add_argument('--bundle-id', default=BUNDLE_ID,
                    help=f'the app\'s identifier (default {BUNDLE_ID}); a device needs the one of --profile')
    a = ap.parse_args()
    if (a.link_host or a.install) and a.target != 'ios-sim':
        sys.exit('package_ios: --link-host and --install are for the Simulator only')
    build = (a.build or ROOT / 'build' / f'{a.target}-{a.version}').resolve()
    state = (a.state or ROOT / 'build' / a.version).resolve()
    extracted = (a.extracted or ROOT / 'build' / 'extracted' / a.version).resolve()
    app = (a.out or build / APP).resolve()
    exe = build / 'astralchain'
    need = [exe, build / 'romfs-index.bin', extracted / 'exefs'] + ([] if a.no_romfs else [extracted / 'romfs'])
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        sys.exit('package_ios: missing: ' + ', '.join(missing))

    if app.exists():
        shutil.rmtree(app)
    game = app / 'game'
    game.mkdir(parents=True)
    shutil.copy2(exe, app / 'astralchain')
    version = (ROOT / 'VERSION').read_text().strip()
    with open(app / 'Info.plist', 'wb') as f:
        plistlib.dump(info_plist(a.target, version, a.bundle_id), f)
    (app / 'PkgInfo').write_text('APPL????')

    shutil.copy2(build / 'romfs-index.bin', game / 'romfs-index.bin')
    for name in ('lang', 'romfs-patches', 'romfs-patches-xbox', 'romfs-patches-playstation'):
        src = build / name if (build / name).is_dir() else state / name
        if src.is_dir():
            clone(src, game / name)
    clone(extracted / 'exefs', game / 'exefs')
    if not a.no_romfs:
        print(f'package_ios: RomFS {(extracted / "romfs" / "romfs.bin").stat().st_size / 2**30:.1f} GiB')
        if not a.link_host:
            clone(extracted / 'romfs', game / 'romfs')
    for name in STATE:
        if (state / name).is_file():
            shutil.copy2(state / name, game / name)
    if (state / 'shader-cache').is_dir():
        clone(state / 'shader-cache', game / 'shader-cache')
    xlate = ROOT / 'build' / 'xlate' / 'ac_xlate'
    if xlate.with_suffix('.id').is_file():   # the cache keys name the translator, also where none runs (gfx_shader.c)
        shutil.copy2(xlate.with_suffix('.id'), game / 'ac_xlate.id')
    # The Simulator starts the translator where it is on the Mac (--install links it into Documents): a Simulator app
    # cannot start a copy inside itself (EACCES).
    if a.target == 'ios-sim' and not xlate.is_file():
        print('package_ios: no build/xlate/ac_xlate (tools/build_xlate.py): new shaders cannot be translated')

    if a.profile:
        shutil.copy2(a.profile, app / 'embedded.mobileprovision')
    ident = a.sign or '-'
    cmd = ['codesign', '--force', '--sign', ident, '--timestamp=none']
    if a.target == 'ios':
        # The memory entitlements; a sideloading tool re-signs with them where the signer's team may carry them. The
        # Simulator takes none: its apps are Mac processes, which the Mac refuses to start with an ad hoc signature
        # claiming restricted entitlements ("Security policy issue"), and it enforces no iOS memory limit.
        cmd += ['--entitlements', str(entitlements(a.profile, build) if a.profile else ENTITLEMENTS)]
        if ident == '-':
            print('package_ios: ad hoc signature: install with a sideloading tool that re-signs (docs/ios.md)')
    subprocess.run(cmd + [str(app)], check=True)
    size = sum(f.stat().st_size for f in app.rglob('*') if f.is_file())
    print(f'package_ios: {app}: {size / 2**30:.2f} GiB')
    if a.install:
        install(a.install, app, extracted / 'romfs' if a.link_host else None, a.bundle_id)


def install(udid, app, romfs, bundle_id):
    """Install on a booted Simulator device; link the Mac's translator, and romfs when given, into the app's
    Documents (the data root, platform/ios.c), which keeps links it did not make."""
    subprocess.run(['xcrun', 'simctl', 'install', udid, str(app)], check=True)
    data = subprocess.run(['xcrun', 'simctl', 'get_app_container', udid, bundle_id, 'data'], capture_output=True,
                          text=True, check=True).stdout.strip()
    docs = Path(data) / 'Documents'
    docs.mkdir(exist_ok=True)
    links = {'ac_xlate': ROOT / 'build' / 'xlate' / 'ac_xlate'}
    if romfs:
        links['romfs'] = romfs
    for name, target in links.items():
        if target.exists():
            (docs / name).unlink(missing_ok=True)
            (docs / name).symlink_to(target.resolve())
    print(f'package_ios: installed on {udid}; {docs}: links to {", ".join(links)}')


if __name__ == '__main__':
    main()
