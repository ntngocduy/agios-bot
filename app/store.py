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
    "gift_svip": False,
    "gift_mail": False,
    "gift_club": False,
    "open_bp": True,             # Mở BP / Mở Star Point trong kho vật phẩm
    "open_sp": True,
    "predict": False,             # dự đoán nhanh các trận đang mở
    "codes": "",                  # code FC Online, cách nhau bằng dấu cách hoặc xuống dòng
    "browser": "msedge",
    "headless": False,
    "plan63": True,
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
        saved = _read_json(SETTINGS_FILE, {})
        if saved and not saved.get("plan63"):      # lên bản 6.3: vòng chạy rút gọn, một lần duy nhất
            saved.update(gift_svip=False, gift_mail=False, gift_club=False, open_bp=True, open_sp=True, predict=False, plan63=True)
            _write_json(SETTINGS_FILE, saved)
        s.update(saved)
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
        old = {a.get("user"): a.get("group", "") for a in _read_json(OLD_ACCOUNTS, [])}      # nhóm đã đặt ở bản 5
        user = {c["name"]: c["user"] for c in _creds() if c.get("name")}
        return [dict(a, res=res.get(a["name"], {}), group=a.get("group", old.get(a.get("new") or user.get(a["name"]), "")))
                for a in _read_json(ACCOUNTS_FILE, [])]


def merge_scan(idx: int, found: list):
    """Cập nhật acc của bot idx theo danh sách vừa quét; giữ số trận / bật tắt. Acc không còn trong agios thì đánh dấu."""
    with _lock:
        cur = _read_json(ACCOUNTS_FILE, [])
        by = {a["name"]: a for a in cur}
        names = {f["name"] for f in found}
        for a in cur:
            if a["bot"] == idx:
                a["gone"] = a["name"] not in names and not cred_for(a)
        for f in found:
            a = by.get(f["name"])
            if not a:
                a = {"name": f["name"], "enabled": True, "matches": None}
                cur.append(a)
            a.update(bot=idx, gone=False)
            if f.get("level"):
                a["level"] = f["level"]
        _write_json(ACCOUNTS_FILE, cur)


# --- tài khoản Garena để lấy sso_key (mật khẩu mã hóa theo tài khoản Windows, chỉ dùng cho nút Chép)
CREDS_FILE = DATA / "garena_logins.json"
OLD_ACCOUNTS = DATA / "accounts.json"      # danh sách của bản 5 trở về trước


