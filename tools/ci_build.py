"""The x86 releases, built without game files: what .github/workflows/x86-builds.yml runs.

    python tools/ci_build.py windows [--out build/ci]     # Astral-Chain-Setup-windows-x64.zip (tools/make_release.py)
    python tools/ci_build.py linux [--out build/ci]       # Astral-Chain-Setup-x86_64.AppImage (tools/make_release_linux.py)

Each runs the release script itself, so what CI uploads is the release a player downloads: the setup, a toolchain and
the runtime library, never game code; the player's machine builds the game from their own files. The release needs no
lifted game (runtime/host.h, build_game.py --make-runtime-lib). It ships an empty data/shader-answers.bin, as CI has
no recorded shader variants (tools/make_release.py --shader-answers): the setup prepares each shader's default
variant only. Windows first builds what tools/make_release.py copies: hactool (toolchain/hactool) and the shader
translator (build/xlate). <out>/dist/ then holds the zip or the AppImage with SHA256SUMS. A failed step is reported and
the build stops there; the exit code is 1 if any step failed.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def group(title):
    """A collapsible log section on GitHub Actions; a plain heading elsewhere."""
    if os.environ.get('GITHUB_ACTIONS'):
        print(f'::endgroup::\n::group::{title}', flush=True)
    else:
        print(f'\n==== {title}', flush=True)


class Steps:
    """Runs named commands in order, stops at the first failure and reports them all at the end."""

    def __init__(self):
        self.results = []

    def run(self, name, cmd):
        if self.results and not self.results[-1][1]:
            return False
        group(name)
        t0 = time.time()
        ok = subprocess.run([str(c) for c in cmd], cwd=ROOT).returncode == 0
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
        return 0 if self.results and all(ok for _, ok, _ in self.results) else 1


def sums(dist):
    """SHA256SUMS over what dist/ holds."""
    lines = [f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}'
             for p in sorted(dist.iterdir()) if p.is_file() and p.name != 'SHA256SUMS']
    (dist / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print('\n'.join(lines))


def windows(out, dist):
    py = sys.executable
    steps = Steps()
    steps.run('hactool (MSYS2 UCRT64 gcc)', [py, ROOT / 'tools' / 'build_hactool.py'])
    steps.run('shader translator (NativeAOT win-x64)', [py, ROOT / 'tools' / 'build_xlate.py'])
    steps.run('release folder and zip (tools/make_release.py)',
              [py, ROOT / 'tools' / 'make_release.py', '--out', out / 'Astral Chain-Setup',
               '--zip', dist / 'Astral-Chain-Setup-windows-x64.zip'])
    return steps


def linux(out, dist):
    steps = Steps()
    steps.run('release folder and AppImage (tools/make_release_linux.py)',
              [sys.executable, ROOT / 'tools' / 'make_release_linux.py', '--out', out / 'Astral-Chain-Setup-linux',
               '--appimage', dist / 'Astral-Chain-Setup-x86_64.AppImage'])
    return steps


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('target', choices=('windows', 'linux'))
    ap.add_argument('--out', type=Path, default=ROOT / 'build' / 'ci', help='work folder (default build/ci)')
    args = ap.parse_args()
    if (args.target == 'windows') != (os.name == 'nt') or (args.target == 'linux') != sys.platform.startswith('linux'):
        ap.error(f'{args.target} builds run on {args.target} only')
    out = args.out.resolve()
    dist = out / 'dist'
    dist.mkdir(parents=True, exist_ok=True)
    for p in dist.iterdir():
        p.unlink()
    steps = windows(out, dist) if args.target == 'windows' else linux(out, dist)
    if all(ok for _, ok, _ in steps.results):
        sums(dist)
    return steps.finish()


if __name__ == '__main__':
    sys.exit(main())
