"""Cửa sổ trình duyệt THƯỜNG, cố định cho từng bot (dùng chung hồ sơ với lúc app chạy) để người dùng cài tiện ích và tự đăng nhập Garena."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import store

EXT = "iboaocilcmfnghpcjbejkcgibgcohped"      # tiện ích BOT FCO - Tự điền sso_key
EXT_URL = "https://chromewebstore.google.com/detail/" + EXT
_lock = threading.RLock()
_open = {}                                    # idx -> Popen


def find_browser(first: str) -> str:
    rel = {"msedge": r"Microsoft\Edge\Application\msedge.exe", "chrome": r"Google\Chrome\Application\chrome.exe"}
    for k in [first] + [x for x in ("msedge", "chrome") if x != first]:
        for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            p = Path(os.environ.get(env, "")) / rel.get(k, "?")
            if os.environ.get(env) and p.is_file():
                return str(p)
    return ""


def has_ext(idx: int) -> bool:
    return (store.profile_dir(idx) / "Default" / "Extensions" / EXT).is_dir()


def is_open(idx: int) -> bool:
    p = _open.get(idx)
    return bool(p and p.poll() is None)


def show(idx: int, cfg: dict):
    with _lock:
        exe = find_browser(cfg.get("browser", "msedge"))
        if not exe:
            raise RuntimeError("Không tìm thấy Edge hoặc Chrome trên máy.")
        urls = [cfg["base_url"]] if has_ext(idx) else [cfg["base_url"], EXT_URL]
        p = subprocess.Popen([exe, f"--user-data-dir={store.profile_dir(idx)}", "--no-first-run", "--no-default-browser-check", "--disable-background-mode"] + urls)
        if not is_open(idx):      # đã mở sẵn thì lệnh này chỉ thêm tab, giữ tiến trình cũ
            _open[idx] = p


def close(idx: int):
    """Đóng nhẹ nhàng để trình duyệt kịp lưu phiên; quá 10 giây mới buộc đóng."""
    with _lock:
        p = _open.pop(idx, None)
        if not p or p.poll() is not None:
            return
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(p.pid)], capture_output=True, creationflags=0x08000000)
        else:
            p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=0x08000000)
            else:
                p.kill()
        time.sleep(1)
