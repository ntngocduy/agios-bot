"""Cập nhật app từ GitHub Releases mà không cần cài lại.

Quy trình: kiểm tra bản mới nhất -> tải app-update.zip + file .sha256 -> kiểm tra mã băm
-> giải nén vào thư mục `app.new` cạnh thư mục `app`. Lần khởi động sau, launcher.py sẽ
đổi `app.new` thành `app` (giữ bản cũ ở `app.old` để quay lại nếu bản mới lỗi).
Dữ liệu người dùng nằm ở thư mục khác nên không bị ảnh hưởng.
"""
import hashlib
import json
import shutil
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ASSET_ZIP = "app-update.zip"
ASSET_SHA = "app-update.zip.sha256"
ASSET_SETUP = "AgiosBot-Setup.exe"


def current_version() -> str:
    try:
        return (APP_DIR / "VERSION").read_text(encoding="utf-8").strip()
    except Exception:
        return "0.0.0"


def parse(v: str):
    out = []
    for p in v.strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out + [0] * (3 - len(out)))


class _KeepAuthSameHost(urllib.request.HTTPRedirectHandler):
    """Bỏ header Authorization khi bị chuyển sang máy chủ khác (tránh S3 từ chối)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            from urllib.parse import urlparse
            if urlparse(newurl).netloc != urlparse(req.full_url).netloc:
                new.headers.pop("Authorization", None)
        return new


def _open(url, token="", accept="application/vnd.github+json", timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "AgiosBot-Updater", "Accept": accept})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    return urllib.request.build_opener(_KeepAuthSameHost()).open(req, timeout=timeout)


def _get_json(url, token=""):
    with _open(url, token) as r:
        return json.loads(r.read().decode("utf-8"))


def _download(asset, token, dest: Path, max_bytes=300 * 1024 * 1024):
    # kho riêng tư cần tải qua địa chỉ API; kho công khai tải thẳng
    if token:
        url, accept = asset["url"], "application/octet-stream"
    else:
        url, accept = asset["browser_download_url"], "application/octet-stream"
    size = 0
    with _open(url, token, accept, timeout=120) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise RuntimeError("file cập nhật quá lớn")
            f.write(chunk)


def check(settings: dict) -> dict:
    cur = current_version()
    res = {"current": cur, "available": False, "latest": cur, "notes": "", "error": ""}
    repo = settings.get("update_repo", "").strip()
    if not repo or "/" not in repo:
        res["error"] = "Chưa nhập kho GitHub (chu-so-huu/ten-kho) ở tab Cài đặt."
        return res
    api = settings.get("update_api_base", "https://api.github.com").rstrip("/")
    try:
        rel = _get_json(f"{api}/repos/{repo}/releases/latest", settings.get("github_token", ""))
    except urllib.error.HTTPError as e:
        res["error"] = (
            "Không tìm thấy kho/bản phát hành (kho riêng tư cần nhập GitHub token)."
            if e.code == 404 else f"GitHub trả lỗi {e.code}."
        )
        return res
    except Exception as e:  # noqa
        res["error"] = f"Không kết nối được GitHub: {str(e)[:100]}"
        return res
    latest = str(rel.get("tag_name", "")).lstrip("vV")
    res["latest"] = latest
    res["notes"] = (rel.get("body") or "")[:1500]
    assets = {a["name"]: a for a in rel.get("assets", [])}
    res["has_update_asset"] = ASSET_ZIP in assets and ASSET_SHA in assets
    res["setup_url"] = assets.get(ASSET_SETUP, {}).get("browser_download_url", "")
    res["assets"] = {k: assets[k] for k in (ASSET_ZIP, ASSET_SHA) if k in assets}
    res["available"] = parse(latest) > parse(cur)
    if res["available"] and not res["has_update_asset"]:
        res["error"] = "Bản mới chưa có file cập nhật (app-update.zip)."
    return res


def stage(info: dict, settings: dict, runtime_version: int) -> dict:
    """Tải và giải nén bản mới vào `app.new`. Chưa thay bản đang chạy."""
    if not info.get("available") or not info.get("assets"):
        return {"ok": False, "error": "Không có bản mới để cập nhật."}
    token = settings.get("github_token", "")
    tmp = APP_DIR.parent / "update_tmp"
    new_dir = APP_DIR.parent / (APP_DIR.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        zpath, spath = tmp / ASSET_ZIP, tmp / ASSET_SHA
        _download(info["assets"][ASSET_ZIP], token, zpath)
        _download(info["assets"][ASSET_SHA], token, spath, max_bytes=4096)
        expected = spath.read_text(encoding="utf-8").split()[0].lower()
        h = hashlib.sha256()
        with open(zpath, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != expected:
            return {"ok": False, "error": "Mã kiểm tra (sha256) không khớp, đã hủy cập nhật."}

        shutil.rmtree(new_dir, ignore_errors=True)
        new_dir.mkdir(parents=True)
        root = new_dir.resolve()
        with zipfile.ZipFile(zpath) as z:
            for member in z.namelist():
                target = (new_dir / member).resolve()
                if root not in target.parents and target != root:
                    raise RuntimeError("file nén không an toàn")
            z.extractall(new_dir)
        for must in ("main.py", "VERSION", "manifest.json"):
            if not (new_dir / must).exists():
                raise RuntimeError(f"bản cập nhật thiếu {must}")
        manifest = json.loads((new_dir / "manifest.json").read_text(encoding="utf-8"))
        need = int(manifest.get("min_runtime", 1))
        if need > runtime_version:
            shutil.rmtree(new_dir, ignore_errors=True)
            return {"ok": False, "need_setup": True,
                    "error": "Bản này cần cài lại bằng file AgiosBot-Setup.exe mới (có thành phần mới).",
                    "setup_url": info.get("setup_url", "")}
        return {"ok": True, "version": (new_dir / "VERSION").read_text(encoding="utf-8").strip()}
    except Exception as e:  # noqa
        shutil.rmtree(new_dir, ignore_errors=True)
        return {"ok": False, "error": f"Cập nhật lỗi: {str(e)[:150]}"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
