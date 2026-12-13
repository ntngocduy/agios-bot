"""Launcher: phần RẤT ÍT thay đổi, nằm ngoài thư mục `app`.

Việc của nó:
  1. Nếu có bản cập nhật đã tải sẵn (`app.new`) thì đổi thành `app` (bản cũ giữ ở `app.old`).
  2. Nếu lần khởi động trước của bản mới thất bại thì tự quay về `app.old`.
  3. Chạy app/main.py.
Cài bằng Setup.exe một lần; sau đó cập nhật chỉ thay thư mục `app`.
"""
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

RUNTIME_VERSION = 1  # tăng khi runtime (Python/thư viện) đổi, buộc người dùng cài lại Setup.exe

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app"
NEW = ROOT / "app.new"
OLD = ROOT / "app.old"


def _data_dir():
    if os.environ.get("AGIOS_DATA"):
        p = Path(os.environ["AGIOS_DATA"])
    elif sys.platform == "win32":
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AgiosBot" / "data"
    else:
        p = Path.home() / ".agiosbot" / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


LOG = _data_dir() / "launcher.log"


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def alert(text):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, "Agios Bot", 0x10)
        except Exception:
            pass


def rollback(reason):
    if not OLD.exists():
        return False
    log(f"Quay lại bản cũ ({reason})")
    shutil.rmtree(APP, ignore_errors=True)
    os.rename(OLD, APP)
    return True


def swap_in_new():
    if not NEW.exists():
        return
    log("Đổi sang bản mới")
    shutil.rmtree(OLD, ignore_errors=True)
    if APP.exists():
        os.rename(APP, OLD)
    os.rename(NEW, APP)
    (APP / ".pending").write_text("1", encoding="utf-8")
    (APP / ".boot_ok").unlink(missing_ok=True)


def start():
    sys.path.insert(0, str(APP))
    for name in ("main", "server", "engine", "store", "updater", "secure"):
        sys.modules.pop(name, None)
    import main  # noqa
    return main.run(runtime_version=RUNTIME_VERSION, root=ROOT)


def boot():
    # lần trước đổi bản mà chưa khởi động xong => bản mới hỏng
    if (APP / ".pending").exists() and not (APP / ".boot_ok").exists():
        rollback("bản mới không khởi động được lần trước")
    swap_in_new()
    try:
        return start()
    except Exception:
        err = traceback.format_exc()
        log("Lỗi khi khởi động:\n" + err)
        if (APP / ".pending").exists() and rollback("lỗi khi khởi động bản mới"):
            try:
                return start()
            except Exception:
                log("Lỗi cả bản cũ:\n" + traceback.format_exc())
        alert("Không khởi động được app. Chi tiết trong file:\n" + str(LOG))
        return 1


if __name__ == "__main__":
    sys.exit(boot() or 0)
