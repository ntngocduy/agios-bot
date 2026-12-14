"""Bóc danh sách 'lịch sử nổ / người trúng' từ chữ trên trang hoặc JSON (đoán theo tên khoá). Chỉ đọc."""
import re
from datetime import datetime, timedelta

_ROW = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)\s+([\d][\d.,]*)\s*FC\s*(.*)$", re.I)
_GAP = re.compile(r"\s+([\d.,]+\s*(?:phút|giây|giờ|p|s))\s*$|\s+[—–-]\s*$", re.I)


def _amt(txt):
    d = re.sub(r"[^\d]", "", txt or "")
    return int(d) if d else 0


def _stamp(hms, now=None):
    now = now or datetime.now()
    parts = [int(x) for x in hms.split(":")]
    t = now.replace(hour=parts[0], minute=parts[1], second=parts[2] if len(parts) > 2 else 0, microsecond=0)
    if t > now + timedelta(minutes=10):
        t -= timedelta(days=1)
    return t


def parse_text_rows(text, now=None):
    """Dòng kiểu 'HH:MM:SS<tab/khoảng trắng>16.478 FC<...>Tên<...>15,4 phút' -> [{ts,time,level,winner}]"""
    out = []
    for line in (text or "").splitlines():
        line = re.sub(r"[\t ]{1,}", " ", line).strip()
        m = _ROW.match(line)
        if not m:
            continue
        level = _amt(m.group(2))
        if not 1000 <= level <= 5_000_000:
            continue
        rest = _GAP.sub("", m.group(3)).strip()
        t = _stamp(m.group(1), now)
        out.append({"ts": t.timestamp(), "time": t.strftime("%Y-%m-%d %H:%M:%S"), "level": level, "winner": rest[:60] or "—"})
    return out


_NAME = re.compile(r"name|user|nick|winner|player|account|ten|nguoi", re.I)
_AMT = re.compile(r"fc|amount|prize|reward|value|jackpot|level|money|gia", re.I)
_TIME = re.compile(r"time|date|created|at$|ts$|when|gio|ngay", re.I)


def _to_ts(v):
    if isinstance(v, (int, float)) and v > 1e9:
        return float(v) / (1000 if v > 1e12 else 1)
    if isinstance(v, str):
        for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M:%S", "%H:%M:%S"):
            try:
                d = datetime.strptime(v[:19], f)
                return (_stamp(v[:8]) if f == "%H:%M:%S" else d).timestamp()
            except Exception:
                pass
    return None


def find_win_lists(data, depth=0):
    """Tìm mảng object có (tên, số FC, thời gian) trong JSON bất kỳ."""
    out = []
    if depth > 6:
        return out
    if isinstance(data, dict):
        for v in data.values():
            out += find_win_lists(v, depth + 1)
    elif isinstance(data, list):
        for it in data[:300]:
            if isinstance(it, dict):
                nk = next((k for k, v in it.items() if _NAME.search(k) and isinstance(v, str) and v.strip()), None)
                ak = next((k for k, v in it.items() if _AMT.search(k) and (isinstance(v, (int, float)) or (isinstance(v, str) and re.search(r"\d", v))) and not isinstance(v, bool)), None)
                tk = next((k for k, v in it.items() if _TIME.search(k) and _to_ts(v) is not None), None)
                if nk and ak and tk:
                    lvl = _amt(str(it[ak]))
                    ts = _to_ts(it[tk])
                    if 1000 <= lvl <= 5_000_000 and ts:
                        out.append({"ts": ts, "time": datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S"), "level": lvl, "winner": str(it[nk])[:60]})
                        continue
            out += find_win_lists(it, depth + 1)
    return out
