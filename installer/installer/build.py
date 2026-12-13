"""Đóng gói (chạy trên Windows trong GitHub Actions, hoặc thử trên máy khác với --skip-runtime).

Tạo:
  build/app/            mã app + VERSION + manifest.json
  build/runtime/        Python nhúng + thư viện (Playwright)       (bỏ qua nếu --skip-runtime)
  build/launcher.py     launcher
  dist/app-update.zip   gói cập nhật cho các máy đã cài
  dist/app-update.zip.sha256
Sau đó Inno Setup đóng build/ thành dist/AgiosBot-Setup.exe.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
BUILD, DIST = ROOT / "build", ROOT / "dist"
PY_VERSION = "3.12.8"
PY_TAG = "312"
EMBED_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"


def runtime_version() -> int:
    m = re.search(r"^RUNTIME_VERSION\s*=\s*(\d+)", (ROOT / "launcher" / "launcher.py").read_text(encoding="utf-8"), re.M)
    return int(m.group(1))


def build_app(version: str):
    dst = BUILD / "app"
    shutil.copytree(ROOT / "app", dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".boot_ok", ".pending"))
    (dst / "VERSION").write_text(version, encoding="utf-8")
    (dst / "manifest.json").write_text(json.dumps({"version": version, "min_runtime": runtime_version()}), encoding="utf-8")
    DIST.mkdir(exist_ok=True)
    zp = DIST / "app-update.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(dst.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(dst).as_posix())
    digest = hashlib.sha256(zp.read_bytes()).hexdigest()
    (DIST / "app-update.zip.sha256").write_text(f"{digest}  app-update.zip\n", encoding="utf-8")
    print(f"app-update.zip {zp.stat().st_size // 1024} KB, sha256 {digest[:12]}...")


def build_runtime():
    rt = BUILD / "runtime"
    tmp = BUILD / "embed.zip"
    print("Tải Python nhúng", EMBED_URL)
    urllib.request.urlretrieve(EMBED_URL, tmp)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(rt)
    tmp.unlink()
    (rt / f"python{PY_TAG}._pth").write_text(f"python{PY_TAG}.zip\n.\nLib\\site-packages\nimport site\n", encoding="utf-8")
    site = rt / "Lib" / "site-packages"
    site.mkdir(parents=True)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--no-cache-dir", "--only-binary=:all:",
                           "--target", str(site), "-r", str(ROOT / "requirements.txt")])
    print("runtime xong")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", required=True, help="ví dụ v1.0.0 hoặc 1.0.0")
    ap.add_argument("--skip-runtime", action="store_true")
    a = ap.parse_args()
    version = a.version.lstrip("vV")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit(f"Phiên bản phải dạng 1.2.3, nhận được: {a.version}")
    shutil.rmtree(BUILD, ignore_errors=True)
    shutil.rmtree(DIST, ignore_errors=True)
    BUILD.mkdir()
    build_app(version)
    shutil.copy(ROOT / "launcher" / "launcher.py", BUILD / "launcher.py")
    if not a.skip_runtime:
        build_runtime()
    print("Build xong, phiên bản", version)


if __name__ == "__main__":
    main()
