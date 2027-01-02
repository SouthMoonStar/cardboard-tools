# SPDX-License-Identifier: GPL-3.0-or-later
"""Package the add-on and optionally check the installed ZIP in a temporary profile."""
import argparse
import base64
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
ADDON = ROOT / 'cardboard_tools'
OUT = ROOT / 'build'


def check_package(archive, wheel_path):
    required = [
        'LICENSE.txt', 'NOTICE.txt', 'blender_manifest.toml', '__init__.py', wheel_path,
        'third_party/BUILD.md', 'third_party/rebuild.py', 'third_party/geos-msvc.cmake',
        'third_party/build-requirements.txt', 'third_party/sources/geos-3.14.1.tar.bz2',
        'third_party/sources/shapely-2.2.0.tar.gz',
        'third_party/licenses/nlohmann-json-MIT.txt', 'third_party/licenses/GEOS-LGPL-2.1.txt',
        'third_party/licenses/Shapely-BSD-3-Clause.txt', 'third_party/licenses/Ryu-Boost-1.0.txt',
        'third_party/licenses/delvewheel-MIT.txt',
    ]
    required.extend(['surface/bake.cpp', 'surface/build.cmd', 'surface/cardboard_bake.dll'])
    stocks = 'BRICK COAL COCOA DENIM DIAMOND HONEY IVORY OAT PLAIN RECYCLED RIBBED SAGE WORN'.split()
    required.extend(f'surface/previews/{s}.png' for s in stocks)
    required.extend(f'surface/canvas/{s}.png' for s in stocks + ['CORE', 'EDGE'])
    with zipfile.ZipFile(archive) as package:
        if package.testzip() or not set(required).issubset(package.namelist()):
            raise ValueError('Corrupt package or missing license, source or build materials')
        if [p for p in package.namelist() if p.endswith('.whl')] != [wheel_path]:
            raise ValueError('Unexpected wheel list')
        data = package.read(wheel_path)
    with zipfile.ZipFile(io.BytesIO(data)) as wheel:
        dlls = sorted(Path(p).name.lower() for p in wheel.namelist() if p.lower().endswith('.dll'))
        if len(dlls) != 2 or not dlls[0].startswith('geos-') or not dlls[1].startswith('geos_c-'):
            raise ValueError(f'Check redistributed libraries: {dlls}')
        record = next(p for p in wheel.namelist() if p.endswith('.dist-info/RECORD'))
        entries = set()
        for name, digest, size in csv.reader(io.StringIO(wheel.read(record).decode())):
            entries.add(name)
            if name == record:
                continue
            body = wheel.read(name)
            actual = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode().rstrip('=')
            if digest != 'sha256=' + actual or int(size) != len(body):
                raise ValueError(f'Wheel file mismatch: {name}')
        if entries != {p for p in wheel.namelist() if not p.endswith('/')}:
            raise ValueError('Wheel RECORD does not cover the complete wheel')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--blender', default='blender', help='Path to the Blender 5.3 executable')
    ap.add_argument('--test', action='store_true', help='Install and run regression tests')
    args = ap.parse_args()
    blender = shutil.which(args.blender)
    if not blender:
        ap.error('Set --blender to the path of blender.exe')
    blender = str(Path(blender).resolve())
    spec = tomllib.loads((ADDON / 'blender_manifest.toml').read_text(encoding='utf-8'))
    wheel, = spec['wheels']
    OUT.mkdir(exist_ok=True)
    filename = f"{spec['id']}-{spec['version']}.zip"
    with tempfile.TemporaryDirectory(prefix='cardboard-test-') as tmp:
        folder = Path(tmp)
        (folder / 'results').mkdir()
        env = dict(os.environ, TMP=tmp, TEMP=tmp, BLENDER_USER_RESOURCES=tmp,
                   PYTHONDONTWRITEBYTECODE='1', CARDBOARD_ISOLATED_TEST='1')
        for name in ('config', 'extensions', 'scripts', 'datafiles'):
            env['BLENDER_USER_' + name.upper()] = str(folder / name)
        def run(*options):
            subprocess.run([blender, '-b', '--disable-autoexec', *map(str, options)],
                           cwd=tmp, env=env, check=True)
        cmd = ('--factory-startup', '--command', 'extension')
        package = folder / filename
        run(*cmd, 'build', '--source-dir', ADDON, '--output-dir', folder)
        run(*cmd, 'validate', package)
        check_package(package, wheel.removeprefix('./'))
        if args.test:
            run(*cmd, 'install-file', '--repo', 'user_default', '--enable', package)
            for test in ('contours', 'folds', 'faces', 'origins'):
                run('-noaudio', '--python-exit-code', '1', '--python', ROOT / 'tests' / (test + '.py'))
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        shutil.copyfile(package, OUT / filename)
        (OUT / 'SHA256SUMS.txt').write_text(f'{digest}  {filename}\n', encoding='ascii')
    print('Package:', OUT / filename)
    print('SHA-256:', digest)


if __name__ == '__main__':
    main()
