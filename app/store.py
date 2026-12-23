"""Lưu trữ dữ liệu người dùng (tách khỏi thư mục code nên cập nhật app không mất dữ liệu)."""
import csv
import json
import os
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

import secure

_lock = threading.RLock()


def data_dir() -> Path:
    env = os.environ.get("AGIOS_DATA")
    if env:
        p = Path(env)
    elif sys.platform == "win32":
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AgiosBot" / "data"
    else:
        p = Path.home() / ".agiosbot" / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


DATA = data_dir()
SETTINGS_FILE = DATA / "settings.json"
ACCOUNTS_FILE = DATA / "saved_accounts.json"   # danh sách Acc đã lưu của agios (không có mật khẩu)
RESULTS_FILE = DATA / "results.csv"
SWITCH_FILE = DATA / "switch_state.json"
PROFILES_FILE = DATA / "resources.json"
JP_FILE = DATA / "jackpot.json"
PROFILE_DIR = DATA / "profile"
DEBUG_DIR = DATA / "debug"

RESULT_FIELDS = ["date", "time", "acc", "mode", "matches_target", "matches_played", "event", "status", "note"]

SECRET_KEYS = ("agios_pass", "github_token", "discord_webhook")

DEFAULT_SETTINGS = {
    "base_url": "https://agios.top/",
    "agios_user": "",
    "agios_pass": "",
    "extra_bots": [],
    "matches": 5,                 # số trận chung (acc có số riêng thì dùng số riêng)
    "minutes_per_match": 20,
    "poll_seconds": 10,
    "switch_minutes": 5,          # agios: VIP 5 phút, thường 30 phút giữa 2 lần đổi acc
    "gift_svip": True,
    "gift_mail": True,
    "gift_club": True,
    "browser": "msedge",
    "headless": False,
    "welcomed": False,
    "update_repo": "ntngocduy/agios-bot",
    "update_api_base": "https://api.github.com",
    "github_token": "",
    "auto_check_updates": True,
    "discord_enabled": False,
    "discord_webhook": "",
    "discord_mode": "each",
    "discord_user_id": "",
}


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ cài đặt
def get_settings(decrypt=True) -> dict:
    with _lock:
        s = dict(DEFAULT_SETTINGS)
        s.update(_read_json(SETTINGS_FILE, {}))
        if decrypt:
            for k in SECRET_KEYS:
                s[k] = secure.decrypt(s.get(k, ""))
            s["extra_bots"] = [{"user": b.get("user", ""), "pass": secure.decrypt(b.get("pass", ""))}
                               for b in (s.get("extra_bots") or []) if isinstance(b, dict)]
        return s


def public_settings() -> dict:
    s = get_settings(decrypt=False)
    for k in SECRET_KEYS:
        s[k + "_set"] = bool(s.get(k))
        s[k] = ""
    s["extra_bots"] = [{"user": b.get("user", ""), "pass_set": bool(b.get("pass"))}
                       for b in (s.get("extra_bots") or []) if isinstance(b, dict)]
    return s


def get_bots(cfg: dict) -> list:
    """Danh sách bot agios sẽ chạy: bot 1 (cài đặt chính) + các bot thêm. Cần cfg đã giải mã."""
    bots = [{"user": cfg.get("agios_user", ""), "pass": cfg.get("agios_pass", "")}]
    for b in cfg.get("extra_bots") or []:
        if b.get("user") and b.get("pass"):
            bots.append({"user": b["user"], "pass": b["pass"]})
    return bots


def profile_dir(idx: int = 0) -> Path:
    return PROFILE_DIR if idx == 0 else DATA / f"profile_bot{idx + 1}"


def save_settings(changes: dict) -> dict:
    with _lock:
        s = get_settings(decrypt=False)
        if "extra_bots" in changes:
            old = {b.get("user"): b.get("pass", "") for b in (s.get("extra_bots") or []) if isinstance(b, dict)}
            main_user = str(changes.get("agios_user", s.get("agios_user", ""))).strip()
            out, seen = [], {main_user}
            for b in (changes.get("extra_bots") or [])[:9]:
                u = str(b.get("user", "")).strip()
                if not u or u in seen:
                    continue
                seen.add(u)
                pw = str(b.get("pass", "") or "")
                out.append({"user": u, "pass": secure.encrypt(pw) if pw else old.get(u, "")})
            s["extra_bots"] = out
        for k, v in changes.items():
            if k not in DEFAULT_SETTINGS or k == "extra_bots":
                continue
            if k in SECRET_KEYS:
                if v:  # để trống = giữ nguyên
                    s[k] = secure.encrypt(str(v))
                continue
            default = DEFAULT_SETTINGS[k]
            if isinstance(default, bool):
                s[k] = bool(v)
            elif isinstance(default, int):
                s[k] = max(0, int(v))
            elif isinstance(default, list):
                s[k] = [max(0, int(x)) for x in v][:2]
            else:
                s[k] = str(v).strip()
        s["matches"] = min(99, max(1, s["matches"]))
        _write_json(SETTINGS_FILE, s)
    return public_settings()


