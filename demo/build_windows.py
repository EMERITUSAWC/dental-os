"""Packs the demo for a Windows computer with nothing installed: Python, the libraries and Dental OS in one zip.

    python demo/build_windows.py --out dist

Python comes from NuGet, where the Python project publishes it, and is checked against the hash below. The libraries are the Windows
builds from PyPI. Nothing here runs a Windows program."""
import argparse
import base64
import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = "3.13.17"
PYTHON_URL = f"https://api.nuget.org/v3-flatcontainer/python/{PYTHON}/python.{PYTHON}.nupkg"
PYTHON_SHA512 = "DmZ5KLtPGVc8bNiPZRM7LgeyQ6XHFvM1tWqma7nsb4IyglbSLDop4joCdqxcam14YhH+q1JIkK0eVmKRlsaynA=="
# requirements.txt without gunicorn, which is not for Windows, and the two extras Windows needs.
LIBRARIES = ["Flask>=3.0", "cryptography>=42", "tzdata", "colorama"]
FOLDER = "Dental OS Demo"
NOT_NEEDED = ("Lib/ensurepip/", "Lib/idlelib/", "Lib/lib2to3/", "Lib/pydoc_data/", "Lib/site-packages/", "Lib/tkinter/", "Lib/turtledemo/",
              "Lib/venv/", "Lib/test/", "libs/", "include/", "pythonw.exe")


def python_files(work):
    package = work / "python.nupkg"
    with urllib.request.urlopen(PYTHON_URL, timeout=120) as r:
        package.write_bytes(r.read())
    got = base64.b64encode(hashlib.sha512(package.read_bytes()).digest()).decode()
    if got != PYTHON_SHA512:
        raise SystemExit("The Python download does not match its known hash. Nothing was made.")
    out = work / "python"
    with zipfile.ZipFile(package) as z:
        for info in z.infolist():
            if not info.filename.startswith("tools/") or info.is_dir():
                continue
            name = info.filename[len("tools/"):]
            if name.startswith(NOT_NEEDED):
                continue
            target = (out / name).resolve()
            if out.resolve() not in target.parents:
                raise SystemExit("Unexpected path in the Python package.")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(info))
    return out


def libraries(work):
    out = work / "libraries"
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--target", str(out), "--platform", "win_amd64", "--python-version", "3.13",
                    "--implementation", "cp", "--only-binary", ":all:", "--no-compile", "--disable-pip-version-check", *LIBRARIES], check=True)
    if (out / "bin").exists():
        shutil.rmtree(out / "bin")
    return out


def build(out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    version = {}
    exec((ROOT / "dental_os" / "version.py").read_text(encoding="utf-8"), version)
    target = out_dir / f"Dental-OS-Demo-{version['VERSION']}-Windows.zip"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        parts = [(python_files(work), "python"), (libraries(work), "libraries"), (ROOT / "dental_os", "app/dental_os")]
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for name in ("Start Demo.bat", "READ-ME-FIRST.txt"):                                # Windows line ends
                text = (ROOT / "demo" / name).read_text(encoding="ascii").replace("\r\n", "\n").replace("\n", "\r\n")
                z.writestr(f"{FOLDER}/{name}", text)
            z.write(ROOT / "demo" / "start_demo.py", f"{FOLDER}/app/demo/start_demo.py")
            for base, into in parts:
                for path in sorted(base.rglob("*")):
                    if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                        z.write(path, f"{FOLDER}/{into}/{path.relative_to(base).as_posix()}")
    return target


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="dist", type=Path)
    made = build(ap.parse_args().out)
    print(f"{made} ({made.stat().st_size / 1e6:.1f} MB)")
