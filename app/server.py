"""Máy chủ web cục bộ (chỉ nghe ở 127.0.0.1) + API cho giao diện."""
import json
import mimetypes
import os
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import engine as eng
import notify
import store
import updater

WEB = Path(__file__).resolve().parent / "web"
BAD = ("lỗi", "thiếu", "dừng")


class RunManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.thread = None
        self.stop_flag = False
        self.running = False
        self.mode = ""
        self.current = ""
        self.total = 0
        self.done = 0
        self.live = {}
        self.lines = []
        self.t0 = 0.0
        self.queue = []
        self.active = set()
        self.base = 0  # số dòng đã bị cắt bỏ khỏi đầu danh sách

    def log(self, msg):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {msg}")
            if len(self.lines) > 4000:
                cut = len(self.lines) - 3000
                del self.lines[:cut]
                self.base += cut

    def get_log(self, since):
        with self.lock:
            start = max(0, since - self.base)
            return {"lines": self.lines[start:], "next": self.base + len(self.lines)}

    def start(self, users, mode, matches):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang chạy rồi."}
            accounts = [a for a in store.list_accounts(reveal=True)
                        if a["enabled"] and a.get("pass") and (a.get("c2") or mode == "fc")]
            if users:
                chosen = set(users)
                accounts = [a for a in accounts if a["user"] in chosen]
            if not accounts:
                return {"ok": False, "error": "Không có acc nào để chạy (kiểm tra tab Tài khoản: đã bật và có đủ mật khẩu?)."}
            if mode not in ("full", "gifts", "info", "fc"):
                mode = "full"
            cfg = store.get_settings()
            bots = [b for b in store.get_bots(cfg) if b["user"] and b["pass"]]
            if mode == "fc":
                if not (cfg.get("event_url") or "").strip():
                    return {"ok": False, "error": "Chưa nhập link trang sự kiện (Cài đặt > Đọc FC / MC)."}
                bots = [{"user": "", "pass": ""}]  # không cần bot agios
            if not bots:
                return {"ok": False, "error": "Chưa nhập tài khoản bot agios (tab Cài đặt)."}
            bots = bots[:max(1, len(accounts))]
            self.queue = list(accounts)
            self.active = set()
            self.stop_flag = False
            self.running = True
            self.mode, self.total, self.done, self.current = mode, len(accounts), 0, ""
            self.live = {a["user"]: {"status": "chờ", "note": ""} for a in accounts}
            self.cfg = cfg
            self.thread = threading.Thread(target=self._work, args=(cfg, accounts, mode, matches, bots), daemon=True)
            self.thread.start()
        return {"ok": True, "total": len(accounts), "bots": len(bots)}

    def stop(self):
        with self.lock:
            if not self.running:
                return {"ok": False, "error": "Không có gì đang chạy."}
            self.stop_flag = True
        self.log("Đã nhận lệnh dừng, đang dừng...")
        return {"ok": True}

    def next_acc(self):
        with self.lock:
            if self.stop_flag or not self.queue:
                return None
            return self.queue.pop(0)

    def _on_start(self, user):
        with self.lock:
            self.active.add(user)
            self.current = ", ".join(sorted(self.active))
            self.live[user] = {"status": "đang chạy", "note": ""}

    def _on_row(self, row):
        prof = row.pop("_profile", None)
        store.append_result(row)
        if prof:
            try:
                store.update_profile(row["acc"], prof)
            except Exception as e:  # noqa
                self.log(f"(không lưu được hồ sơ {row['acc']}: {e})")
        with self.lock:
            self.live[row["acc"]] = {"status": row["status"], "note": row["note"]}
            self.done += 1
            self.active.discard(row["acc"])
            self.current = ", ".join(sorted(self.active))
        try:
            full = store.get_profiles().get(row["acc"], {})
            notify.account_done(row, getattr(self, "cfg", None), full)
        except Exception as e:  # noqa
            self.log(f"(Discord) lỗi: {e}")

    def _run_bot(self, idx, bot, nbots, cfg, mode, matches, problems):
        tag = f"[Bot {idx + 1}] " if nbots > 1 else ""
        engine = eng.Engine(cfg, lambda m: self.log(tag + m), lambda: self.stop_flag, idx, bot["user"], bot["pass"])
        try:
            engine.run_queue(self.next_acc, mode, matches, self._on_row, self._on_start)
        except eng.Stopped:
            pass
        except Exception as e:  # noqa
            problems.append(f"{tag}{e}")
            self.log(f"{tag}LỖI: {e}")
            h = eng.hint_for(str(e))
            if h:
                self.log(f"   → gợi ý: {h}")

    def _work(self, cfg, accounts, mode, matches, bots):
        label = {"gifts": "chỉ nhận quà", "info": "cập nhật thông tin", "fc": "cập nhật FC/MC"}.get(mode, "đầy đủ (GLXH + quà)")
        self.log(f"Bắt đầu chạy {len(accounts)} acc bằng {len(bots)} bot, chế độ: {label}")
        self.t0 = time.time()
        problems = []
        try:
            ths = [threading.Thread(target=self._run_bot, args=(i, b, len(bots), cfg, mode, matches, problems), daemon=True)
                   for i, b in enumerate(bots)]
            for i, t in enumerate(ths):
                t.start()
                if i < len(ths) - 1:
                    time.sleep(3)  # mở lần lượt cho đỡ nặng máy
            for t in ths:
                t.join()
            if self.stop_flag:
                self.log("Đã dừng.")
        finally:
            for u, v in self.live.items():
                if v["status"] in ("chờ", "đang chạy"):
                    v["status"] = "chưa chạy" if self.stop_flag or v["status"] == "chờ" else v["status"]
            ok = [u for u, v in self.live.items() if v["status"] == "xong"]
            bad = [(u, v) for u, v in self.live.items() if v["status"] not in ("xong", "chưa chạy", "chờ")]
            self.log("=" * 40)
            self.log(f"TỔNG KẾT: {len(ok)}/{len(self.live)} acc xong, {len(bad)} acc có vấn đề")
            for u, v in bad:
                self.log(f"  ✗ {u}: {v['status']} — {v['note']}")
                h = eng.hint_for(v["note"])
                if h:
                    self.log(f"      → gợi ý: {h}")
            self.log("=" * 40)
            try:
                notify.run_summary(self.live, label, time.time() - self.t0, cfg, " | ".join(problems)[:300])
            except Exception as e:  # noqa
                self.log(f"(Discord) lỗi: {e}")
            with self.lock:
                self.running = False
                self.current = ""


