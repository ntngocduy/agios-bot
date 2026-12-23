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
PROFILES_FILE = DATA / "profiles.json"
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
    "update_repo": "ntngocduy/agios-bot",            # dạng  chu-so-huu/ten-kho
    "update_api_base": "https://api.github.com",
    "github_token": "",
    "auto_check_updates": True,
    "discord_enabled": False,
    "discord_webhook": "",
    "discord_mode": "each",       # each | errors | summary
    "discord_user_id": "",        # ID Discord để được @ khi có lỗi (tùy chọn)
    "event_share": True,          # bấm SHARE MISSION để nhận lượt chơi miễn phí khi kiểm tra
    "sso_url": "https://account.garena.com/",   # trang để lấy sso_key
    "manage_claims": True,       # sau GLXH: Nhận SVIP / Hộp thư / Điểm CLB ở Quản Lý Cầu Thủ
    "manage_svip": True, "manage_mail": True, "manage_club": True,
    "event_after_cycle": False,  # đọc FC/MC ở trang sự kiện chính thức sau mỗi acc (dễ bị Garena chặn): mặc định TẮT, FC/MC lấy từ thanh trên của bot
    "gala_url": "https://gala.fconline.garena.vn/",
    "gala_choices": [],          # 10 lựa chọn (mỗi hạng mục 1 đề cử)
    "welcomed": False,           # đã xem màn hình chào lần đầu
    "jp_auto": True,             # tự theo dõi quỹ JP khi mở app
    "jp_user": "",               # acc đăng nhập để xem (trống = không đăng nhập)
    "jp_interval": 1,
    "jp_hunt_acc": "",           # acc dùng để săn JP (bắt buộc)
    "jp_hunt_btn": r"CHƠI.*FC|QUAY.*FC|miễn phí",   # mẫu chữ của nút quay (có ghi giá FC)
    "jp_hunt_start": 12000,      # chỉ quay khi quỹ >= số này
    "jp_hunt_budget": 1000,      # tối đa FC được dùng trong 1 phiên săn
    "jp_hunt_reserve": 0,        # luôn giữ lại tối thiểu bấy nhiêu FC
    "jp_hunt_delay": 2,          # giây nghỉ giữa các lượt
    "jp_hunt_max_spins": 50,
    "jp_hunt_free": True,        # dùng lượt miễn phí khi quỹ vào vùng
    "jp_hunt_live": False,       # False = thử nghiệm, không bấm
    "check_workers": 3,           # số acc kiểm tra FC/MC cùng lúc
    "event_url": "",              # trang sự kiện có ô FC/MC (đọc số dư ở cuối mỗi acc)
    "extra_bots": [],             # các tài khoản bot agios thêm: [{"user":..., "pass": <mã hóa>}]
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
            if k == "gala_choices":
                s[k] = [str(x).strip()[:80] for x in (v or [])][:10]
                continue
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
        profs = get_profiles()
        for a in _load_accounts():
            item = {"user": a["user"], "group": a.get("group", ""), "enabled": a.get("enabled", True),
                    "profile": profs.get(a["user"], {}), "matches": a.get("matches") or None}
            if reveal:
                item["pass"] = secure.decrypt(a.get("pass", ""))
                item["c2"] = secure.decrypt(a.get("c2", ""))
                item["sso"] = secure.decrypt(a.get("sso", ""))
                item["use_sso"] = bool(a.get("use_sso"))
            else:
                item["has_sso"] = bool(a.get("sso"))
                item["use_sso"] = bool(a.get("use_sso"))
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
            sso = str(it.get("sso", "") or "").strip()
            clear_sso = bool(it.get("clear_sso"))
            new.append({
                "user": user,
                "pass": secure.encrypt(pw) if pw else prev.get("pass", ""),
                "c2": secure.encrypt(c2) if c2 else prev.get("c2", ""),
                **({"sso": secure.encrypt(sso)} if sso else ({"sso": prev["sso"]} if prev.get("sso") and not clear_sso else {})),
                **({"use_sso": True} if prev.get("use_sso") and not clear_sso else {}),
                "group": str(it.get("group") or f"Đợt {i // 10 + 1}").strip(),
                "enabled": bool(it.get("enabled", True)),
                **({"matches": prev["matches"]} if prev.get("matches") else {}),
            })
        _write_json(ACCOUNTS_FILE, new)
    return list_accounts()


def set_matches(user: str, n):
    """Đặt số trận GLXH riêng cho 1 acc (rỗng/0 = dùng số trận chung hoặc ngẫu nhiên)."""
    with _lock:
        cur = _load_accounts()
        for a in cur:
            if a["user"] == user:
                try:
                    n = int(str(n).strip() or 0)
                except ValueError:
                    raise ValueError("Số trận phải là số nguyên")
                if n > 0:
                    a["matches"] = min(n, 99)
                else:
                    a.pop("matches", None)
                _write_json(ACCOUNTS_FILE, cur)
                return a.get("matches")
        raise ValueError("Không có acc này")


