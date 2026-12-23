"""Gửi thông báo lên Discord qua Webhook (không cần bot, chỉ cần dán link webhook)."""
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request

import store

_RX = re.compile(r"^https://(?:(?:ptb|canary)\.)?(?:discord|discordapp)\.com/api(?:/v\d+)?/webhooks/\d+/[\w-]+/?$")
_q: "queue.Queue" = queue.Queue()
_worker = None
_wlock = threading.Lock()
last_error = ""

GREEN, RED, ORANGE, BLUE = 0x10B981, 0xEF4444, 0xF59E0B, 0x38BDF8


def valid_url(url: str) -> bool:
    return bool(_RX.match((url or "").strip()))


def _post(url: str, payload: dict) -> str:
    """Trả về chuỗi rỗng nếu OK, ngược lại là mô tả lỗi."""
    data = json.dumps(payload).encode("utf-8")
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Content-Type": "application/json", "User-Agent": "AgiosBot (local, 1.0)"})
        try:
            with urllib.request.urlopen(req, timeout=20):
                return ""
        except urllib.error.HTTPError as e:
            if e.code == 429:
                try:
                    wait = float(json.loads(e.read().decode("utf-8", "replace")).get("retry_after", 2))
                except Exception:
                    wait = 2.0
                time.sleep(min(wait, 15) + 0.5)
                continue
            if e.code in (401, 403, 404):
                return f"Discord từ chối (mã {e.code}): link webhook sai hoặc đã bị xóa."
            return f"Discord trả lỗi mã {e.code}."
        except Exception as e:  # noqa
            if attempt == 2:
                return f"Không gửi được: {e}"
            time.sleep(2)
    return "Bị giới hạn tốc độ, thử lại sau."


def _loop():
    global last_error
    while True:
        url, payload = _q.get()
        last_error = _post(url, payload)
        time.sleep(0.6)  # tránh chạm giới hạn tốc độ của Discord


def _enqueue(url, payload):
    global _worker
    with _wlock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_loop, daemon=True)
            _worker.start()
    _q.put((url, payload))


def _cfg(cfg=None):
    cfg = cfg or store.get_settings()
    url = (cfg.get("discord_webhook") or "").strip()
    if not cfg.get("discord_enabled") or not valid_url(url):
        return None
    return cfg, url


