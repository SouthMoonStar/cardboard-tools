# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the Windows wheel from the two included, unmodified source archives."""
import argparse
import base64
import csv
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
PINS = {
    "geos-3.14.1.tar.bz2": "3c20919cda9a505db07b5216baa980bacdaa0702da715b43f176fb07eff7e716",
    "shapely-2.2.0.tar.gz": "e8865e553d874a1ec4a032057ea81fca9def37b188cd8fb550af3b3480b3f88c",
}
VERSION = "2.2.0+cardboard.1"
WHEEL = f"shapely-{VERSION}-cp313-cp313-win_amd64.whl"


def run(*args, cwd=None):
    subprocess.run([str(arg) for arg in args], check=True, cwd=cwd)


def write_wheel(built, output):
    # Preserve the wheel's import-name fixups. Replace the auto-generated
    # absolute build paths in DELVEWHEEL and regenerate the complete RECORD.
    with zipfile.ZipFile(built) as src:
        files = {p: src.read(p) for p in src.namelist() if not p.endswith("/")}
    dlls = sorted(Path(p).name.lower() for p in files if p.lower().endswith(".dll"))
    if len(dlls) != 2 or not any(p.startswith('geos-') for p in dlls) or not any(
            p.startswith('geos_c-') for p in dlls):
        raise RuntimeError(f"Unexpected bundled DLLs: {dlls}")
    info = f"shapely-{VERSION}.dist-info/"
    files.pop(info + "RECORD")
    files[info + "DELVEWHEEL"] = (
        b"Version: 1.13.1\nRebuilt for Cardboard Tools. See third_party/rebuild.py.\n"
    )
    for path in sorted((HERE / "licenses").glob("*.txt")):
        files[info + "licenses/" + path.name] = path.read_bytes()
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as out:
        for name, data in sorted(files.items()):
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            out.writestr(name, data)
            writer.writerow([name, "sha256=" + digest, len(data)])
        writer.writerow([info + "RECORD", "", ""])
        out.writestr(info + "RECORD", record.getvalue().encode())
    print("Wheel:", output)
    print("Dynamic libraries:", dlls)


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("work", type=Path, help="A new scratch directory outside the add-on")
    arg.add_argument("--jobs", type=int, default=6)
    arg.add_argument("--reuse-geos", action="store_true", help="Use GEOS already built in this work directory")
    args = arg.parse_args()
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        arg.error("Use 64-bit CPython 3.13 on Windows.")
    if not shutil.which("cl"):
        arg.error("Start in an x64 Native Tools prompt for Visual Studio.")
    root = args.work.resolve()
    if HERE.parent == root or HERE.parent in root.parents:
        arg.error("Choose a work directory outside the add-on.")
    if not args.reuse_geos:
        root.mkdir(parents=True, exist_ok=False)
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["CMAKE_GENERATOR"] = "Ninja"
    os.environ["CC"] = "cl"
    os.environ["CXX"] = "cl"
    prefix = root / "prefix"
    shapely = root / "shapely-2.2.0"
    for filename, expected in PINS.items():
        src = HERE / "sources" / filename
        if hashlib.sha256(src.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Source checksum mismatch: {src}")
        if not args.reuse_geos or not filename.startswith("geos-"):
            with tarfile.open(src) as f:
                f.extractall(root, filter="data")
    if not args.reuse_geos:
        run("cmake", "-S", root / "geos-3.14.1", "-B", root / "obj", "-G", "Ninja",
            "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=ON",
            "-DCMAKE_PROJECT_INCLUDE=" + (HERE / "geos-msvc.cmake").as_posix(),
            "-DBUILD_TESTING=OFF", "-DBUILD_BENCHMARKS=OFF",
            "-DBUILD_DOCUMENTATION=OFF", "-DBUILD_DEVELOPER=OFF",
            "-DCMAKE_INSTALL_PREFIX=" + prefix.as_posix())
        run("cmake", "--build", root / "obj", "--parallel", max(args.jobs, 1))
        run("cmake", "--install", root / "obj")
    for lib in ("geos", "geos_c"):
        if not (prefix / "bin" / (lib + ".dll")).is_file():
            raise RuntimeError(f"Missing {lib} in {prefix / 'bin'}")
    # Distinguish this local build from the official PyPI wheel during upgrades.
    version_file = shapely / "_version.py"
    version_file.write_text(version_file.read_text(encoding="utf8").replace(
        '"2.2.0"', f'"{VERSION}"'), encoding="utf8")
    # Always use Shapely's numpy.get_include() fallback. numpy-config
    # splits Windows include directories at spaces even when quoted.
    meson = shapely / "meson.build"
    meson.write_text(meson.read_text(encoding="utf8").replace(
        "if numpy_version.version_compare('>=2.0')", "if false"), encoding="utf8")
    os.environ["CMAKE_PREFIX_PATH"] = str(prefix)
    run(sys.executable, "-m", "build", "--wheel", "--no-isolation",
        "--outdir", root / "raw", "-Csetup-args=-Dcmake_prefix_path=" + prefix.as_posix(),
        cwd=shapely)
    run(sys.executable, "-m", "delvewheel", "repair", "--add-path", prefix / "bin",
        "--exclude", "msvcp140*.dll;vcruntime140*.dll;concrt140.dll;vcomp140.dll",
        "-w", root / "fixed", root / "raw" / WHEEL, cwd=root)
    write_wheel(root / "fixed" / WHEEL, root / WHEEL)


if __name__ == "__main__":
    main()
