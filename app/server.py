"""Máy chủ web cục bộ (chỉ nghe ở 127.0.0.1) + API cho giao diện."""
import json
import random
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
                if "Garena đang chặn tạm thời" in (row.get("note") or ""):   # bị chặn: dừng cả đợt, đừng thử thêm
                    self.stop_flag = True
                    self.log("⛔ Garena chặn tạm thời: dừng toàn bộ kiểm tra để tránh bị chặn lâu hơn.")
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



class GalaManager:
    """Bình chọn Gala: quét danh sách hạng mục/đề cử bằng 1 acc, rồi bình chọn lần lượt cho các acc (nghỉ giữa các acc, dừng ngay nếu Garena chặn)."""
    LIST = store.DATA / "gala_list.json"
    RES = store.DATA / "gala_results.json"

    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.stop_flag = False
        self.lines = []
        self.what = ""

    def log(self, m):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {m}")
            del self.lines[:-150]

    def get(self):
        def rd(p, d):
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return d
        cfg = store.get_settings()
        with self.lock:
            return {"running": self.running, "what": self.what, "log": self.lines[-12:], "groups": rd(self.LIST, []),
                    "choices": cfg.get("gala_choices") or [], "results": rd(self.RES, {})}

    def stop(self):
        with self.lock:
            self.stop_flag = True
        return {"ok": True}

    def _begin(self, what):
        with self.lock:
            if self.running:
                return False
            self.running, self.stop_flag, self.what = True, False, what
            return True

    def scan(self, user):
        accs = [a for a in store.list_accounts(reveal=True) if a.get("pass") or a.get("sso")]
        acc = next((a for a in accs if a["user"] == user), None) or (accs[0] if accs else None)
        if not acc:
            return {"ok": False, "error": "Chưa có acc nào có mật khẩu để đăng nhập Gala."}
        if not self._begin("quét danh sách"):
            return {"ok": False, "error": "Đang chạy việc khác."}
        threading.Thread(target=self._scan, args=(acc,), daemon=True).start()
        return {"ok": True}

    def _scan(self, acc):
        engine = eng.Engine(store.get_settings(), self.log, lambda: self.stop_flag, 0)
        try:
            engine.start(light=True)
            self.log(f"Quét Gala bằng acc {acc['user']}...")
            groups = engine.gala_scan(acc)
            self.LIST.write_text(json.dumps(groups, ensure_ascii=False), encoding="utf-8")
            self.log(f"Đọc được {len(groups)} hạng mục" + ("" if len(groups) >= 10 else " (ít hơn 10: trang có thể khác dự đoán, xem data\\debug\\gala_trang*)"))
        except Exception as e:  # noqa
            self.log(f"LỖI: {e}")
        finally:
            engine.close()
            with self.lock:
                self.running = False

    def vote(self, users):
        cfg = store.get_settings()
        choices = [str(c) for c in (cfg.get("gala_choices") or [])]
        if len(choices) < 10 or any(not c.strip() for c in choices):
            return {"ok": False, "error": "Hãy chọn đủ 10 hạng mục và bấm Lưu lựa chọn trước."}
        accs = [a for a in store.list_accounts(reveal=True) if (not users or a["user"] in users) and a.get("enabled", True) and (a.get("pass") or a.get("sso"))]
        if not accs:
            return {"ok": False, "error": "Không có acc nào để bình chọn."}
        if not self._begin("bình chọn"):
            return {"ok": False, "error": "Đang chạy việc khác."}
        threading.Thread(target=self._vote, args=(accs, choices), daemon=True).start()
        return {"ok": True, "total": len(accs)}

    def _vote(self, accs, choices):
        engine = eng.Engine(store.get_settings(), self.log, lambda: self.stop_flag, 0)
        try:
            res = json.loads(self.RES.read_text(encoding="utf-8")) if self.RES.exists() else {}
        except Exception:
            res = {}
        try:
            engine.start(light=True)
            for i, acc in enumerate(accs):
                if self.stop_flag:
                    break
                u = acc["user"]
                self.log(f"[{i + 1}/{len(accs)}] {u}: bình chọn...")
                try:
                    note = engine.gala_vote(acc, choices)
                    res[u] = {"status": "xong", "note": note, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
                    self.log(f"   ✓ {note}")
                except eng.Stopped:
                    break
                except Exception as e:  # noqa
                    msg = str(e)[:200]
                    res[u] = {"status": "lỗi", "note": msg, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
                    self.log(f"   ✗ {msg}")
                    if "Garena đang chặn tạm thời" in msg:
                        self.log("⛔ Garena chặn tạm thời: dừng toàn bộ để tránh bị chặn lâu hơn.")
                        break
                self.RES.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
                if i < len(accs) - 1 and not self.stop_flag:
                    time.sleep(random.uniform(6, 12))   # nghỉ giữa các acc, không bấm dồn dập
        except Exception as e:  # noqa
            self.log(f"LỖI: {e}")
        finally:
            engine.close()
            with self.lock:
                self.running = False
            self.log("Xong.")


GALA = GalaManager()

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
        if p == "/api/gala/state":
            return self._json(GALA.get())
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
        if p == "/api/gala/scan":
            return self._json(GALA.scan(str(b.get("user", ""))))
        if p == "/api/gala/vote":
            return self._json(GALA.vote(list(b.get("users") or [])))
        if p == "/api/gala/stop":
            return self._json(GALA.stop())
        if p == "/api/gala/choices":
            ch = [str(c)[:80] for c in (b.get("choices") or [])][:10]
            store.save_settings({"gala_choices": ch})
            return self._json({"ok": True})
        if p == "/api/sso/open":   # mở trình duyệt THƯỜNG của bạn (không tự động hóa) để lấy sso_key
            import webbrowser
            url = (store.get_settings().get("sso_url") or "https://account.garena.com/").strip()
            if not url.startswith("https://"):
                return self._json({"ok": False, "error": "Link không hợp lệ"})
            try:
                webbrowser.open(url)
            except Exception as e:  # noqa
                return self._json({"ok": False, "error": str(e)})
            return self._json({"ok": True, "url": url})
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