def _clip(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


def _send(cfg, url, title, desc, color, mention=False, fields=None):
    emb = {"title": _clip(title, 250), "description": _clip(desc, 3500), "color": color,
           "footer": {"text": "Agios Bot"}, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}
    if fields:
        emb["fields"] = fields[:25]
    payload = {"username": "Agios Bot", "embeds": [emb], "allowed_mentions": {"parse": []}}
    uid = (cfg.get("discord_user_id") or "").strip()
    if mention and uid.isdigit():
        payload["content"] = f"<@{uid}>"
        payload["allowed_mentions"] = {"users": [uid]}
    _enqueue(url, payload)


def _fmt_int(n):
    try:
        return f"{int(n):,}".replace(",", ".")
    except Exception:
        return str(n)


def profile_fields(prof: dict):
    """Các ô ngắn gọn: Tên, Lv, SVIP, BP, FC."""
    prof = prof or {}
    f = []
    if prof.get("name"):
        f.append({"name": "Tên in-game", "value": str(prof["name"]), "inline": True})
    if prof.get("level") is not None:
        f.append({"name": "Lv", "value": str(prof["level"]), "inline": True})
    if prof.get("svip") is not None:
        f.append({"name": "SVIP", "value": "Có" if prof["svip"] else "Không", "inline": True})
    if prof.get("bp_text") or prof.get("bp") is not None:
        f.append({"name": "BP", "value": str(prof.get("bp_text") or _fmt_int(prof["bp"])), "inline": True})
    if prof.get("fc") is not None:
        f.append({"name": "FC", "value": _fmt_int(prof["fc"]), "inline": True})
    elif prof.get("fc_text"):
        f.append({"name": "FC", "value": str(prof["fc_text"]), "inline": True})
    if prof.get("mc") is not None:
        f.append({"name": "MC", "value": _fmt_int(prof["mc"]), "inline": True})
    for k, label in (("cup", "Cúp"), ("sp", "SP"), ("evo", "EVO"), ("icon", "ICON")):
        if prof.get(k) is not None:
            f.append({"name": label, "value": _fmt_int(prof[k]), "inline": True})
    if prof.get("event_points") is not None:
        f.append({"name": "Điểm SK", "value": _fmt_int(prof["event_points"]), "inline": True})
    if prof.get("free_turns") is not None:
        f.append({"name": "Lượt free", "value": str(prof["free_turns"]), "inline": True})
    if prof.get("phieu") is not None:
        f.append({"name": "Phiếu", "value": _fmt_int(prof["phieu"]), "inline": True})
    return f


def account_done(row: dict, cfg=None, profile=None):
    c = _cfg(cfg)
    if not c:
        return
    cfg, url = c
    mode = cfg.get("discord_mode", "each")
    ok = str(row.get("status", "")).startswith("xong")
    if mode == "summary" or (mode == "errors" and ok):
        return
    parts = []
    if row.get("matches_target"):
        parts.append(f"Trận: {row.get('matches_played', 0)}/{row['matches_target']}")
    if row.get("event"):
        parts.append(f"Sự kiện: {row['event']}")
    if row.get("note"):
        parts.append(str(row["note"]))
    _send(cfg, url, f"{'✅' if ok else '⚠️'} {row.get('acc', '?')} — {row.get('status', '')}",
          "\n".join(parts) or "—", GREEN if ok else RED, mention=not ok, fields=profile_fields(profile))


def run_summary(live: dict, mode_label: str, seconds: float, cfg=None, crashed: str = ""):
    c = _cfg(cfg)
    if not c:
        return
    cfg, url = c
    ok = [u for u, v in live.items() if v["status"].startswith("xong")]
    skipped = [u for u, v in live.items() if v["status"] in ("chưa chạy", "chờ")]
    bad = [(u, v) for u, v in live.items() if u not in ok and u not in skipped]
    mins = int(seconds // 60)
    desc = f"Chế độ: {mode_label}\nThời gian: {mins // 60} giờ {mins % 60} phút\n✅ Xong: **{len(ok)}/{len(live)}**"
    if skipped:
        desc += f"\n⏸ Chưa chạy: {len(skipped)}"
    if crashed:
        desc += f"\n🛑 App gặp lỗi: {crashed}"
    fields = []
    if bad:
        lines = [f"• **{u}**: {v['status']} — {_clip(v['note'], 120)}" for u, v in bad[:15]]
        if len(bad) > 15:
            lines.append(f"… và {len(bad) - 15} acc khác")
        fields.append({"name": f"Acc có vấn đề ({len(bad)})", "value": _clip("\n".join(lines), 1000)})
    color = GREEN if not bad and not crashed and not skipped else (RED if crashed or bad else ORANGE)
    _send(cfg, url, "📋 Tổng kết đợt chạy", desc, color, mention=bool(bad or crashed), fields=fields)


def send_test(url: str, user_id: str = "") -> str:
    """Gửi ngay (đồng bộ) một tin thử. Trả về '' nếu OK, ngược lại là lỗi."""
    if not valid_url(url):
        return "Link webhook không đúng dạng https://discord.com/api/webhooks/..."
    payload = {"username": "Agios Bot", "allowed_mentions": {"parse": []},
               "embeds": [{"title": "🔔 Kết nối thành công", "description": "Agios Bot sẽ gửi thông báo vào kênh này.",
                           "color": BLUE, "footer": {"text": "Agios Bot"}}]}
    return _post(url.strip(), payload)