def _creds() -> list:
    if not CREDS_FILE.exists():
        old = [a for a in _read_json(OLD_ACCOUNTS, []) if a.get("user")]
        _write_json(CREDS_FILE, [{"user": a["user"], "pass": a.get("pass", ""), "c2": a.get("c2", ""), "bot": 0 if i < (len(old) + 1) // 2 else 1, "name": ""} for i, a in enumerate(old)])
    return _read_json(CREDS_FILE, [])


def _group_of(c: dict, accs: list, old: dict) -> str:
    """Nhóm của một tài khoản: theo acc đang chạy, rồi nhóm đặt lúc nhập, rồi nhóm ở bản 5."""
    a = next((a for a in accs if a.get("new") == c["user"] or (c.get("name") and a["name"] == c["name"])), {})
    return a.get("group", c.get("group", old.get(c["user"], "")))


def list_creds() -> list:
    with _lock:
        accs = _read_json(ACCOUNTS_FILE, [])
        old = {a.get("user"): a.get("group", "") for a in _read_json(OLD_ACCOUNTS, [])}
        gone = {a["name"] for a in accs if a.get("gone")}
        return [{"user": c["user"], "bot": c["bot"], "name": c.get("name", ""), "gone": (c.get("name") or c["user"]) in gone, "key": bool(c.get("key")),
                 "group": _group_of(c, accs, old)} for c in _creds()]


def import_creds(text: str, bot: int, group: str = "") -> dict:
    """bot: 0, 1, hoặc -1 = chia đều hai bot."""
    n = bad = 0
    moved = set()
    with _lock:
        cur = _creds()
        by = {c["user"]: c for c in cur}
        for line in text.splitlines():
            if not line.strip():
                continue
            p = [x.strip() for x in re.split(r"[|\t]" if re.search(r"[|\t]", line) else r"\s+", line.strip())]
            if len(p) < 3 or not p[0] or not p[1] or not re.fullmatch(r"\d{4}", p[2]):
                bad += 1
                continue
            c = by.get(p[0])
            if not c:
                c = by[p[0]] = {"user": p[0], "name": ""}
                cur.append(c)
            c.update({"pass": secure.encrypt(p[1]), "c2": secure.encrypt(p[2]), "bot": bot if bot >= 0 else c.get("bot", n % 2)})
            if group.strip():
                c["group"] = group.strip()[:40]
                moved.add(p[0])
            n += 1
        _write_json(CREDS_FILE, cur)
        fixed = {c.get("name") or c["user"] for c in cur if c.get("key") and any(c["user"] == re.split(r"[|\t\s]", l.strip())[0] for l in text.splitlines())}
        acc = _read_json(ACCOUNTS_FILE, [])
        for a in acc:                       # nhập lại mật khẩu cấp 2 đúng thì cho chạy lại với key đang có
            if a["name"] in fixed:
                a["gone"] = False
            if a.get("new") in moved or any(c["user"] in moved and c.get("name") == a["name"] for c in cur):
                a["group"] = group.strip()[:40]
        _write_json(ACCOUNTS_FILE, acc)
    return {"ok": n > 0, "added": n, "bad": bad, "error": "" if n else "Không đọc được dòng nào. Mỗi dòng: tài khoản|mật khẩu|mật khẩu cấp 2 (4 số)"}


def cred_secret(user: str, what: str) -> str:
    c = next((c for c in _creds() if c["user"] == user), None)
    if not c or what not in ("user", "pass", "c2"):
        return ""
    return c["user"] if what == "user" else secure.decrypt(c.get(what, ""))


def edit_cred(user: str, ch: dict):
    with _lock:
        cur = _creds()
        if ch.get("remove"):
            cur = [c for c in cur if c["user"] != user]
        for c in cur:
            if c["user"] == user and "group" in ch:
                c["group"] = " ".join(str(ch["group"] or "").split())[:40]
                acc = _read_json(ACCOUNTS_FILE, [])
                for a in acc:
                    if a["name"] == (c.get("name") or user):
                        a["group"] = c["group"]
                _write_json(ACCOUNTS_FILE, acc)
            if c["user"] == user and ch.get("bot") in (0, 1):
                c["bot"] = ch["bot"]
                acc = _read_json(ACCOUNTS_FILE, [])
                for a in acc:
                    if a["name"] == (c.get("name") or user):
                        a["bot"] = ch["bot"]
                _write_json(ACCOUNTS_FILE, acc)
        _write_json(CREDS_FILE, cur)


def save_key(user: str, key: str) -> str:
    """Lưu sso_key người dùng vừa chép. Trả về lỗi ('' nếu xong). Acc chưa biết tên HLV thì tạm dùng tên đăng nhập."""
    key = key.strip()
    if not re.fullmatch(r"[\x21-\x7e]{24,600}", key):
        return "Bộ nhớ tạm không phải sso_key. Hãy chép đúng ô sso_key trên agios."
    with _lock:
        cur = _creds()
        c = next((c for c in cur if c["user"] == user), None)
        if not c:
            return "Không có acc này."
        if any(x["user"] != user and x.get("key") and secure.decrypt(x["key"]) == key for x in cur):
            return "Đây là key của acc trước. Đợi agios hiện key mới rồi chép lại."
        c.update(key=secure.encrypt(key), key_time=datetime.now().strftime("%H:%M %d/%m"))
        _write_json(CREDS_FILE, cur)
        acc = _read_json(ACCOUNTS_FILE, [])
        a = next((a for a in acc if a["name"] == (c.get("name") or user)), None)
        if not a:
            old = {o.get("user"): o.get("group", "") for o in _read_json(OLD_ACCOUNTS, [])}
            a = {"name": c.get("name") or user, "enabled": True, "matches": None, "group": _group_of(c, [], old), **({} if c.get("name") else {"new": user})}
            acc.append(a)
        a.update(bot=c["bot"], gone=False)
        _write_json(ACCOUNTS_FILE, acc)
        return ""


def cred_for(acc: dict):
    c = next((c for c in _creds() if c["user"] == acc.get("new") or (c.get("name") and c["name"] == acc["name"])), None)
    return {"user": c["user"], "c2": secure.decrypt(c.get("c2", "")), "key": secure.decrypt(c["key"])} if c and c.get("key") and c.get("c2") else None


def link_cred(user: str, name: str, idx: int) -> dict:
    """Lần đầu acc `user` vào được bot với tên HLV `name`: đổi tên tạm thành tên thật."""
    with _lock:
        cur = _creds()
        for c in cur:
            if c["user"] == user:
                c.update(name=name, bot=idx)
        _write_json(CREDS_FILE, cur)
        acc = _read_json(ACCOUNTS_FILE, [])
        tmp = next((a for a in acc if a.get("new") == user), {"enabled": True, "matches": None})
        a = next((a for a in acc if a["name"] == name and not a.get("new")), None)
        if a:
            acc = [x for x in acc if x is not tmp]
        else:
            a = tmp
            if a not in acc:
                acc.append(a)
            a["name"] = name
            a.pop("new", None)
        a.update(bot=idx, gone=False)
        _write_json(ACCOUNTS_FILE, acc)
        return dict(a)


def mark_gone(name: str):
    with _lock:
        acc = _read_json(ACCOUNTS_FILE, [])
        for a in acc:
            if a["name"] == name:
                a["gone"] = True
        _write_json(ACCOUNTS_FILE, acc)


def edit_account(name, ch: dict):
    """name: một tên, danh sách tên, hoặc '*' = tất cả."""
    with _lock:
        cur = _read_json(ACCOUNTS_FILE, [])
        pick = {a["name"] for a in cur} if name == "*" else set(name if isinstance(name, list) else [name])
        if ch.get("remove"):
            cur = [a for a in cur if a["name"] not in pick]
        for a in cur:
            if a["name"] not in pick:
                continue
            if "enabled" in ch:
                a["enabled"] = bool(ch["enabled"])
            if "group" in ch:
                a["group"] = " ".join(str(ch["group"] or "").split())[:40]
            if "matches" in ch:
                n = str(ch["matches"] or "").strip()
                a["matches"] = min(99, int(n)) if n.isdigit() and int(n) > 0 else None
        _write_json(ACCOUNTS_FILE, cur)
        if ch.get("bot") in (0, 1):       # chuyển bot: chỉ acc có key trong app, vì bot kia không nhớ sẵn acc này
            creds, moved = _creds(), 0
            for a in cur:
                c = next((c for c in creds if c["user"] == a.get("new") or (c.get("name") and c["name"] == a["name"])), None)
                if a["name"] in pick and c and c.get("key"):
                    a["bot"] = c["bot"] = ch["bot"]
                    moved += 1
            _write_json(CREDS_FILE, creds)
            _write_json(ACCOUNTS_FILE, cur)
            return moved
        return len(pick)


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


# ------------------------------------------------------------------ code đã nhập
def codes_todo(name: str, text: str) -> list:
    done = _read_json(DATA / "codes.json", {})
    return [c for c in dict.fromkeys(re.findall(r"[A-Za-z0-9]{6,30}", text or "")) if name not in done.get(c, [])]


def code_done(name: str, code: str):
    with _lock:
        d = _read_json(DATA / "codes.json", {})
        d.setdefault(code, []).append(name)
        _write_json(DATA / "codes.json", d)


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
