"""Máy chủ web cục bộ (chỉ nghe ở 127.0.0.1) + điều phối các bot."""
import csv
import io
import json
import mimetypes
import os
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import engine as eng
import notify
import plain
import store
import updater

WEB = Path(__file__).resolve().parent / "web"
LABEL = {"full": "GLXH + quay", "quick": "chỉ quay"}
LINKS = {"agios": "https://agios.top/", "gala": "https://gala.fconline.garena.vn/", "guide": "https://agios.top/huong-dan#sso-key"}


class Runner:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = self.stop_flag = False
        self.job, self.live, self.lines, self.t0, self.fail = "", {}, [], 0.0, ""

    def log(self, m):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {m}")
            del self.lines[:-1500]

    def stop(self):
        with self.lock:
            if self.running:
                self.stop_flag = True
                self.log("Đang dừng...")
        return {"ok": True}

    def start(self, job, names=None):
        """job: full | quick | scan"""
        with self.lock:
            if self.running:
                return {"ok": False, "error": "App đang chạy việc khác."}
            cfg = store.get_settings()
            bots = [(i, b) for i, b in enumerate(store.get_bots(cfg)) if b["user"] and b["pass"]]
            if not bots:
                return {"ok": False, "error": "Chưa nhập tài khoản agios.top (tab Cài đặt)."}
            queues = {}
            if job == "scan":
                queues = {i: [] for i, _ in bots}
                self.live = {}
            else:
                have, lost = {i for i, _ in bots}, 0
                for a in store.list_accounts():
                    if (a["name"] in names if names else a["enabled"]) and not a.get("gone"):
                        if a["bot"] in have:
                            queues.setdefault(a["bot"], []).append(a)
                        else:
                            lost += 1
                miss = f"{lost} acc thuộc Bot 2 nhưng chưa nhập tài khoản agios cho Bot 2 (Cài đặt)." if lost else ""
                if not queues:
                    return {"ok": False, "error": miss or "Không có acc nào chạy được: các acc đã chọn cần lấy lại key ở mục Tài khoản."}
                if miss:
                    self.log("Bỏ qua " + miss)
                self.live = {a["name"]: {"status": "chờ", "note": ""} for q in queues.values() for a in q}
            self.running, self.stop_flag, self.job, self.t0, self.fail = True, False, job, time.time(), ""
            threading.Thread(target=self._all, args=(job, cfg, [(i, b, queues[i]) for i, b in bots if i in queues]), daemon=True).start()
        return {"ok": True}

    def _set(self, name, status, note=""):
        with self.lock:
            self.live[name] = {"status": status, "note": note}

    def _all(self, job, cfg, work):
        crash = []
        try:
            ts = [threading.Thread(target=self._bot, args=(job, cfg, i, b, q, crash), daemon=True) for i, b, q in work]
            for t in ts:
                t.start()
                time.sleep(2)
            for t in ts:
                t.join()
        finally:
            for v in self.live.values():
                if v["status"] == "chờ":
                    v["status"] = "chưa chạy"
            ok = sum(v["status"].startswith("xong") for v in self.live.values())
            if self.stop_flag:
                self.log("Đã dừng")
            elif job == "scan":
                self.log("Có lỗi, xem dòng trên" if crash else "Đã quét xong")
            else:
                self.log(f"Kết thúc: {ok}/{len(self.live)} acc xong")
            self.fail = crash[0] if crash else ""
            if job in LABEL:
                try:
                    notify.run_summary(self.live, LABEL[job], time.time() - self.t0, cfg, "; ".join(crash)[:300])
                except Exception:
                    pass
            with self.lock:
                self.running, self.job = False, ""

    def _bot(self, job, cfg, idx, cred, queue, crash):
        tag = f"Bot {idx + 1}: "
        bot = eng.Bot(cfg, idx, cred, lambda m: self.log(tag + m), lambda: self.stop_flag)
        try:
            self.log(tag + "mở trình duyệt, vào agios")
            plain.close(idx)
            bot.open()
            if job == "scan":
                found = bot.scan()
                if not found:
                    raise eng.StepError("không đọc được acc nào trong Acc đã lưu (ảnh trang nằm trong thư mục debug)")
                store.merge_scan(idx, found)
                self.log(tag + f"đọc được {len(found)} acc: " + ", ".join(f["name"] for f in found))
                return
            cur, already = bot.session_ready(), 0
            if cur and bot.playing():      # đang đá dở từ trước: chờ xong, tính số trận đã đá cho acc đó
                self.log(tag + f"{cur} đang đá dở, chờ xong")
                already = bot.watch(99, lambda k: cur in self.live and self._set(cur, f"Đá dở {k} trận"))
            queue.sort(key=lambda a: a["name"] != cur)     # acc đang ở trong bot làm trước, khỏi tốn lượt đổi
            for a in queue:
                if self.stop_flag:
                    break
                n = [a["name"]]

                def named(real, a=a, n=n):
                    store.link_cred(a["new"], real, idx)
                    with self.lock:
                        self.live.pop(n[0], None)
                    n[0] = real
                row = bot.cycle(a, job, lambda s: self._set(n[0], s), lambda r: store.save_resources(n[0], r), store.save_jp,
                                already if n[0] == cur and job == "full" else 0, named)
                n = n[0]
                if row["status"] == "cần đăng nhập lại":
                    store.mark_gone(n)
                store.append_result(row)
                self._set(n, row["status"], row["note"])
                self.log(tag + f"{n}: {row['status']}" + (f" ({row['matches_played']}/{row['matches_target']} trận)" if row["matches_target"] else ""))
                try:
                    notify.account_done(row, cfg, store.get_resources().get(n, {}))
                except Exception:
                    pass
        except eng.Stopped:
            pass
        except Exception as e:  # noqa
            crash.append(tag + str(e)[:200])
            self.log(tag + f"LỖI {str(e)[:300]}")
        finally:
            bot.close()


