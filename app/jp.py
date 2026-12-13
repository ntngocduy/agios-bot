"""Ghi nhận quỹ JP từ trang sự kiện (chỉ đọc) và thống kê mức nổ. Không bấm quay, không đặt lệnh."""
import json
import threading
import time
from datetime import datetime

import engine as eng
import store

HIST = store.DATA / "jp_history.jsonl"
EVENTS = store.DATA / "jp_events.json"


def _events():
    try:
        return json.loads(EVENTS.read_text(encoding="utf-8"))
    except Exception:
        return []


def analyze(pool=None):
    """Thống kê từ các lần nổ đã ghi. Xác suất có điều kiện: biết quỹ đã tới `pool` mà chưa nổ,
    xác suất nổ trước khi quỹ thêm 500/1000/2000 FC (theo phân bố mức nổ đã ghi, KHÔNG phải cam kết)."""
    ev = _events()
    lv = sorted(e["level"] for e in ev)
    gaps = [e["gap_min"] for e in ev if e.get("gap_min")]
    out = {"count": len(lv)}
    if lv:
        out.update(min=lv[0], max=lv[-1], avg=round(sum(lv) / len(lv)), median=lv[len(lv) // 2],
                   gap_avg=round(sum(gaps) / len(gaps), 1) if gaps else None, recent=[e["level"] for e in ev[-20:]][::-1])
    if pool is not None and len(lv) >= 20:
        left = [x for x in lv if x > pool]
        out["samples_above"] = len(left)
        if len(left) >= 5:
            out["p_next"] = {str(d): round(100 * sum(1 for x in left if x <= pool + d) / len(left), 1) for d in (500, 1000, 2000, 4000)}
            out["expected_level"] = round(sum(left) / len(left))
    return out


class JPManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.stop_flag = False
        self.user = ""
        self.last = {}          # {pool, t, src}
        self.err = ""
        self.peak = 0
        self.prev = None
        self.last_boom = None
        self.lines = []

    def log(self, m):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {m}")
            del self.lines[:-200]

    def state(self):
        with self.lock:
            return {"running": self.running, "user": self.user, "last": self.last, "err": self.err,
                    "stats": analyze(self.last.get("pool")), "log": self.lines[-12:]}

    def start(self, user, interval):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang ghi nhận rồi."}
            cfg = store.get_settings()
            if not (cfg.get("event_url") or "").strip():
                return {"ok": False, "error": "Chưa nhập link trang sự kiện (Cài đặt)."}
            acc = None
            if user:
                accs = [a for a in store.list_accounts(reveal=True) if a.get("pass")]
                acc = next((a for a in accs if a["user"] == user), None)
                if not acc:
                    return {"ok": False, "error": f"Không thấy acc '{user}' (hoặc chưa có mật khẩu). Để trống = không cần đăng nhập."}
            self.running, self.stop_flag, self.err, self.user = True, False, "", (acc["user"] if acc else "(không đăng nhập)")
            self.prev = None
            try:
                iv = max(0.3, float(interval or 1))
            except Exception:
                iv = 1.0
            threading.Thread(target=self._run, args=(cfg, acc, iv), daemon=True).start()
        return {"ok": True, "user": self.user}

    def stop(self):
        with self.lock:
            self.stop_flag = True
        return {"ok": True}

    def _sample(self, pool, src):
        now = time.time()
        with self.lock:
            self.last = {"pool": pool, "t": datetime.now().strftime("%H:%M:%S"), "src": src}
            prev = self.prev
            boom = prev is not None and prev >= 3000 and pool < prev * 0.5
            if boom:
                level = self.peak
                gap = round((now - self.last_boom) / 60, 1) if self.last_boom else None
                ev = _events()
                ev.append({"t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "level": level, "gap_min": gap})
                EVENTS.write_text(json.dumps(ev[-2000:], ensure_ascii=False), encoding="utf-8")
                self.last_boom = now
                self.peak = pool
                self.log(f"NỔ ở khoảng {level:,} FC (quỹ về {pool:,})".replace(",", "."))
            else:
                self.peak = max(self.peak, pool)
            self.prev = pool
        try:
            with HIST.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(now, 2), "pool": pool}) + "\n")
        except Exception:
            pass

    def _run(self, cfg, acc, interval):
        engine = eng.Engine(cfg, self.log, lambda: self.stop_flag, 0)
        engine.debug_tag = "jp_"
        try:
            engine.start(light=True)
            self.log("Bắt đầu ghi nhận quỹ JP " + (f"bằng acc {acc['user']}" if acc else "KHÔNG đăng nhập") + f" (gọi lại API mỗi {interval}s nếu tìm thấy)")
            engine.jp_watch(acc, interval, self._sample)
        except eng.Stopped:
            pass
        except Exception as e:  # noqa
            with self.lock:
                self.err = str(e)[:200]
            self.log(f"LỖI: {e}")
        finally:
            engine.close()
            with self.lock:
                self.running = False
            self.log("Đã dừng ghi nhận")


JP = JPManager()