def set_sso(user: str, key: str, use: bool = True):
    with _lock:
        cur = _load_accounts()
        for a in cur:
            if a["user"] == user:
                a["sso"] = secure.encrypt(key)
                if use:
                    a["use_sso"] = True
                _write_json(ACCOUNTS_FILE, cur)
                return True
    return False


def set_use_sso(user: str, on: bool = True):
    """Nhớ acc này bị Garena yêu cầu xác minh -> lần sau đăng nhập thẳng bằng sso_key."""
    with _lock:
        cur = _load_accounts()
        for a in cur:
            if a["user"] == user:
                if on:
                    a["use_sso"] = True
                else:
                    a.pop("use_sso", None)
                _write_json(ACCOUNTS_FILE, cur)
                return


def import_accounts(text: str) -> dict:
    """Nhận dòng dạng  user|mật khẩu|C2  hoặc  user|mật khẩu|C2|sso_key  (cách nhau bằng | hoặc tab; dấu phẩy/chấm phẩy nếu dòng không có |)."""
    added = updated = skipped = 0
    with _lock:
        cur = _load_accounts()
        idx = {a["user"]: a for a in cur}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.lower().startswith("garena_user"):
                continue
            parts = [p.strip() for p in re.split(r"[|\t]" if ("|" in line or "\t" in line) else r"[,;]", line)]
            if len(parts) == 2 and parts[0] in idx and len(parts[1]) >= 30:   # "user|sso_key": chỉ cập nhật sso_key
                idx[parts[0]]["sso"] = secure.encrypt(parts[1])
                updated += 1
                continue
            if len(parts) < 3 or not parts[0]:
                skipped += 1
                continue
            user, pw, c2 = parts[0], parts[1], parts[2]
            sso = parts[3] if len(parts) > 3 else ""
            if user in idx:
                idx[user]["pass"] = secure.encrypt(pw)
                idx[user]["c2"] = secure.encrypt(c2)
                if sso:
                    idx[user]["sso"] = secure.encrypt(sso)
                updated += 1
            else:
                a = {"user": user, "pass": secure.encrypt(pw), "c2": secure.encrypt(c2),
                     **({"sso": secure.encrypt(sso)} if sso else {}),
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
        if r.get("date") == today and r.get("mode") not in ("fc", "info"):  # lần cập nhật nhanh không tính là xong chu kỳ
            out[r["acc"]] = r
    return out


# ------------------------------------------------------------------ giới hạn đổi acc
def _switch_file(idx: int = 0) -> Path:
    return SWITCH_FILE if idx == 0 else DATA / f"switch_state_{idx + 1}.json"


def load_switch_state(idx: int = 0) -> dict:
    return _read_json(_switch_file(idx), {})


def save_switch_state(d: dict, idx: int = 0):
    with _lock:
        _write_json(_switch_file(idx), d)


# ------------------------------------------------------------------ hồ sơ acc (lv, tên, BP, FC, SVIP...)
PROFILE_FIELDS = ("name", "level", "svip", "bp", "bp_text", "fc", "fc_text", "mc", "mc_text", "event_points", "free_turns", "fc_src", "phieu",
                  "evo", "icon", "cup", "sp")


def get_profiles() -> dict:
    profs = _read_json(PROFILES_FILE, {})
    for p in profs.values():  # FC đọc nhầm ở bản cũ (không có nguồn "event") thì bỏ
        if p.get("fc_src") not in ("event", "bot"):
            for k in ("fc", "fc_text", "fc_updated"):
                p.pop(k, None)
    return profs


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


def update_profile(user: str, data: dict):
    """Ghi đè từng trường có giá trị (trường None/rỗng thì giữ giá trị cũ)."""
    with _lock:
        profs = get_profiles()
        p = profs.get(user, {})
        for k in PROFILE_FIELDS:
            v = data.get(k)
            if v is None or v == "":
                continue
            p[k] = v
        p["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        if data.get("fc") is not None:
            p["fc_updated"] = p["updated"]
        profs[user] = p
        _write_json(PROFILES_FILE, profs)
        return p


def set_profile_manual(user: str, fc=None, level=None):
    """Người dùng tự sửa FC / cấp trên giao diện."""
    with _lock:
        profs = get_profiles()
        p = profs.get(user, {})
        if fc is not None:
            if str(fc).strip() == "":
                p.pop("fc", None); p.pop("fc_text", None)
            else:
                n = parse_amount(fc)
                if n is None:
                    raise ValueError("FC phải là số (ví dụ 1234567 hoặc 1.2M)")
                p["fc"], p["fc_text"] = n, str(fc).strip()
                p["fc_updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        if level is not None:
            if str(level).strip() == "":
                p.pop("level", None)
            else:
                p["level"] = int(str(level).strip())
        profs[user] = p
        _write_json(PROFILES_FILE, profs)
        return p