RUN = Runner()


class Ctx:
    """Thông tin chia sẻ giữa main.py và máy chủ."""
    token = ""
    port = 0
    runtime_version = 1
    root = ""
    restart_cb = None
    update_info = None
    update_lock = threading.Lock()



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

    def _csv(self, name, head, rows):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(head)
        for r in rows:      # chặn công thức Excel trong chữ lấy từ web
            w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in r])
        data = ("\ufeff" + buf.getvalue()).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _api_get(self, u):
        p = u.path
        if p == "/api/ping":
            return self._json({"ok": True, "app": "agios-bot"})
        if p == "/api/state":
            with Ctx.update_lock:
                upd = _light(Ctx.update_info)
            jp = store.get_jp()
            return self._json({"version": updater.current_version(), "running": RUN.running, "job": RUN.job, "fail": RUN.fail, "creds": store.list_creds(), "ext": [plain.has_ext(0), plain.has_ext(1)], "win": [plain.is_open(0), plain.is_open(1)], "live": RUN.live, "log": RUN.lines[-200:],
                               "today": {k: {"status": v["status"], "note": v["note"]} for k, v in store.today_status().items()},
                               "accounts": store.list_accounts(), "update": upd, "jp": dict(jp, wins=jp.get("wins", [])[:100], total=len(jp.get("wins", [])))})
        if p == "/api/settings":
            return self._json(store.public_settings())
        if p == "/api/results":
            return self._json(store.read_results(200))
        if p == "/api/results.csv":
            return self._csv("ket-qua.csv", store.RESULT_FIELDS, [[r.get(k, "") for k in store.RESULT_FIELDS] for r in store.read_results(20000)])
        if p == "/api/accounts.csv":
            k = ["level", "svip", "svip_until", "bp", "fc", "mc", "cup", "sp", "evo", "icon", "phieu", "ncl", "tbv", "updated"]
            return self._csv("acc.csv", ["acc", "nhom", "bot"] + k, [[a["name"], a["group"], a["bot"] + 1] + [a["res"].get(x, "") for x in k] for a in store.list_accounts()])
        if p == "/api/jp.csv":
            return self._csv("lich-su-no-jp.csv", ["thoi_gian", "muc_no_fc", "nguoi_trung", "cach_truoc"],
                             [[w["time"], w["level"], w["winner"], w["gap"]] for w in store.get_jp().get("wins", [])])
        return self._json({"error": "not found"}, 404)

    def _api_post(self, p, b):
        if p == "/api/start":
            job = b.get("job")
            return self._json(RUN.start(job, set(b.get("names") or [])) if job in ("full", "quick", "scan") else {"ok": False, "error": "Sai lệnh"})
        if p == "/api/cred/import":
            return self._json(store.import_creds(str(b.get("text", "")), b.get("bot") if b.get("bot") in (0, 1) else -1, str(b.get("group") or "")))
        if p == "/api/cred/edit":
            store.edit_cred(str(b.get("user", "")), b)
            return self._json({"ok": True})
        if p == "/api/cred/copy":
            v = store.cred_secret(str(b.get("user", "")), str(b.get("what", "")))
            return self._json({"ok": bool(v), "value": v, "error": "" if v else "Chưa lưu mục này"})
        if p == "/api/cred/open":
            if RUN.running:
                return self._json({"ok": False, "error": "Hãy dừng app trước khi thêm acc."})
            try:
                plain.show(1 if b.get("bot") == 1 else 0, store.get_settings())
                return self._json({"ok": True})
            except Exception as e:  # noqa
                return self._json({"ok": False, "error": str(e)[:200]})
        if p == "/api/cred/key":
            err = store.save_key(str(b.get("user", "")), str(b.get("key", "")))
            return self._json({"ok": not err, "error": err})
        if p == "/api/stop":
            return self._json(RUN.stop())
        if p == "/api/account":
            if RUN.running and "bot" in b:
                return self._json({"ok": False, "error": "Hãy dừng app trước khi chuyển bot."})
            who = b.get("names") if isinstance(b.get("names"), list) else str(b.get("name", ""))
            return self._json({"ok": True, "n": store.edit_account(who, b)})
        if p == "/api/settings":
            return self._json({"ok": True, "settings": store.save_settings(b)})
        if p == "/api/open":
            url = LINKS.get(b.get("what"))
            if url:
                webbrowser.open(url)
            elif b.get("what") == "data" and sys.platform == "win32":
                os.startfile(str(store.DATA))  # noqa
            return self._json({"ok": True, "url": url})
        if p == "/api/discord/test":
            err = notify.send_test(str(b.get("url") or "").strip() or store.get_settings().get("discord_webhook", ""))
            return self._json({"ok": not err, "error": err})
        if p == "/api/update/check":
            return self._json({"ok": True, "update": _light(check_update_bg())})
        if p == "/api/update/apply":
            if RUN.running:
                return self._json({"ok": False, "error": "Hãy dừng chạy acc trước khi cập nhật."})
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
