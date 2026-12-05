"""Build checks for the x86 releases without game files: what .github/workflows/x86-builds.yml runs.

    python tools/ci_build.py windows [--out build/ci]     # Windows x64: llvm-mingw, deps, libacrt v3/v2, hactool, ac_xlate
    python tools/ci_build.py linux [--out build/ci]       # Linux x86_64: LLVM, sniper sysroot, the same four
    python tools/ci_build.py stub-gen DIR                 # only the placeholder generated/ folder (below)

Each platform builds what its release builds (tools/make_release.py, tools/make_release_linux.py) with the same pinned
downloads and the same functions, up to the point where the release needs the lifted game: the toolchain and deps,
then the runtime library at both CPU levels (build_game.py --make-runtime-lib), hactool and the shader translator.
Nothing is packed or uploaded; a failed step is reported and the next one still runs, and the exit code is 1 if any
step failed.

The runtime library compiles no generated C, but it includes generated/<version>/layout.h (MOD_COUNT,
MOD_MAIN_BASE) and patches.h (the patch sets of recomp/patches-v101.txt and the patch page). stub-gen writes both with
recomp/layout.py and recomp/patches.py from placeholder module sizes: main's base and the patch sets are the real
ones, the sizes (and so the patch page address) are made up. The library built here therefore checks that the runtime
compiles and archives, and is not a release's library.
"""
import argparse
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'recomp'))

VERSION = 'v101'
# Placeholder sizes: no NSO is read. main starts where every version's does (layout.FIRST_BASE); sdk goes in a slot of
# its own above it, as in a real layout.
STUB_MAIN_SIZE = 0x10000000
STUB_SDK_BASE = 0x7200000000
STUB_SDK_SIZE = 0x1000000
STUB_MARKER = 'CI placeholder (tools/ci_build.py stub-gen), no game data'


def stub_gen(dest):
    """layout.json, layout.h and patches.h for build_game.py --make-runtime-lib, from placeholder sizes."""
    import layout
    import patches
    dest = Path(dest)
    mods = [('main', layout.FIRST_BASE, STUB_MAIN_SIZE), ('sdk', STUB_SDK_BASE, STUB_SDK_SIZE)]
    layout.write(mods, dest, romfs_size=0, romfs_base=layout.base_of(VERSION))
    table = patches.load(ROOT / 'recomp' / f'patches-{VERSION}.txt', mods)
    (dest / 'patches.h').write_text(patches.header_text(table, STUB_MARKER), encoding='utf-8')
    print(f'stub-gen: {dest}: {len(mods)} modules, {len(table.sets)} patch sets, patch page {table.page:#x}')
    return dest


def group(title):
    """A collapsible log section on GitHub Actions; a plain heading elsewhere."""
    if os.environ.get('GITHUB_ACTIONS'):
        print(f'::endgroup::\n::group::{title}', flush=True)
    else:
        print(f'\n==== {title}', flush=True)


class Steps:
    """Runs named steps, keeps going after a failure and reports them all at the end."""

    def __init__(self):
        self.results = []

    def run(self, name, fn, *args):
        group(name)
        t0 = time.time()
        try:
            fn(*args)
            ok = True
        except SystemExit as e:
            ok = e.code in (0, None)
            if not ok:
                print(f'{name}: {e.code}', file=sys.stderr)
        except Exception:   # noqa: BLE001 - every failure is reported, the remaining steps still run
            traceback.print_exc()
            ok = False
        self.results.append((name, ok, time.time() - t0))
        return ok

    def finish(self):
        if os.environ.get('GITHUB_ACTIONS'):
            print('::endgroup::')
        print('\nsteps:')
        for name, ok, dt in self.results:
            print(f'  {"ok  " if ok else "FAIL"} {name} ({dt:.0f} s)')
        summary = os.environ.get('GITHUB_STEP_SUMMARY')
        if summary:
            with open(summary, 'a', encoding='utf-8') as f:
                f.write('| step | result | time |\n|---|---|---|\n')
                for name, ok, dt in self.results:
                    f.write(f'| {name} | {"✅" if ok else "❌"} | {dt:.0f} s |\n')
        return 0 if all(ok for _, ok, _ in self.results) else 1


def ui_catalogs():
    import ui_text_catalogs
    code = ui_text_catalogs.refresh(ROOT)
    if code:
        sys.exit(code)