class CheckManager:
    """Kiểm tra FC/MC (trang sự kiện) cho nhiều acc, chạy RIÊNG và SONG SONG với đợt nuôi acc.
    Mỗi acc: đăng nhập Garena ở trình duyệt riêng -> đọc số -> đóng (= đăng xuất). Không đụng tới bot agios."""

    def __init__(self, run_mgr):
        self.run = run_mgr
        self.lock = threading.RLock()
        self.running = False
        self.stop_flag = False
        self.queue = []
        self.total = self.done = 0
        self.live = {}
        self.t0 = 0.0
        self.lines = []   # nhật ký RIÊNG của phần kiểm tra
        self.base = 0

    def log(self, msg):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {msg}")
            if len(self.lines) > 2000:
                cut = len(self.lines) - 1500
                del self.lines[:cut]
                self.base += cut

    def get_log(self, since):
        with self.lock:
            return {"lines": self.lines[max(0, since - self.base):], "next": self.base + len(self.lines)}

    def start(self, users):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang kiểm tra rồi."}
            cfg = store.get_settings()
            if not (cfg.get("event_url") or "").strip():
                return {"ok": False, "error": "Chưa nhập link trang sự kiện (Cài đặt > Đọc FC / MC)."}
            accounts = [a for a in store.list_accounts(reveal=True) if a["enabled"] and a.get("pass")]
            if users:
                chosen = set(users)
                accounts = [a for a in accounts if a["user"] in chosen]
            if not accounts:
                return {"ok": False, "error": "Không có acc nào để kiểm tra."}
            workers = max(1, min(int(cfg.get("check_workers") or 3), 6, len(accounts)))
            self.queue = list(accounts)
            self.stop_flag = False
            self.running = True
            self.total, self.done, self.t0 = len(accounts), 0, time.time()
            self.live = {a["user"]: {"status": "chờ", "note": ""} for a in accounts}
            threading.Thread(target=self._work, args=(cfg, workers), daemon=True).start()
        return {"ok": True, "total": len(accounts), "workers": workers}

    def stop(self):
        with self.lock:
            if not self.running:
                return {"ok": False, "error": "Không có gì đang kiểm tra."}
            self.stop_flag = True
        return {"ok": True}

    def _busy_in_run(self, user):
        r = self.run
        with r.lock:
            return r.running and (user in r.active or any(a["user"] == user for a in r.queue))

    def _next(self):
        with self.lock:
            if self.stop_flag or not self.queue:
                return None
            return self.queue.pop(0)

    def _worker(self, idx, cfg):
        engine = eng.Engine(cfg, lambda m: self.log(f"[{idx + 1}] {m}"), lambda: self.stop_flag, 0)
        engine.debug_tag = f"chk{idx + 1}_"
        try:
            engine.start(light=True)
            while True:
                acc = self._next()
                if acc is None:
                    return
                u = acc["user"]
                if self._busy_in_run(u):  # acc đang/sắp được nuôi: để đợt nuôi tự cập nhật, tránh đăng nhập chồng
                    with self.lock:
                        self.live[u] = {"status": "bỏ qua", "note": "đang trong đợt nuôi, sẽ tự cập nhật cuối chu kỳ"}
                        self.done += 1
                    self.log(f"bỏ qua {u}: đang trong đợt nuôi")
                    continue
                with self.lock:
                    self.live[u] = {"status": "đang kiểm tra", "note": ""}
                try:
                    row = engine.run_fc_only(acc)
                except eng._StoppedWithRow as sw:
                    row = sw.row
                prof = row.pop("_profile", None)
                if prof:
                    store.update_profile(u, prof)
                store.append_result(row)
                with self.lock:
                    self.live[u] = {"status": row["status"], "note": row["note"]}
                    self.done += 1
        except eng.Stopped:
            pass
        except Exception as e:  # noqa
            self.log(f"LỖI: {e}")
        finally:
            engine.close()

    def _work(self, cfg, workers):
        self.log(f"Bắt đầu kiểm tra {self.total} acc ({workers} luồng song song)")
        try:
            ths = [threading.Thread(target=self._worker, args=(i, cfg), daemon=True) for i in range(workers)]
            for i, t in enumerate(ths):
                t.start()
                time.sleep(2)
            for t in ths:
                t.join()
        finally:
            with self.lock:
                for v in self.live.values():
                    if v["status"] in ("chờ", "đang kiểm tra"):
                        v["status"] = "chưa kiểm tra"
                ok = sum(1 for v in self.live.values() if v["status"] == "xong")
                bad = [(u, v) for u, v in self.live.items() if v["status"] not in ("xong", "chưa kiểm tra", "bỏ qua")]
            self.log(f"Xong: {ok}/{self.total} acc đọc được, {len(bad)} lỗi" + (" (đã dừng)" if self.stop_flag else ""))
            for u, v in bad:
                self.log(f"  ✗ {u}: {v['status']} — {v['note']}")
            try:
                mapped = {u: {"status": ("chưa chạy" if v["status"] in ("chưa kiểm tra", "bỏ qua") else v["status"]), "note": v["note"]}
                          for u, v in self.live.items()}
                notify.run_summary(mapped, "kiểm tra FC/MC", time.time() - self.t0, cfg)
            except Exception as e:  # noqa
                self.log(f"(Discord) lỗi: {e}")
            with self.lock:
                self.running = False


