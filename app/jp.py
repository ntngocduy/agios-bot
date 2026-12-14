"""Theo dõi quỹ JP ở trang sự kiện (chỉ đọc, tự chạy, không đăng nhập). Lưu mọi thứ và cho xuất file. Không bấm quay / đặt lệnh."""
import csv
import io
import json
import threading
import time
from collections import deque
from datetime import datetime

import engine as eng
import store

HIST = store.DATA / "jp_history.jsonl"     # mỗi lần quỹ đổi: {t, pool}
EVENTS = store.DATA / "jp_events.json"     # nổ phát hiện từ quỹ tụt: {t, level, gap_min}
WINS = store.DATA / "jp_wins.jsonl"        # lịch sử nổ + người trúng đọc từ trang: {ts,time,level,winner,src}


def _events():
    try:
        return json.loads(EVENTS.read_text(encoding="utf-8"))
    except Exception:
        return []


def _wins():
    out = []
    try:
        for line in WINS.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    except Exception:
        pass
    out.sort(key=lambda r: r.get("ts", 0))
    return out


def levels():
    w, e = _wins(), _events()
    return sorted(r["level"] for r in (w if len(w) >= len(e) else e))


def analyze(pool=None):
    """Xác suất có điều kiện theo phân bố mức nổ đã ghi: biết quỹ đã tới `pool` mà chưa nổ, xác suất nổ trước khi quỹ thêm Δ FC.
    Chỉ là thống kê, KHÔNG phải cam kết."""
    lv = levels()
    out = {"count": len(lv)}
    if lv:
        out.update(min=lv[0], max=lv[-1], avg=round(sum(lv) / len(lv)), median=lv[len(lv) // 2])
    if pool is not None and len(lv) >= 20:
        left = [x for x in lv if x > pool]
        out["samples_above"] = len(left)
        if len(left) >= 5:
            out["p_next"] = {str(d): round(100 * sum(1 for x in left if x <= pool + d) / len(left), 1) for d in (500, 1000, 2000, 4000)}
            out["expected_level"] = round(sum(left) / len(left))
    return out


def with_gaps(rows):
    rows = sorted(rows, key=lambda r: r["ts"])
    prev = None
    for r in rows:
        r["gap_min"] = round((r["ts"] - prev) / 60, 1) if prev else None
        prev = r["ts"]
    return rows


class JPManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.running = False
        self.stop_flag = False
        self.paused = False       # người dùng bấm tạm dừng: không tự chạy lại
        self.user = ""
        self.last = {}
        self.err = ""
        self.peak = 0
        self.prev = None
        self.last_boom = None
        self.lines = []
        self.ring = deque(maxlen=20000)   # (t, pool) gần đây, để vẽ biểu đồ + tính tốc độ
        self.win_keys = set(f"{r['time']}|{r['level']}|{r['winner']}" for r in _wins())
        self.sup = None
        self.fail_at = 0.0
        self.booms = 0
        try:   # nạp lại quỹ 1 giờ gần nhất từ file để biểu đồ có sẵn khi mở app
            cut = time.time() - 3600
            for line in HIST.read_text(encoding="utf-8").splitlines()[-30000:]:
                r = json.loads(line)
                if r["t"] >= cut:
                    self.ring.append((r["t"], r["pool"]))
        except Exception:
            pass

    def log(self, m):
        with self.lock:
            self.lines.append(f"[{datetime.now():%H:%M:%S}] {m}")
            del self.lines[:-200]

    # ------------------------------------------------------------ số liệu cho giao diện
    def state(self, full=True):
        with self.lock:
            pool = self.last.get("pool")
            ring = list(self.ring)
            running, err, user, lines = self.running, self.err, self.user, self.lines[-8:]
            last = dict(self.last)
            paused = self.paused
        out = {"running": running, "paused": paused, "user": user, "last": last, "err": err, "log": lines,
               "auto": bool(store.get_settings().get("jp_auto", True)), "stats": analyze(pool)}
        now = time.time()
        recent = [p for p in ring if p[0] >= now - 90]
        if len(recent) >= 2 and recent[-1][0] - recent[0][0] >= 20 and recent[-1][1] >= recent[0][1]:
            out["rate"] = round((recent[-1][1] - recent[0][1]) / (recent[-1][0] - recent[0][0]) * 60)
        if full:
            pts = [p for p in ring if p[0] >= now - 3600]
            step = max(1, len(pts) // 240)
            out["chart"] = [[round(t), v] for t, v in pts[::step]]
            wins = with_gaps(_wins())
            if not wins:   # chưa đọc được danh sách người trúng: dùng các lần nổ tự phát hiện
                ev = [{"ts": datetime.strptime(e["t"], "%Y-%m-%d %H:%M:%S").timestamp(), "time": e["t"], "level": e["level"], "winner": "—"} for e in _events()]
                wins = with_gaps(ev)
            out["wins"] = list(reversed(wins[-300:]))
            out["wins_src"] = "list" if _wins() else "pool"
            lv = [w["level"] for w in wins]
            if lv:
                lo, hi = (min(lv) // 1000) * 1000, (max(lv) // 1000 + 1) * 1000
                bins = {b: 0 for b in range(lo, hi, 1000)}
                for x in lv:
                    bins[(x // 1000) * 1000] += 1
                out["hist"] = [[b, c] for b, c in bins.items()]
            gaps = [w["gap_min"] for w in wins if w.get("gap_min")]
            if gaps:
                out["stats"]["gap_avg"] = round(sum(gaps) / len(gaps), 1)
            out["stats"]["wins_total"] = len(wins)
        return out

    def get_running(self):
        with self.lock:
            return self.running and self.last.get('pool') is not None

    # ------------------------------------------------------------ điều khiển
    def start_supervisor(self):
        if self.sup and self.sup.is_alive():
            return
        self.sup = threading.Thread(target=self._supervise, daemon=True)
        self.sup.start()

    def _supervise(self):
        """Tự chạy khi mở app (nếu đã có link sự kiện), tự chạy lại khi lỗi; không chạy nếu người dùng tạm dừng / tắt tự động."""
        time.sleep(3)
        while True:
            try:
                cfg = store.get_settings()
                if (cfg.get("jp_auto", True) and (cfg.get("event_url") or "").strip()
                        and not self.running and not self.paused and time.time() - self.fail_at > 30):
                    self.start((cfg.get("jp_user") or "").strip(), cfg.get("jp_interval") or 1)
            except Exception:
                pass
            time.sleep(10)

    def start(self, user="", interval=1.0):
        with self.lock:
            if self.running:
                return {"ok": False, "error": "Đang theo dõi rồi."}
            cfg = store.get_settings()
            if not (cfg.get("event_url") or "").strip():
                return {"ok": False, "error": "Chưa nhập link trang sự kiện (Cài đặt)."}
            acc = None
            if user:
                accs = [a for a in store.list_accounts(reveal=True) if a.get("pass")]
                acc = next((a for a in accs if a["user"] == user), None)
                if not acc:
                    return {"ok": False, "error": f"Không thấy acc '{user}' (hoặc chưa có mật khẩu). Để trống = không cần đăng nhập."}
            try:
                iv = max(0.3, float(interval or 1))
            except Exception:
                iv = 1.0
            self.running, self.stop_flag, self.paused, self.err = True, False, False, ""
            self.user = acc["user"] if acc else "(không đăng nhập)"
            self.prev = None
            threading.Thread(target=self._run, args=(cfg, acc, iv), daemon=True).start()
        return {"ok": True, "user": self.user}

    def stop(self):
        with self.lock:
            self.stop_flag = True
            self.paused = True
        return {"ok": True}

    def resume(self):
        with self.lock:
            self.paused = False
            self.fail_at = 0.0
        return self.start(str(store.get_settings().get("jp_user") or ""), store.get_settings().get("jp_interval") or 1)

    # ------------------------------------------------------------ nhận dữ liệu
    def on_wins(self, rows, src):
        new = []
        with self.lock:
            for r in rows:
                k = f"{r['time']}|{r['level']}|{r['winner']}"
                if k not in self.win_keys:
                    self.win_keys.add(k)
                    new.append(dict(r, src=src))
        if new:
            with WINS.open("a", encoding="utf-8") as f:
                for r in new:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            self.log(f"+{len(new)} lượt nổ/người trúng mới (mới nhất: {new[0]['winner']} – {new[0]['level']:,} FC)".replace(",", "."))

    def _sample(self, pool, src):
        now = time.time()
        with self.lock:
            self.last = {"pool": pool, "t": datetime.now().strftime("%H:%M:%S"), "src": src}
            self.ring.append((now, pool))
            prev = self.prev
            boom = prev is not None and prev >= 3000 and pool < prev * 0.5
            if boom:
                level = self.peak
                gap = round((now - self.last_boom) / 60, 1) if self.last_boom else None
                ev = _events()
                ev.append({"t": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "level": level, "gap_min": gap})
                EVENTS.write_text(json.dumps(ev[-5000:], ensure_ascii=False), encoding="utf-8")
                self.last_boom = now
                self.booms += 1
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
            self.log("Bắt đầu theo dõi quỹ JP " + (f"bằng acc {acc['user']}" if acc else "KHÔNG đăng nhập"))
            engine.jp_watch(acc, interval, self._sample, self.on_wins)
        except eng.Stopped:
            pass
        except Exception as e:  # noqa
            with self.lock:
                self.err = str(e)[:200]
            self.fail_at = time.time()
            self.log(f"LỖI: {e} (tự thử lại sau 30 giây)")
        finally:
            engine.close()
            with self.lock:
                self.running = False

    # ------------------------------------------------------------ xuất file
    def export_csv(self, kind):
        buf = io.StringIO()
        w = csv.writer(buf)
        if kind == "history":
            w.writerow(["thoi_gian", "quy_fc"])
            try:
                for line in HIST.read_text(encoding="utf-8").splitlines():
                    try:
                        r = json.loads(line)
                        w.writerow([datetime.fromtimestamp(r["t"]).strftime("%Y-%m-%d %H:%M:%S"), r["pool"]])
                    except Exception:
                        pass
            except Exception:
                pass
        else:
            w.writerow(["thoi_gian", "muc_no_fc", "nguoi_trung", "cach_truoc_phut", "nguon"])
            wins = with_gaps(_wins())
            srcs = "list"
            if not wins:
                wins = with_gaps([{"ts": datetime.strptime(e["t"], "%Y-%m-%d %H:%M:%S").timestamp(), "time": e["t"], "level": e["level"], "winner": "", "src": "quỹ tụt"} for e in _events()])
            for r in wins:
                w.writerow([r["time"], r["level"], r["winner"], r.get("gap_min") or "", r.get("src", srcs)])
        return ("﻿" + buf.getvalue()).encode("utf-8")


JP = JPManager()
