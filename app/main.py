"""Điểm vào của app (được launcher.py gọi). Mở máy chủ web cục bộ và trình duyệt."""
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import server
import store
import updater

INSTANCE = store.DATA / "instance.json"
APP_DIR = Path(__file__).resolve().parent
_restart = {"flag": False}


def _ping(port, token, timeout=1.5):
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ping", headers={"X-Token": token})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _existing_instance():
    try:
        d = json.loads(INSTANCE.read_text(encoding="utf-8"))
        if _ping(d["port"], d["token"]):
            return d
    except Exception:
        pass
    return None


def _open(port, token):
    url = f"http://127.0.0.1:{port}/?t={token}"
    try:
        webbrowser.open(url)
    except Exception:
        pass
    return url


def run(runtime_version=1, root=None, open_browser=True):
    root = Path(root) if root else APP_DIR.parent
    if os.environ.get("AGIOS_NO_BROWSER") == "1":
        open_browser = False

    # đang khởi động lại sau cập nhật: chờ bản cũ tắt hẳn
    if os.environ.get("AGIOS_RESTART") == "1":
        for _ in range(60):
            if not _existing_instance():
                break
            time.sleep(0.5)

    old = _existing_instance()
    if old:  # app đã mở rồi: chỉ mở lại trang
        if open_browser:
            _open(old["port"], old["token"])
        return 0

    srv = server.make_server()
    server.Ctx.token = secrets.token_urlsafe(24)
    server.Ctx.runtime_version = runtime_version
    server.Ctx.root = str(root)

    def restart():
        _restart["flag"] = True
        srv.shutdown()

    server.Ctx.restart_cb = restart
    INSTANCE.write_text(json.dumps({"port": server.Ctx.port, "token": server.Ctx.token, "pid": os.getpid()}), encoding="utf-8")

    # báo cho launcher biết bản này khởi động được
    try:
        (APP_DIR / ".boot_ok").write_text(updater.current_version(), encoding="utf-8")
        (APP_DIR / ".pending").unlink(missing_ok=True)
    except Exception:
        pass

    try:
        import jp
        jp.JP.start_supervisor()   # tự theo dõi quỹ JP khi có link sự kiện
    except Exception:
        pass
    if store.get_settings().get("auto_check_updates"):
        threading.Thread(target=_safe_check, daemon=True).start()
    if open_browser:
        _open(server.Ctx.port, server.Ctx.token)

    try:
        srv.serve_forever()
    finally:
        srv.server_close()
        try:
            INSTANCE.unlink()
        except Exception:
            pass
    if _restart["flag"]:
        _spawn_new(root)
    return 0


def _safe_check():
    try:
        time.sleep(2)
        server.check_update_bg()
    except Exception:
        pass


def _spawn_new(root):
    env = dict(os.environ, AGIOS_RESTART="1")
    launcher = Path(root) / "launcher.py"
    kw = {}
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, str(launcher)], cwd=str(root), env=env,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)