class Ctx:
    """Thông tin chia sẻ giữa main.py và máy chủ."""
    token = ""
    port = 0
    runtime_version = 1
    root = ""
    restart_cb = None
    update_info = None
    update_lock = threading.Lock()


class SsoManager:
    """Lấy sso_key: mở cửa sổ trình duyệt để người dùng đăng nhập acc, đọc cookie sso_key rồi lưu cho acc."""

    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.user = ""
        self.msg = ""
        self.ok = None

    def get(self):
        with self.lock:
            return {"running": self.running, "user": self.user, "msg": self.msg, "ok": self.ok}

    def start(self, user):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang lấy sso_key cho " + self.user + ", hãy xong việc đó trước."}
            acc = next((a for a in store.list_accounts(reveal=True) if a["user"] == user), None)
            if not acc:
                return {"ok": False, "error": "Không có acc này (bấm Lưu danh sách trước)."}
            self.running, self.user, self.msg, self.ok = True, user, "Đang mở trình duyệt...", None
            threading.Thread(target=self._run, args=(acc,), daemon=True).start()
        return {"ok": True}

    def _say(self, m):
        with self.lock:
            self.msg = m

    def _run(self, acc):
        cfg = store.get_settings()
        engine = eng.Engine(cfg, self._say, lambda: False, 0)
        try:
            engine.start(light=True)
            key = engine.get_sso_key(acc, (cfg.get("sso_url") or "https://account.garena.com/").strip(), on_status=self._say)
            store.set_sso(acc["user"], key, use=True)
            with self.lock:
                self.ok, self.msg = True, "Đã lấy và lưu sso_key cho " + acc["user"] + "."
        except Exception as e:  # noqa
            with self.lock:
                self.ok, self.msg = False, "Lỗi: " + str(e)[:200]
        finally:
            engine.close()
            with self.lock:
                self.running = False