def windows(out):
    import make_release as mr
    gen = out / 'stub-gen' / VERSION
    rel = out / 'release'   # the release folder's layout: llvm/, bin/ninja.exe, runtime/deps
    shutil.rmtree(rel, ignore_errors=True)
    rel.mkdir(parents=True)
    steps = Steps()
    if not (steps.run('text catalogs', ui_catalogs) and steps.run('stub generated/', stub_gen, gen)):
        return steps.finish()
    state = {}

    def toolchain():
        state['llvm'] = mr.build_llvm(rel)
        (rel / 'bin').mkdir(exist_ok=True)
        shutil.copy2(mr.unpack('ninja') / 'ninja.exe', rel / 'bin' / 'ninja.exe')
        mr.build_deps(rel)

    if not steps.run('toolchain and deps (llvm-mingw, SDL3, Opus, libvpx, Vulkan, VMA, zstd)', toolchain):
        return steps.finish()
    steps.run('runtime library v3 and v2 (llvm-mingw)', mr.runtime_lib, rel, state['llvm'], gen, out / 'rtlib')
    steps.run('hactool (MSYS2 UCRT64 gcc)', mr.run,
              [sys.executable, ROOT / 'tools' / 'build_hactool.py', '--src', out / 'hactool-src',
               '--out', out / 'hactool'])
    steps.run('shader translator (NativeAOT win-x64)', mr.run,
              [sys.executable, ROOT / 'tools' / 'build_xlate.py', '--out', out / 'xlate'])
    return steps.finish()


def linux(out):
    import make_release as mr
    import make_release_linux as mrl
    gen = out / 'stub-gen' / VERSION
    rel = out / 'release'
    shutil.rmtree(rel, ignore_errors=True)
    rel.mkdir(parents=True)
    steps = Steps()
    if not (steps.run('text catalogs', ui_catalogs) and steps.run('stub generated/', stub_gen, gen)):
        return steps.finish()
    state = {}

    def toolchain():
        state['llvm'] = mrl.build_llvm(rel)
        mrl.check_llvm_libs(rel)
        state['sysroot'] = mrl.full_sysroot()
        (rel / 'bin').mkdir(exist_ok=True)
        shutil.copy2(mr.unpack('ninja-linux') / 'ninja', rel / 'bin' / 'ninja')
        (rel / 'bin' / 'ninja').chmod(0o755)
        mrl.build_deps(rel, state['llvm'], state['sysroot'])

    if not steps.run(f'toolchain and deps (LLVM {mrl.LLVM_VERSION}, sniper {mrl.SNIPER}, zstd)', toolchain):
        return steps.finish()
    llvm, sysroot = state['llvm'], state['sysroot']
    steps.run('runtime library v3 and v2 (LLVM, sniper sysroot)', mrl.runtime_lib, rel, llvm, sysroot, gen,
              out / 'rtlib')
    steps.run('hactool (LLVM, sniper sysroot)', mr.run,
              [sys.executable, ROOT / 'tools' / 'build_hactool.py', '--src', out / 'hactool-src',
               '--out', out / 'hactool', '--cc', mrl.sysroot_cc(llvm, sysroot)])
    steps.run('shader translator (NativeAOT linux-x64, sniper sysroot)', mr.run,
              [sys.executable, ROOT / 'tools' / 'build_xlate.py', '--out', out / 'xlate', '--llvm', llvm,
               '--sysroot', sysroot])
    return steps.finish()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('target', choices=('windows', 'linux', 'stub-gen'))
    ap.add_argument('dir', nargs='?', type=Path, help='stub-gen: the folder to write')
    ap.add_argument('--out', type=Path, default=ROOT / 'build' / 'ci', help='work folder (default build/ci)')
    args = ap.parse_args()
    if args.target == 'stub-gen':
        if not args.dir:
            ap.error('stub-gen needs DIR')
        stub_gen(args.dir)
        return 0
    if (args.target == 'windows') != (os.name == 'nt') or (args.target == 'linux') != sys.platform.startswith('linux'):
        ap.error(f'{args.target} builds run on {args.target} only')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    return windows(out) if args.target == 'windows' else linux(out)


if __name__ == '__main__':
    sys.exit(main())
