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
ACCOUNTS_FILE = DATA / "accounts.json"
RESULTS_FILE = DATA / "results.csv"
SWITCH_FILE = DATA / "switch_state.json"
PROFILE_DIR = DATA / "profile"
DEBUG_DIR = DATA / "debug"

RESULT_FIELDS = ["date", "time", "acc", "mode", "matches_target", "matches_played", "event", "status", "note"]

SECRET_KEYS = ("agios_pass", "github_token", "discord_webhook")

DEFAULT_SETTINGS = {
    "base_url": "https://agios.top/",
    "agios_user": "",
    "agios_pass": "",
    "matches_min": 5,
    "matches_max": 8,
    "minutes_per_match": 20,
    "poll_seconds": 15,
    "pause_between_accounts": [5, 15],
    "garena_switch_seconds": 305,
    "rate_limit_wait_seconds": 310,
    "browser": "msedge",          # msedge | chrome | chromium
    "headless": False,
    "default_mode": "full",       # full | gifts
    "update_repo": "",            # dạng  chu-so-huu/ten-kho
    "update_api_base": "https://api.github.com",
    "github_token": "",
    "auto_check_updates": True,
    "discord_enabled": False,
    "discord_webhook": "",
    "discord_mode": "each",       # each | errors | summary
    "discord_user_id": "",        # ID Discord để được @ khi có lỗi (tùy chọn)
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
        return s


def public_settings() -> dict:
    s = get_settings(decrypt=False)
    for k in SECRET_KEYS:
        s[k + "_set"] = bool(s.get(k))
        s[k] = ""
    return s


def save_settings(changes: dict) -> dict:
    with _lock:
        s = get_settings(decrypt=False)
        for k, v in changes.items():
            if k not in DEFAULT_SETTINGS:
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
        if s["matches_min"] > s["matches_max"]:
            s["matches_min"], s["matches_max"] = s["matches_max"], s["matches_min"]
        _write_json(SETTINGS_FILE, s)
    return public_settings()


# ------------------------------------------------------------------ tài khoản
def _load_accounts() -> list:
    return _read_json(ACCOUNTS_FILE, [])


def list_accounts(reveal=False) -> list:
    with _lock:
        out = []
        for a in _load_accounts():
            item = {"user": a["user"], "group": a.get("group", ""), "enabled": a.get("enabled", True)}
            if reveal:
                item["pass"] = secure.decrypt(a.get("pass", ""))
                item["c2"] = secure.decrypt(a.get("c2", ""))
            else:
                item["has_pass"] = bool(a.get("pass"))
                item["has_c2"] = bool(a.get("c2"))
            out.append(item)
        return out


def save_accounts(items: list) -> list:
    """Ghi đè cả danh sách. Mật khẩu để trống = giữ mật khẩu cũ của acc cùng tên."""
    with _lock:
        old = {a["user"]: a for a in _load_accounts()}
        new, seen = [], set()
        for i, it in enumerate(items):
            user = str(it.get("user", "")).strip()
            if not user or user in seen:
                continue
            seen.add(user)
            prev = old.get(user, {})
            pw = str(it.get("pass", "") or "")
            c2 = str(it.get("c2", "") or "")
            new.append({
                "user": user,
                "pass": secure.encrypt(pw) if pw else prev.get("pass", ""),
                "c2": secure.encrypt(c2) if c2 else prev.get("c2", ""),
                "group": str(it.get("group") or f"Đợt {i // 10 + 1}").strip(),
                "enabled": bool(it.get("enabled", True)),
            })
        _write_json(ACCOUNTS_FILE, new)
    return list_accounts()


def import_accounts(text: str) -> dict:
    """Nhận dòng dạng  user|mật khẩu|C2  (hoặc cách nhau bằng dấu phẩy / tab)."""
    added = updated = skipped = 0
    with _lock:
        cur = _load_accounts()
        idx = {a["user"]: a for a in cur}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.lower().startswith("garena_user"):
                continue
            parts = [p.strip() for p in re.split(r"[|\t,;]", line)]
            if len(parts) < 3 or not parts[0]:
                skipped += 1
                continue
            user, pw, c2 = parts[0], parts[1], parts[2]
            if user in idx:
                idx[user]["pass"] = secure.encrypt(pw)
                idx[user]["c2"] = secure.encrypt(c2)
                updated += 1
            else:
                a = {"user": user, "pass": secure.encrypt(pw), "c2": secure.encrypt(c2),
                     "group": f"Đợt {len(cur) // 10 + 1}", "enabled": True}
                cur.append(a)
                idx[user] = a
                added += 1
        _write_json(ACCOUNTS_FILE, cur)
    return {"added": added, "updated": updated, "skipped": skipped}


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
        if r.get("date") == today:
            out[r["acc"]] = r
    return out


# ------------------------------------------------------------------ giới hạn đổi acc
def load_switch_state() -> dict:
    return _read_json(SWITCH_FILE, {})


def save_switch_state(d: dict):
    _write_json(SWITCH_FILE, d)