SSO = SsoManager()

MANAGER = RunManager()
CHECKER = CheckManager(MANAGER)
import jp  # noqa: E402


def _light(info):
    if not info:
        return None
    return {k: v for k, v in info.items() if k != "assets"}


def check_update_bg():
    s = store.get_settings()
    info = updater.check(s)
    with Ctx.update_lock:
        Ctx.update_info = info
    return info


class Handler(BaseHTTPRequestHandler):
    server_version = "AgiosBot"

    def log_message(self, *a):
        pass

    # ------------------------------------------------------------ tiện ích
    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{Ctx.port}", f"localhost:{Ctx.port}")

    def _auth_ok(self):
        return self.headers.get("X-Token") == Ctx.token

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            return {}
        raw = self.rfile.read(n) if n else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    # ------------------------------------------------------------ định tuyến
    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "host"}, 403)
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            if not self._auth_ok():
                return self._json({"error": "token"}, 401)
            return self._api_get(u)
        return self._static(u.path)

    def do_POST(self):
        if not self._host_ok():
            return self._json({"error": "host"}, 403)
        if not self._auth_ok():
            return self._json({"error": "token"}, 401)
        return self._api_post(urlparse(self.path).path, self._body())

    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (WEB / rel).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            self.send_response(404)
            self.end_headers()
            return
        data = f.read_bytes()
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("javascript") else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _api_get(self, u):
        p, q = u.path, parse_qs(u.query)
        if p == "/api/ping":
            return self._json({"ok": True, "app": "agios-bot"})
        if p == "/api/state":
            with Ctx.update_lock:
                upd = _light(Ctx.update_info)
            m = MANAGER
            return self._json({
                "version": updater.current_version(), "runtime": Ctx.runtime_version,
                "running": m.running, "mode": m.mode, "current": m.current,
                "total": m.total, "done": m.done, "live": m.live,
                "today": {k: {"status": v["status"], "note": v["note"], "time": v["time"]}
                          for k, v in store.today_status().items()},
                "update": upd,
                "check": {"running": CHECKER.running, "total": CHECKER.total, "done": CHECKER.done, "live": CHECKER.live},
            })
        if p == "/api/accounts":
            return self._json(store.list_accounts())
        if p == "/api/settings":
            return self._json(store.public_settings())
        if p == "/api/sso/state":
            return self._json(SSO.get())
        if p == "/api/hunt/state":
            import hunter
            return self._json(hunter.HUNT.get())
        if p == "/api/jp/state":
            return self._json(jp.JP.state(full=(q.get("full") or ["1"])[0] != "0"))
        if p in ("/api/jp/wins.csv", "/api/jp/history.csv"):
            kind = "history" if "history" in p else "wins"
            data = jp.JP.export_csv(kind)
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="jp-{kind}.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if p == "/api/check/log":
            return self._json(CHECKER.get_log(int((q.get("since") or ["0"])[0])))
        if p == "/api/log":
            return self._json(MANAGER.get_log(int((q.get("since") or ["0"])[0])))
        if p == "/api/results":
            rows = store.read_results(400)
            for r in rows:
                r["hint"] = eng.hint_for(r.get("note", ""))
            return self._json(rows)
        if p == "/api/results.csv":
            data = store.RESULTS_FILE.read_bytes() if store.RESULTS_FILE.exists() else b""
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="ket-qua.csv"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return self._json({"error": "not found"}, 404)

    def _api_post(self, p, b):
        if p == "/api/accounts/save":
            return self._json({"ok": True, "accounts": store.save_accounts(b.get("accounts", []))})
        if p == "/api/accounts/import":
            res = store.import_accounts(str(b.get("text", "")))
            res["ok"] = True
            res["accounts"] = store.list_accounts()
            return self._json(res)
        if p == "/api/settings":
            return self._json({"ok": True, "settings": store.save_settings(b)})
        if p == "/api/run":
            return self._json(MANAGER.start(b.get("users"), b.get("mode", "full"), b.get("matches")))
        if p == "/api/stop":
            return self._json(MANAGER.stop())
        if p == "/api/open-data":
            try:
                if sys.platform == "win32":
                    os.startfile(str(store.DATA))  # noqa
                return self._json({"ok": True, "path": str(store.DATA)})
            except Exception as e:  # noqa
                return self._json({"ok": False, "error": str(e)})
        if p == "/api/sso/get":
            return self._json(SSO.start(str(b.get("user", ""))))
        if p == "/api/hunt/start":
            import hunter
            return self._json(hunter.HUNT.start())
        if p == "/api/hunt/stop":
            import hunter
            return self._json(hunter.HUNT.stop())
        if p == "/api/jp/start":
            return self._json(jp.JP.resume())
        if p == "/api/jp/stop":
            return self._json(jp.JP.stop())
        if p == "/api/check":
            return self._json(CHECKER.start(b.get("users")))
        if p == "/api/check/stop":
            return self._json(CHECKER.stop())
        if p == "/api/accounts/matches":
            try:
                return self._json({"ok": True, "matches": store.set_matches(str(b.get("user", "")), b.get("matches"))})
            except Exception as e:  # noqa
                return self._json({"ok": False, "error": str(e)})
        if p == "/api/profile/set":
            try:
                prof = store.set_profile_manual(str(b.get("user", "")), fc=b.get("fc"), level=b.get("level"))
                return self._json({"ok": True, "profile": prof})
            except Exception as e:  # noqa
                return self._json({"ok": False, "error": str(e)})
        if p == "/api/discord/test":
            url = str(b.get("url") or "").strip() or store.get_settings().get("discord_webhook", "")
            err = notify.send_test(url)
            return self._json({"ok": not err, "error": err})
        if p == "/api/update/check":
            info = check_update_bg()
            return self._json({"ok": True, "update": _light(info)})
        if p == "/api/update/apply":
            if MANAGER.running:
                return self._json({"ok": False, "error": "Đang chạy acc, hãy dừng trước khi cập nhật."})
            info = check_update_bg()
            if not info.get("available"):
                return self._json({"ok": False, "error": info.get("error") or "Đã là bản mới nhất."})
            res = updater.stage(info, store.get_settings(), Ctx.runtime_version)
            if res.get("ok") and Ctx.restart_cb:
                threading.Thread(target=lambda: (time.sleep(1.0), Ctx.restart_cb()), daemon=True).start()
            return self._json(res)
        return self._json({"error": "not found"}, 404)


def make_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    Ctx.port = srv.server_address[1]
    return srv