# ------------------------------------------------------------------ acc (đọc từ "Acc đã lưu" của agios)
def list_accounts() -> list:
    with _lock:
        res = _read_json(PROFILES_FILE, {})
        return [dict(a, res=res.get(a["name"], {})) for a in _read_json(ACCOUNTS_FILE, [])]


def merge_scan(idx: int, found: list):
    """Cập nhật acc của bot idx theo danh sách vừa quét; giữ số trận / bật tắt. Acc không còn trong agios thì đánh dấu."""
    with _lock:
        cur = _read_json(ACCOUNTS_FILE, [])
        by = {a["name"]: a for a in cur}
        names = {f["name"] for f in found}
        for a in cur:
            if a["bot"] == idx:
                a["gone"] = a["name"] not in names
        for f in found:
            a = by.get(f["name"])
            if not a:
                a = {"name": f["name"], "enabled": True, "matches": None}
                cur.append(a)
            a.update(bot=idx, gone=False)
            if f.get("level"):
                a["level"] = f["level"]
        _write_json(ACCOUNTS_FILE, cur)


def edit_account(name: str, ch: dict):
    with _lock:
        cur = _read_json(ACCOUNTS_FILE, [])
        if ch.get("remove"):
            cur = [a for a in cur if a["name"] != name]
        for a in cur:
            if a["name"] == name or name == "*":
                if "enabled" in ch:
                    a["enabled"] = bool(ch["enabled"])
                if "matches" in ch:
                    n = str(ch["matches"] or "").strip()
                    a["matches"] = min(99, int(n)) if n.isdigit() and int(n) > 0 else None
        _write_json(ACCOUNTS_FILE, cur)


# ------------------------------------------------------------------ kết quả
def append_result(row: dict):
    with _lock:
        new = not RESULTS_FILE.exists()
        with open(RESULTS_FILE, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=RESULT_FIELDS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerow(row)


def read_results(limit=500) -> list:
    with _lock:
        if not RESULTS_FILE.exists():
            return []
        with open(RESULTS_FILE, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    return rows[-limit:][::-1]


def today_status() -> dict:
    """acc -> dòng kết quả mới nhất trong hôm nay."""
    today = datetime.now().strftime("%Y-%m-%d")
    out = {}
    for r in reversed(read_results(5000)):  # từ cũ tới mới
        if r.get("date") == today and r.get("mode") not in ("fc", "info"):  # lần cập nhật nhanh không tính là xong chu kỳ
            out[r["acc"]] = r
    return out


# ------------------------------------------------------------------ giới hạn đổi acc
def load_switch(idx: int) -> dict:
    return _read_json(DATA / f"switch_{idx + 1}.json", {})


def save_switch(idx: int, name: str, t: float):
    _write_json(DATA / f"switch_{idx + 1}.json", {"name": name, "t": t})


# ------------------------------------------------------------------ tài nguyên + quỹ JP
def parse_amount(text):
    """'66.948M' -> 66948000 ; '1,234,567' -> 1234567 ; '12.5K' -> 12500. Không hiểu thì trả None."""
    t = str(text or "").strip().upper().replace(" ", "")
    m = re.fullmatch(r"(\d[\d.,]*?)([KMB]?)", t)
    if not m:
        return None
    num, unit = m.group(1), m.group(2)
    if unit:
        if "," in num and "." not in num and num.count(",") == 1:
            num = num.replace(",", ".")
        else:
            num = num.replace(",", "")
        try:
            return int(round(float(num) * {"K": 1e3, "M": 1e6, "B": 1e9}[unit]))
        except ValueError:
            return None
    digits = re.sub(r"[.,]", "", num)
    return int(digits) if digits.isdigit() else None


def save_resources(name: str, r: dict):
    with _lock:
        d = _read_json(PROFILES_FILE, {})
        d[name] = dict(d.get(name, {}), **{k: v for k, v in r.items() if v is not None}, name=name, updated=datetime.now().strftime("%H:%M %d/%m"))
        _write_json(PROFILES_FILE, d)
        return d[name]


def get_resources() -> dict:
    return _read_json(PROFILES_FILE, {})


def save_jp(d: dict):
    """Gộp lịch sử nổ (không trùng), giữ số liệu mới nhất."""
    with _lock:
        old = _read_json(JP_FILE, {})
        wins = {(w["time"], w["winner"]): w for w in old.get("wins", [])}
        wins.update({(w["time"], w["winner"]): w for w in d.get("wins", [])})
        keep = d if d.get("pool") else old
        _write_json(JP_FILE, dict(keep, wins=sorted(wins.values(), key=lambda w: w["time"], reverse=True)[:20000]))


def get_jp() -> dict:
    return _read_json(JP_FILE, {"wins": []})
