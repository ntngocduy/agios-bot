"""Điều khiển phiên săn JP (quay thật trên trang sự kiện). Mặc định thử nghiệm; có ngân sách cứng. Cần bật theo dõi quỹ (tab Sự kiện)."""
import threading
import time
from datetime import datetime

import engine as eng
import jp
import store


class HunterManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.stop_flag = False
        self.state = {}
        self.err = ""
        self.lines = []
        self.booms = 0

    def log(self, m):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {m}")
            del self.lines[:-100]

    def get(self):
        with self.lock:
            return {"running": self.running, "state": dict(self.state), "err": self.err, "log": self.lines[-10:]}

    def stop(self):
        with self.lock:
            self.stop_flag = True
        return {"ok": True}

    def start(self):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang săn rồi."}
            cfg = store.get_settings()
            if not (cfg.get("event_url") or "").strip():
                return {"ok": False, "error": "Chưa nhập link trang sự kiện (Cài đặt)."}
            if not jp.JP.get_running():
                return {"ok": False, "error": "Hãy bật theo dõi quỹ ở trên (cần số quỹ để biết lúc nào quay)."}
            user = (cfg.get("jp_hunt_acc") or "").strip()
            acc = next((a for a in store.list_accounts(reveal=True) if a["user"] == user and a.get("pass")), None)
            if not acc:
                return {"ok": False, "error": "Chọn acc săn JP (phải có trong tab Tài khoản và có mật khẩu)."}
            prm = {"btn": cfg["jp_hunt_btn"], "live": bool(cfg["jp_hunt_live"]), "budget": int(cfg["jp_hunt_budget"]),
                   "reserve": int(cfg["jp_hunt_reserve"]), "delay": max(1, int(cfg["jp_hunt_delay"])), "max_spins": max(1, int(cfg["jp_hunt_max_spins"])),
                   "start_pool": int(cfg["jp_hunt_start"]), "use_free": bool(cfg["jp_hunt_free"])}
            if prm["live"] and prm["budget"] <= 0:
                return {"ok": False, "error": "Quay thật cần ngân sách FC > 0."}
            self.running, self.stop_flag, self.err, self.state = True, False, "", {}
            self.booms = jp.JP.booms
            threading.Thread(target=self._run, args=(cfg, acc, prm), daemon=True).start()
        return {"ok": True, "live": prm["live"]}

    def _run(self, cfg, acc, prm):
        engine = eng.Engine(cfg, self.log, lambda: self.stop_flag, 0)
        engine.debug_tag = "hunt_"
        try:
            engine.start(light=True)
            self.log(f"Bắt đầu săn JP bằng acc {acc['user']} ({'QUAY THẬT' if prm['live'] else 'thử nghiệm'})")
            res = engine.jp_hunt(acc, prm, lambda: jp.JP.last.get("pool"), lambda: jp.JP.booms, self._report)
            self.log(f"Kết thúc: {res.get('phase')} – đã quay {res.get('spins', 0)} lượt, dùng {res.get('spent', 0)} FC")
        except eng.Stopped:
            self.log("Đã dừng")
        except Exception as e:  # noqa
            with self.lock:
                self.err = str(e)[:220]
            self.log(f"LỖI: {e}")
        finally:
            engine.close()
            with self.lock:
                self.running = False

    def _report(self, st):
        with self.lock:
            self.state = st


HUNT = HunterManager()
