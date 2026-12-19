"""Bundle SMB dependencies for Linux and create a Decky install ZIP (run after frontend build)."""
import argparse
from contextlib import ExitStack
import json
import shutil
import pathlib
import subprocess
import sys
import tempfile
import zipfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-version", action="append", help="Target CPython version; repeat for multiple runtimes (default: 3.11 and 3.14)")
    args = parser.parse_args()
    root = pathlib.Path(__file__).resolve().parents[1]
    if not (root / "dist/index.js").exists():
        raise SystemExit("Build the frontend first: pnpm run build:js")
    versions = tuple(dict.fromkeys(args.python_version or ("3.11", "3.14")))
    if any(version not in ("3.11", "3.14") for version in versions):
        raise SystemExit("Supported Python targets: 3.11, 3.14")
    # Never reuse an old cp311-only cache for the Python 3.14 runtime.
    with ExitStack() as stack:
        vendor = root / "py_modules/smb_download_vendor"
        if not vendor_matches(vendor, versions):
            directory = pathlib.Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="smb-download-deps-")))
            vendor = directory / "smb_download_vendor"
            bundle_vendor(root, vendor, directory, versions)
        validate_vendor(vendor, versions)
        package_plugin(root, vendor)


def vendor_matches(vendor, versions):
    manifest = vendor / "bundled-wheels.txt"
    if not manifest.is_file():
        return False
    lines = manifest.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "Decky Python: " + ", ".join(versions):
        return False
    return all((vendor / ("_cffi_backend.cpython-" + version.replace(".", "") + "-x86_64-linux-gnu.so")).is_file() for version in versions)


def validate_vendor(vendor, versions):
    if not vendor_matches(vendor, versions):
        raise RuntimeError("Dependency bundle is missing a target Python CFFI extension")
    for name in ("smbclient/__init__.py", "smbprotocol/__init__.py", "cffi/__init__.py", "cryptography/__init__.py", "spnego/__init__.py", "pycparser/__init__.py"):
        if not (vendor / name).is_file():
            raise RuntimeError("Missing dependency: " + name)
    if not list((vendor / "cryptography").rglob("*.abi3.so")):
        raise RuntimeError("Missing Linux stable-ABI cryptography extension")


def package_plugin(root, vendor):
    output = root / "artifacts"
    output.mkdir(exist_ok=True)
    package = output / "SMB-Download.zip"
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in ("main.py", "plugin.json", "package.json"):
            archive.write(root / name, "SMB-Download/" + name)
        for name in ("smb_download_service.py", "smb_download_plugin.py", "smb_download_dependencies.py", "smb_download_power.py"):
            archive.write(root / "py_modules" / name, "SMB-Download/py_modules/" + name)
        stdlib = root / "py_modules/smb_download_stdlib"
        required_stdlib = ("logging/config.py", "socketserver.py", "configparser.py", "LICENSE")
        for name in required_stdlib:
            if not (stdlib / name).is_file():
                raise SystemExit("Missing frozen-runtime stdlib fallback: " + name)
            archive.write(stdlib / name, "SMB-Download/py_modules/smb_download_stdlib/" + name)
        for path in vendor.rglob("*"):
            # Windows-host pip may have fetched Windows-only pyspnego dependencies.
            # They are never used on SteamOS and don't belong in the Linux ZIP.
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc" and not any(part.startswith("sspilib") for part in path.relative_to(vendor).parts):
                archive.write(path, "SMB-Download/py_modules/smb_download_vendor/" + path.relative_to(vendor).as_posix())
        archive.write(root / "dist/index.js", "SMB-Download/dist/index.js")
    version = json.loads((root / "package.json").read_text(encoding="utf-8"))["version"]
    release = output / ("SMB-Download-" + version + ".zip")
    shutil.copyfile(package, release)
    print(release)


def bundle_vendor(root, vendor, directory, versions):
    vendor.mkdir()
    wheel_names = set()
    for version in versions:
        wheels_dir = directory / ("cp" + version.replace(".", ""))
        wheels_dir.mkdir()
        subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps",
                        "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64",
                        "--python-version", version, "--implementation", "cp",
                        "--abi", "cp" + version.replace(".", ""), "--abi", "abi3", "--abi", "none",
                        "--dest", str(wheels_dir), "-r", str(root / "requirements-smb-download.txt")], check=True)
        for wheel in sorted(wheels_dir.glob("*.whl")):
            wheel_names.add(wheel.name)
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    target = vendor / name
                    if target.is_file() and ".dist-info/" not in name and target.read_bytes() != archive.read(name):
                        raise RuntimeError("Incompatible shared Python files across runtime wheels: " + name)
                archive.extractall(vendor)
    (vendor / "bundled-wheels.txt").write_text(
        "Decky Python: " + ", ".join(versions) + "\n" + "\n".join(sorted(wheel_names)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
