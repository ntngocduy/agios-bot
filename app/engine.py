"""Engine điều khiển trang bot agios.top bằng Playwright (trình duyệt Edge/Chrome có sẵn trên máy).

Mỗi acc: đăng nhập Garena + C2 -> (Auto GLXH: Leo rank, "Theo số trận") -> Sự kiện -> đăng xuất.
Tất cả lời gọi Playwright phải nằm trong cùng một luồng (luồng chạy engine).
"""
import random
import json
import re
import time
from datetime import datetime

import jpparse
import store

READY = "Bot đang sẵn sàng"
LOGIN_BTN = "Đăng nhập Garena & C2"
LOGIN_FORM = "form:has(button.login-submit)"   # hộp đăng nhập Garena (cả 3 ô đều là type=text)
RATE_RE = re.compile(r"Mỗi\s*\d+\s*phút chỉ được đổi", re.I)
VERIFY_RE = re.compile(r"YÊU\s*CẦU\s*XÁC\s*MINH", re.I)   # "GARENA ĐANG YÊU CẦU XÁC MINH TÀI KHOẢN NÀY"

HINTS = [
    ("chưa được cập nhật", "Acc cần vào game FC Online 1 lần để cập nhật mùa giải GLXH, rồi chạy lại."),
    ("sai tên đăng nhập hoặc mật khẩu bot", "Kiểm tra tài khoản bot ở tab Cài đặt."),
    ("đăng nhập garena thất bại", "Kiểm tra mật khẩu Garena và mật khẩu C2 của acc."),
    ("không mở được trình duyệt", "Cài Microsoft Edge hoặc Google Chrome, hoặc đổi trình duyệt ở tab Cài đặt."),
]


def hint_for(note):
    low = (note or "").lower()
    for key, hint in HINTS:
        if key in low:
            return hint
    return ""


class StepError(Exception):
    pass


class Stopped(Exception):
    pass


class Engine:
    def __init__(self, cfg, log, should_stop, bot_index=0, bot_user=None, bot_pass=None):
        self.cfg = cfg
        self.log = log
        self._stop = should_stop
        self.bot_index = bot_index
        self.bot_user = cfg.get("agios_user", "") if bot_user is None else bot_user
        self.bot_pass = cfg.get("agios_pass", "") if bot_pass is None else bot_pass
        self.debug_tag = f"bot{bot_index + 1}_" if bot_index else ""
        self.evb = None
        self.pw = None
        self.ctx = None
        self.page = None

    # ------------------------------------------------------------ tiện ích
    def check(self):
        if self._stop():
            raise Stopped()

    def sleep(self, seconds):
        end = time.time() + seconds
        while True:
            self.check()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.25, left))

    def body(self):
        return self.page.inner_text("body")

    @staticmethod
    def any_visible(loc):
        try:
            return any(loc.nth(i).is_visible() for i in range(loc.count()))
        except Exception:
            return False

    def first_visible(self, loc, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            for i in range(loc.count()):
                el = loc.nth(i)
                if el.is_visible():
                    return el
            self.sleep(0.3)
        raise StepError("không thấy phần tử cần bấm")

    def click_text(self, text, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            for loc in (
                self.page.get_by_role("button", name=text, exact=True),
                self.page.get_by_role("link", name=text, exact=True),
                self.page.get_by_text(text, exact=True),
            ):
                for i in range(loc.count()):
                    el = loc.nth(i)
                    if el.is_visible():
                        el.click()
                        return
            self.sleep(0.3)
        raise StepError(f"không thấy nút '{text}'")

    def text_visible(self, text):
        return self.any_visible(self.page.get_by_text(text, exact=True))

    def wait_text(self, s, present=True, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if (s in self.body()) == present:
                return True
            self.sleep(0.5)
        return False

    def sleep_log(self, seconds, why):
        end = time.time() + seconds
        self.log(f"{why}: chờ {int(seconds)} giây...")
        while True:
            left = end - time.time()
            if left <= 0:
                return
            self.sleep(min(30, left))
            left = end - time.time()
            if left > 5:
                self.log(f"   còn khoảng {int(left)} giây")

    def dump_debug(self, acc, step):
        try:
            store.DEBUG_DIR.mkdir(exist_ok=True)
            base = store.DEBUG_DIR / f"{self.debug_tag}{acc}_{step}_{datetime.now():%H%M%S}"
            self.page.screenshot(path=str(base) + ".png", full_page=True)
            base.with_suffix(".html").write_text(self.page.content(), encoding="utf-8")
            self.log(f"   đã lưu ảnh lỗi: {base.name}.png")
        except Exception:
            pass

    # ------------------------------------------------------------ trình duyệt
    def start(self, light=False):
        from playwright.sync_api import sync_playwright

        self.pw = sync_playwright().start()
        if light:  # chỉ cần Playwright (đọc FC/MC ở trình duyệt riêng), không mở trình duyệt của bot
            return
        channel = self.cfg.get("browser", "msedge")
        order = [channel] + [c for c in ("msedge", "chrome") if c != channel and channel != "chromium"]
        last = None
        for ch in order:
            try:
                kw = dict(headless=bool(self.cfg["headless"]), viewport={"width": 1400, "height": 900})
                if ch in ("msedge", "chrome"):
                    kw["channel"] = ch
                self.ctx = self.pw.chromium.launch_persistent_context(str(store.profile_dir(self.bot_index)), **kw)
                self.log(f"Đã mở trình duyệt ({ch})")
                break
            except Exception as e:  # noqa
                last = e
        if self.ctx is None:
            raise StepError(f"Không mở được trình duyệt (đã thử {', '.join(order)}): {str(last)[:150]}")
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(20000)
        self.page.on("dialog", self._accept_dialog)

    def _accept_dialog(self, d):
        self.log(f"   hộp thoại của trang: {d.message[:80]!r} -> đồng ý")
        try:
            d.accept()
        except Exception:
            pass

    def close(self):
        try:
            if self.evb:
                self.evb.close()
        except Exception:
            pass
        try:
            if self.ctx:
                self.ctx.close()
        except Exception:
            pass
        try:
            if self.pw:
                self.pw.stop()
        except Exception:
            pass
        self.ctx = self.pw = self.page = None

    # ------------------------------------------------------------ đăng nhập bot (agios)
    def ensure_agios_login(self):
        c = self.cfg
        self.page.goto(c["base_url"], wait_until="domcontentloaded")
        logged_in_once = False
        end = time.time() + 90
        while time.time() < end:
            if self.text_visible("Auto GLXH"):
                self.log("Bot agios: đã vào trang bot")
                return
            pw = self.page.locator("input[type=password]")
            if pw.count() and pw.first.is_visible():
                if logged_in_once:
                    raise StepError("đăng nhập bot xong nhưng lại bị đưa về trang đăng nhập")
                if not self.bot_user or not self.bot_pass:
                    raise StepError("chưa nhập tài khoản bot agios (tab Cài đặt)")
                self.log("Bot agios: đăng nhập...")
                self.page.locator("#u, input[name=username]").first.fill(self.bot_user)
                pw.first.fill(self.bot_pass)
                self.click_text("Đăng nhập")
                logged_in_once = True
                self.sleep(2)
                if "không đúng" in self.body():
                    raise StepError("sai tên đăng nhập hoặc mật khẩu bot agios")
                continue
            for label in ("Vào Bot Ngay →", "Vào Bot →"):
                loc = self.page.get_by_role("link", name=label, exact=True)
                if loc.count() and loc.first.is_visible():
                    loc.first.click()
                    break
            else:
                if "/_portal/" in self.page.url and not logged_in_once:
                    self.page.goto(c["base_url"], wait_until="domcontentloaded")
            self.sleep(1)
        raise StepError("không vào được trang bot sau 90 giây")

    # ------------------------------------------------------------ phiên Garena
    def session_state(self):
        if self.any_visible(self.page.locator("button.app-logout-button")):
            return "in"
        if self.any_visible(self.page.get_by_role("button", name=LOGIN_BTN, exact=True)) or self.any_visible(
            self.page.get_by_text(LOGIN_BTN, exact=True)
        ):
            return "out"
        return None

    def wait_session_state(self, timeout=25):
        end = time.time() + timeout
        last, since = None, time.time()
        while time.time() < end:
            st = self.session_state()
            if st != last:
                last, since = st, time.time()
            if st and time.time() - since >= 2:
                return st
            self.sleep(0.4)
        raise StepError("không xác định được trạng thái phiên Garena")

    def try_confirm(self):
        for sel in ("[role=dialog]", "[role=alertdialog]", "[class*=modal]", "[class*=confirm]", "[class*=dialog]"):
            boxes = self.page.locator(sel)
            for i in range(boxes.count()):
                box = boxes.nth(i)
                if not box.is_visible():
                    continue
                for word in ("Xác nhận", "Đồng ý", "Đăng xuất", "Có", "OK"):
                    btn = box.get_by_role("button", name=word, exact=True)
                    if btn.count() and btn.first.is_visible():
                        self.log(f"   bấm '{word}' ở hộp xác nhận")
                        btn.first.click()
                        return True
        return False

    def garena_logout(self):
        if self.session_state() != "in":
            return
        self.first_visible(self.page.locator("button.app-logout-button"), 5).click()
        end, t0, tried = time.time() + 25, time.time(), False
        while time.time() < end:
            if self.session_state() == "out":
                return
            if not tried and time.time() - t0 > 2:
                tried = True
                self.try_confirm()
            self.sleep(0.5)
        msgs = self.page.locator("[role=alert], [class*=toast], [class*=error], [class*=alert]").all_inner_texts()
        why = " | ".join(m.strip() for m in msgs if m.strip())[:150]
        raise StepError("bấm Đăng xuất nhưng phiên Garena vẫn còn" + (f" (trang báo: {why})" if why else
                        " (có thể bot GLXH đang chạy dở, hãy dừng bot trên trang agios rồi chạy lại)"))

    def fresh_page(self):
        self.page.goto(self.cfg["base_url"], wait_until="domcontentloaded")
        if not self.wait_text("Auto GLXH", True, 30):
            raise StepError("không thấy trang bot sau khi tải lại")
        return self.wait_session_state()

    def wait_switch_slot(self, name):
        """Agios chỉ cho đổi acc Garena mỗi 5 phút, tính từ LÚC ĐĂNG NHẬP acc trước (không phải lúc xong).
        Acc trước chạy đủ lâu (vd. đá GLXH > 5 phút) thì không phải chờ gì. Đăng nhập lại cùng acc không bị giới hạn."""
        st = store.load_switch_state(self.bot_index)
        if st.get("last_acc") == name:
            return
        left = st.get("last_switch", 0) + self.cfg["garena_switch_seconds"] - time.time()
        if left > 0:
            at = datetime.fromtimestamp(st.get("last_switch", 0)).strftime("%H:%M:%S")
            self.sleep_log(left, f"Acc trước ({st.get('last_acc', '?')}) đăng nhập lúc {at}, agios chỉ cho đổi acc sau 5 phút kể từ lúc đó")
        else:
            self.log("   đã quá 5 phút kể từ lần đăng nhập trước -> đổi acc ngay")

    def login_outcome(self, form, timeout=40, check_verify=True):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if not form.is_visible():
                    return "ok"
                text = form.inner_text()
            except Exception:
                return "ok"
            if RATE_RE.search(text):
                return "rate"
            if check_verify and VERIFY_RE.search(text):
                return "verify"
            self.sleep(0.5)
        msgs = self.page.locator("[role=alert], [class*=toast], [class*=error], [class*=alert]").all_inner_texts()
        return "fail:" + " | ".join(m.strip() for m in msgs if m.strip())[:200]

    def _sso_login(self, form, acc):
        """Đăng nhập bằng sso_key: bấm 'Đăng nhập bằng sso_key', dán key (và điền tên acc / mật khẩu nếu khung vẫn có ô đó), bấm Đăng nhập.
        Không tự vượt xác minh: chỉ dùng sso_key do chính chủ cung cấp."""
        # chú ý: dòng cảnh báo cũng chứa chữ "đăng nhập bằng sso_key" -> chỉ chọn nút/liên kết có đúng chữ đó
        link = form.locator("button, a, [role=button]").filter(has_text=re.compile(r"^\s*đăng nhập bằng sso_key\s*$", re.I))
        if link.count() == 0:
            link = form.get_by_text(re.compile(r"^\s*đăng nhập bằng sso_key\s*$", re.I))
        already = form.locator("input:visible").evaluate_all("els => els.some(e => /sso/i.test((e.placeholder||'')+(e.name||'')+(e.id||'')))")
        if already and form.get_by_text(re.compile(r"đăng nhập bằng mật khẩu", re.I)).count():
            pass   # khung đã ở chế độ sso_key
        elif link.count() == 0:
            self._dump_page(self.page, "sso_link")
            raise StepError("không thấy nút 'Đăng nhập bằng sso_key' trong khung đăng nhập")
        else:
            link.last.click()
        self.sleep(1)
        els = form.locator("input:visible, textarea:visible")
        info = []
        for i in range(els.count()):
            e = els.nth(i)
            try:
                typ = (e.get_attribute("type") or "text").lower()
                if typ in ("checkbox", "radio", "submit", "button", "hidden"):
                    continue
                blob = " ".join(filter(None, [e.get_attribute("placeholder"), e.get_attribute("name"), e.get_attribute("id"), e.get_attribute("aria-label")]))
                info.append((e, typ, blob, e.evaluate("n => n.tagName")))
            except Exception:
                continue
        sso_el = next((x for x in info if re.search(r"sso", x[2], re.I)), None) or next((x for x in info if x[3] == "TEXTAREA"), None)
        c2_el = next((x for x in info if x is not sso_el and re.search(r"chữ số|c2|cấp\s*2", x[2], re.I)), None)
        rest = [x for x in info if x is not sso_el and x is not c2_el]
        if sso_el is None:   # không nhận ra ô sso_key theo chữ: lấy ô chữ cuối cùng không phải mật khẩu
            cand = [x for x in rest if x[1] != "password"]
            if cand:
                sso_el = cand[-1]
                rest = [x for x in rest if x is not sso_el]
        if sso_el is None:
            self._dump_page(self.page, "sso_form")
            raise StepError("không thấy ô nhập sso_key sau khi bấm 'Đăng nhập bằng sso_key' (đã lưu trang vào debug)")
        sso_el[0].fill(acc["sso"])
        filled = ["sso_key"]
        if c2_el is None and rest:      # khung chỉ còn 1 ô nữa: coi là Mật khẩu cấp 2
            c2_el = rest[-1]
            rest = rest[:-1]
        if c2_el is not None:
            c2_el[0].fill(acc.get("c2", ""))
            filled.append("C2")
        for x in rest:                  # ô tên acc nếu khung vẫn có
            try:
                if x[1] != "password" and not (x[0].input_value() or "").strip():
                    x[0].fill(acc["user"])
                    filled.append("tên acc")
            except Exception:
                pass
        self.log("   đăng nhập bằng sso_key (đã điền: " + ", ".join(filled) + ")")
        btn = form.locator("button.login-submit:visible, button[type=submit]:visible").first
        btn.click()

    def garena_login(self, acc):
        name = acc["user"]
        self.wait_switch_slot(name)
        for _ in range(3):
            if self.fresh_page() == "in":
                self.garena_logout()
            self.click_text(LOGIN_BTN)
            form = self.page.locator(LOGIN_FORM).first
            form.wait_for(state="visible", timeout=15000)
            if acc.get("sso"):   # agios giờ đăng nhập bằng sso_key + C2: dùng key đã lưu cho acc
                self.log("   đăng nhập bằng sso_key đã lưu")
                stamp = time.time()
                self._sso_login(form, acc)
                res = self.login_outcome(form, check_verify=False)
                if res.startswith("fail"):
                    raise StepError("đăng nhập bằng sso_key không được (key hết hạn / sai C2?): " + res[5:] + ". Lấy sso_key mới cho acc rồi dán vào cột sso_key.")
            else:
                inputs = form.locator("input.login-input")
                if inputs.count() < 3:
                    raise StepError("acc này chưa có sso_key và khung đăng nhập không còn ô mật khẩu: hãy nhập sso_key cho acc (tab Tài khoản)")
                inputs.nth(0).fill(name)
                inputs.nth(1).fill(acc["pass"])
                inputs.nth(2).fill(acc["c2"])
                stamp = time.time()  # agios tính thời gian từ lúc bấm đăng nhập
                form.locator("button.login-submit").click()
                res = self.login_outcome(form)
            if res == "verify":
                if not acc.get("sso"):
                    raise StepError("Garena yêu cầu xác minh acc này: cần sso_key. Nhập sso_key cho acc ở tab Tài khoản (cột sso_key) rồi chạy lại")
                self.log("   Garena yêu cầu xác minh -> đăng nhập bằng sso_key")
                stamp = time.time()
                self._sso_login(form, acc)
                res = self.login_outcome(form, check_verify=False)
                if res.startswith("fail"):
                    raise StepError("đăng nhập bằng sso_key không được (sso_key hết hạn hoặc sai?): " + res[5:] + ". Hãy lấy sso_key mới cho acc này.")
                if res == "ok":
                    store.set_use_sso(name, True)
                    acc["use_sso"] = True
            if res == "ok":
                break
            if res == "rate":
                m = re.search(r"đợi\s*(\d+)\s*phút", form.inner_text(), re.I)
                wait = int(m.group(1)) * 60 + 15 if m else self.cfg["rate_limit_wait_seconds"]
                self.sleep_log(wait, "Agios báo giới hạn đổi acc Garena (5 phút/lần)")
                continue
            raise StepError("đăng nhập Garena thất bại: " + res[5:])
        else:
            raise StepError("agios vẫn giới hạn đổi acc Garena sau 3 lần chờ")
        end = time.time() + 25
        while time.time() < end:
            if self.session_state() == "in":
                store.save_switch_state({"last_switch": stamp, "last_acc": name}, self.bot_index)
                return
            self.sleep(0.5)
        raise StepError("đăng nhập xong nhưng không thấy phiên Garena")

    # ------------------------------------------------------------ Auto GLXH
    def played_count(self):
        m = re.search(r"Trận đã đá\s*(\d+)", self.body())
        return int(m.group(1)) if m else None

    def bot_error(self):
        t = self.body()
        if "Bot đã dừng do lỗi" not in t:
            return None
        m = re.search(r"Bot đã dừng\s*\n\s*(.+)", t)
        return (m.group(1).strip() if m else "không rõ nguyên nhân")[:200]

    RUNNING_KEYS = ("Dừng sau trận", "Rời trận", "Đang thi đấu", "Đang chạy")

    def bot_running(self):
        """Bot GLXH đang chạy (đang đá trận) chứ không phải đang sẵn sàng/đã dừng."""
        t = self.body()
        if READY in t or "Bot đã dừng do lỗi" in t:
            return False
        return any(k in t for k in self.RUNNING_KEYS)

    def wait_glxh_done(self, n, max_minutes):
        """Chờ bot GLXH chạy xong (về trạng thái sẵn sàng). Trả về số trận đã đá."""
        c = self.cfg
        deadline = time.time() + max_minutes * 60
        streak, last, first = 0, -1, True
        while time.time() < deadline:
            if not first:
                self.sleep(c["poll_seconds"])
            first = False
            err = self.bot_error()
            if err:
                raise StepError(f"bot báo lỗi: {err}")
            played = self.played_count()
            ready = READY in self.body()
            if played is not None and played != last:
                self.log(f"   GLXH: đã đá {played}/{n}" if n < 10**5 else f"   GLXH: đã đá {played}")
                last = played
            streak = streak + 1 if ready else 0
            if ready and (played is None or played >= n):
                return played if played is not None else n
            if streak >= 3:
                return played if played is not None else 0
        raise StepError(f"quá thời gian chờ GLXH (đã đá {last}/{n})")

    def run_glxh(self, n):
        c = self.cfg
        self.click_text("Auto GLXH")
        if not self.wait_text(READY, True, 30):
            err = self.bot_error()
            if err:
                raise StepError(f"bot báo lỗi: {err}")
            raise StepError("Auto GLXH không ở trạng thái sẵn sàng")
        self.click_text("Theo số trận")
        num = self.first_visible(self.page.locator("input[type=number], input[inputmode=numeric]"), 5)
        num.fill(str(n))
        self.click_text("Bắt đầu")
        self.log(f"   GLXH: bắt đầu, mục tiêu {n} trận")
        if not self.wait_text(READY, False, 90):
            raise StepError("bấm Bắt đầu nhưng bot không chạy (thiếu vé/lỗi?)")
        return self.wait_glxh_done(n, n * c["minutes_per_match"])

    def same_session(self, acc):
        """Phiên Garena đang đăng nhập có phải acc này không? True / False / None (không rõ)."""
        t = self.body().lower()
        if acc["user"].lower() in t:
            return True
        stored = (store.get_profiles().get(acc["user"]) or {}).get("name")
        cur = self.read_header().get("name")
        if stored and cur:
            return stored == cur
        return None

    def try_resume(self, acc):
        """Nếu bot đang chạy GLXH dở: chờ chạy xong. Trả về số trận đã đá nếu đúng là acc này (để chạy tiếp,
        không đăng xuất), ngược lại trả về None (rồi đăng xuất/đăng nhập bình thường)."""
        if self.fresh_page() != "in":
            return None
        self.click_text("Auto GLXH")
        self.sleep(2)
        if not self.bot_running():
            return None
        same = self.same_session(acc)
        if same:
            self.log(f"   {acc['user']} đang chạy GLXH dở -> chờ xong rồi chạy tiếp phần còn lại")
        else:
            self.log("   bot đang chạy GLXH cho acc khác (hoặc không rõ) -> chờ chạy xong rồi mới đổi acc")
        played = self.wait_glxh_done(10**6, self.cfg["minutes_per_match"] * 20)
        self.log(f"   bot đã chạy xong ({played} trận)")
        return played if same else None

    # ------------------------------------------------------------ Sự kiện
    def event_count(self):
        m = re.search(r"Lượt chưa dùng\s*(\d+)\s*lượt", self.body())
        return int(m.group(1)) if m else None

    # ------------------------------------------------------------ Gala: bình chọn (đoán cấu trúc trang, cần chỉnh theo trang thật)
    _GALA_JS = r"""() => {
      const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 20 && r.height > 14 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden'; };
      const sels = '[class*=nominee],[class*=candidate],[class*=option],[class*=vote-item],[class*=card],[class*=item],[role=radio],[role=option],label,li';
      const cands = [...document.querySelectorAll(sels)].filter((e) => vis(e) && (e.innerText || '').trim().length > 0 && (e.innerText || '').trim().length <= 60 && !e.querySelector(sels));
      // nhóm theo phần tử cha chung có >= 2 đề cử
      const groups = new Map();
      for (const e of cands) { const p = e.parentElement; if (!p) continue; if (!groups.has(p)) groups.set(p, []); groups.get(p).push(e); }
      let out = [];
      for (const [p, els] of groups) {
        if (els.length < 2) continue;
        let title = '', n = p;
        for (let i = 0; i < 4 && n && !title; i++, n = n.parentElement) {
          const h = n.querySelector('h1,h2,h3,h4,h5,[class*=title],[class*=heading],[class*=category],[class*=hang-muc]');
          if (h && !els.includes(h) && (h.innerText || '').trim() && (h.innerText || '').trim().length <= 80) title = h.innerText.trim().split('\n')[0];
        }
        const r = p.getBoundingClientRect();
        out.push({title, y: r.top + window.scrollY, x: r.left, names: els.map((e) => (e.innerText || '').trim().split('\n')[0].slice(0, 50))});
      }
      out.sort((a, b) => Math.round(a.y / 50) - Math.round(b.y / 50) || a.x - b.x);
      return out;
    }"""

    def _gala_open(self, acc):
        url = (self.cfg.get("gala_url") or "").strip()
        if not url:
            raise StepError("chưa nhập link trang Gala (Cài đặt)")
        self._ev_launch()
        ctx = self.evb.new_context(viewport={"width": 1500, "height": 1000})
        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.goto(url, wait_until="domcontentloaded")
        self.sleep(4)
        self._ev_blocked(page)
        if self._ev_state(page, 10) != "in":
            self.log("   Gala chưa đăng nhập -> đăng nhập Garena")
            self._ev_login(ctx, page, acc, url)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        self.sleep(2)
        return ctx, page

    def gala_scan(self, acc):
        """Đăng nhập 1 acc, liệt kê các hạng mục + đề cử đọc được trên trang (để người dùng chọn)."""
        ctx, page = self._gala_open(acc)
        try:
            groups = []
            for fr in page.frames:
                try:
                    groups += fr.evaluate(self._GALA_JS)
                except Exception:
                    pass
            self._dump_page(page, "gala_trang")
            return groups
        finally:
            ctx.close()

    def gala_vote(self, acc, choices):
        """Chọn mỗi hạng mục 1 đề cử (choices[i] = tên đề cử, hoặc '#N' = thứ N) rồi bấm Bình chọn. Trả về chữ kết quả."""
        ctx, page = self._gala_open(acc)
        try:
            groups = page.evaluate(self._GALA_JS)
            if len(groups) < len(choices):
                self._dump_page(page, "gala_thieu_hang_muc")
                raise StepError(f"chỉ nhận ra {len(groups)} hạng mục trên trang, cần {len(choices)} (đã lưu trang vào debug)")
            for i, want in enumerate(choices):
                g = groups[i]
                names = g["names"]
                idx = None
                if re.fullmatch(r"#\d+", want or ""):
                    idx = int(want[1:]) - 1
                else:
                    idx = next((k for k, n in enumerate(names) if (want or "").strip().lower() in n.lower()), None)
                if idx is None or not 0 <= idx < len(names):
                    raise StepError(f"hạng mục {i + 1}: không thấy đề cử '{want}'")
                self._gala_click(page, i, idx)   # bấm theo vị trí của đúng nhóm i (tránh nhầm khi trùng tên giữa các hạng mục)
                self.sleep(0.4)
            btn = page.get_by_role("button", name=re.compile(r"bình\s*chọn|vote", re.I))
            if not btn.count():
                btn = page.locator("button, a, div[role=button]").filter(has_text=re.compile(r"^\s*bình\s*chọn\s*$|^\s*vote\s*$", re.I))
            if not btn.count():
                self._dump_page(page, "gala_khong_thay_nut")
                raise StepError("không thấy nút Bình chọn")
            btn.last.scroll_into_view_if_needed()
            btn.last.click()
            self.sleep(3)
            self._ev_blocked(page)
            txt = self._ev_text(page)
            m = re.search(r"[^\n]{0,60}(thành công|đã bình chọn|cảm ơn|vui lòng|thất bại|lỗi|đã hết|không đủ)[^\n]{0,60}", txt, re.I)
            res = m.group(0).strip() if m else "đã bấm Bình chọn (không đọc được thông báo)"
            if re.search(r"vui lòng|thất bại|lỗi|đã hết|không đủ", res, re.I):
                self._dump_page(page, "gala_loi")
                raise StepError("Gala báo: " + res)
            return res
        finally:
            ctx.close()

    def _gala_click(self, page, gi, k):
        """Bấm đề cử thứ k của nhóm thứ gi (nhóm tính lại đúng như bước quét)."""
        xy = page.evaluate("""([gi, k]) => {
            const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 20 && r.height > 14 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden'; };
            const sels = '[class*=nominee],[class*=candidate],[class*=option],[class*=vote-item],[class*=card],[class*=item],[role=radio],[role=option],label,li';
            const cands = [...document.querySelectorAll(sels)].filter((e) => vis(e) && (e.innerText || '').trim().length > 0 && (e.innerText || '').trim().length <= 60 && !e.querySelector(sels));
            const groups = new Map();
            for (const e of cands) { const p = e.parentElement; if (!p) continue; if (!groups.has(p)) groups.set(p, []); groups.get(p).push(e); }
            const arr = [...groups].filter(([p, els]) => els.length >= 2).map(([p, els]) => ({p, els, r: p.getBoundingClientRect()}));
            arr.sort((a, b) => Math.round((a.r.top + scrollY) / 50) - Math.round((b.r.top + scrollY) / 50) || a.r.left - b.r.left);
            const g = arr[gi]; if (!g || !g.els[k]) return null;
            g.els[k].scrollIntoView({block: 'center'});
            const r = g.els[k].getBoundingClientRect();
            return [r.left + r.width / 2, r.top + r.height / 2];
        }""", [gi, k])
        if not xy:
            raise StepError(f"không bấm được đề cử {k + 1} của hạng mục {gi + 1}")
        page.mouse.click(xy[0], xy[1])
        return xy

    def run_manage(self):
        """Quản Lý Cầu Thủ: bấm Nhận SVIP / Nhận Hộp Thư / Nhận Điểm CLB (chỉ các nút nhận quà, không mở gói, không khóa, không xả acc)."""
        self.click_text("Quản Lý Cầu Thủ")
        self.sleep(2)
        done = []
        for label, key in (("Nhận SVIP", "manage_svip"), ("Nhận Hộp Thư", "manage_mail"), ("Nhận Điểm CLB", "manage_club")):
            if not self.cfg.get(key, True):
                continue
            try:
                btn = self.page.get_by_role("button", name=re.compile(r"^\s*" + re.escape(label) + r"\s*$", re.I))
                if not btn.count():
                    btn = self.page.get_by_text(label, exact=True)
                if not btn.count() or not btn.first.is_visible() or not btn.first.is_enabled():
                    done.append(f"{label}: không có")
                    continue
                btn.first.click()
                self.sleep(2.5)
                for ok in ("Xác nhận", "OK", "Đồng ý"):   # hộp xác nhận (nếu có)
                    b2 = self.page.get_by_role("button", name=re.compile(r"^\s*" + ok + r"\s*$", re.I))
                    if b2.count() and b2.first.is_visible():
                        b2.first.click()
                        self.sleep(1.5)
                        break
                done.append(f"{label}: đã bấm")
            except Stopped:
                raise
            except Exception as e:  # noqa
                done.append(f"{label}: lỗi {str(e)[:40]}")
        return "; ".join(done) or "tắt hết"

    def run_events(self):
        self.click_text("Sự kiện")
        if not self.wait_text("Lượt chưa dùng", True, 20):
            raise StepError("không thấy trang Sự kiện")
        before = self.event_count()
        btn = self.page.get_by_role("button", name="Nhận và quay tất cả", exact=True)
        if not btn.count():
            btn = self.page.get_by_text("Nhận và quay tất cả", exact=True)
        btn = btn.first
        if not btn.is_enabled():
            return f"không có lượt để quay (còn {before})"
        btn.click()
        end = time.time() + 120
        self.sleep(3)
        while time.time() < end:
            if self.event_count() == 0:
                return f"đã quay hết (trước {before} lượt)"
            self.sleep(3)
        return f"đã bấm quay nhưng còn {self.event_count()} lượt (trước {before})"

    # ------------------------------------------------------------ hồ sơ acc (thanh trên cùng + FC)
    _GOLD_JS = """() => {
        const out = [];
        for (const e of document.querySelectorAll('body *')) {
            if (e.children.length === 0 && e.textContent.trim() === 'SVIP' && e.offsetParent !== null) {
                let n = e;
                for (let i = 0; i < 3 && n; i++, n = n.parentElement) {
                    const cs = getComputedStyle(n);
                    out.push(cs.color, cs.borderTopColor);
                }
                break;
            }
        }
        return out;
    }"""

    @staticmethod
    def _is_gold(rgb):
        m = re.match(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", rgb or "")
        if not m:
            return False
        r, g, b = map(int, m.groups())
        return r >= 170 and g >= 110 and b <= 140 and r - b >= 90

    def read_header(self):
        """Đọc thanh trên cùng của bot: tên in-game, LV, SVIP, phiếu, BP. Trả về dict (chỉ gồm phần đọc được)."""
        t = self.body()
        out = {}
        m = re.search(r"(\S+)\s+LV\s*(\d+)", t)
        if m:
            out["name"], out["level"] = m.group(1), int(m.group(2))
        m = re.search(r"(\d[\d.,]*\s*[KMBkmb]?)\s*BP\b", t)
        if m:
            txt = re.sub(r"\s+", "", m.group(1))
            out["bp_text"], out["bp"] = txt, store.parse_amount(txt)
        m = re.search(r"(\d[\d.,]*)\s*phiếu", t)
        if m:
            out["phieu"] = store.parse_amount(m.group(1))
        # thanh tài nguyên: ... phiếu | EVO | ICON TM | FC | MC | Cúp | SP | BP   (màn rộng; màn hẹp có thể thiếu -> bỏ qua)
        num = r"(\d[\d.,]*)"
        m = re.search(r"phiếu\s+" + num + r"\s+" + num + r"\s+" + num + r"\s+" + num + r"\s+" + num + r"\s+" + num + r"\s+\d[\d.,]*\s*[KMBkmb]?\s*BP\b", t)
        if m:
            for key, val in zip(("evo", "icon", "fc", "mc", "cup", "sp"), m.groups()):
                out[key] = store.parse_amount(val)
                out[key + "_text"] = val
            out["fc_src"] = "bot"
        try:
            colors = self.page.evaluate(self._GOLD_JS)
            if colors:
                out["svip"] = any(self._is_gold(c) for c in colors)
        except Exception:
            pass
        return out

    # ------------------------------------------------------------ số dư FC / MC trên trang sự kiện chính thức
    _BAL_FC = re.compile(r"\bFC:\s*(\d[\d.,]*)")
    _BAL_MC = re.compile(r"\bMC:\s*(\d[\d.,]*)")
    _BAL_PT = re.compile(r"Tổng điểm:\s*(\d[\d.,]*)", re.I)
    _FREE = re.compile(r"LƯỢT\s+CHƠI\s+MIỄN\s+PHÍ:\s*(\d+)", re.I)

    # CHẶN CỨNG nút chơi: mọi lần bấm vào phần tử (hoặc cha gần nó có nhãn ngắn) chứa chữ chơi/play/quay/lắc/spin bị hủy
    # ngay ở trình duyệt (capture phase), kể cả khi code app bấm nhầm.
    _GUARD_FN = r"""
        const BAD = /chơi|choi|\bplay\b|quay|lắc|\bspin\b/i;
        function fcbotBad(el) {
            let n = el;
            for (let i = 0; i < 5 && n && n.nodeType === 1; i++, n = n.parentElement) {
                const t = (n.innerText || '').trim();
                const a = (n.getAttribute('aria-label') || '') + ' ' + (n.getAttribute('alt') || '') + ' ' + (n.getAttribute('title') || '');
                if ((t.length <= 40 && BAD.test(t)) || BAD.test(a)) return true;
            }
            return false;
        }
    """
    _GUARD_INIT = "(() => {" + _GUARD_FN + r"""
        for (const ev of ['click', 'mousedown', 'mouseup', 'pointerdown', 'pointerup', 'touchstart', 'dblclick']) {
            document.addEventListener(ev, (e) => {
                if (fcbotBad(e.target)) { e.stopImmediatePropagation(); e.preventDefault(); console.warn('[agios-bot] đã chặn bấm nút chơi'); }
            }, true);
        }
    })();"""
    _GUARD_AT = "([x, y]) => {" + _GUARD_FN + " const el = document.elementFromPoint(x, y); return el ? fcbotBad(el) : false; }"

    _ICON_JS = r"""(kind) => {
        const rx = new RegExp('^\\s*' + kind + ':');
        const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        let node = null;
        while (w.nextNode()) {
            const n = w.currentNode;
            if (rx.test(n.nodeValue) && n.parentElement && n.parentElement.offsetParent !== null) { node = n; break; }
        }
        if (!node) return null;
        const range = document.createRange();
        range.selectNodeContents(node);
        const t = range.getBoundingClientRect();
        const midY = t.y + t.height / 2;
        let root = node.parentElement, icons = [];
        for (let i = 0; i < 5 && root; i++, root = root.parentElement) {
            icons = [...root.querySelectorAll('img,svg,i,button,a,[class*=reload],[class*=refresh]')]
                .filter((e) => e.offsetParent !== null || e.tagName.toLowerCase() === 'svg');
            if (icons.length) break;
        }
        let best = null, bd = 1e9;
        for (const e of icons) {
            const r = e.getBoundingClientRect();
            const dy = Math.abs(r.y + r.height / 2 - midY);
            if (dy > Math.max(14, t.height) || r.x < t.x) continue;
            const d = r.x - t.right + dy * 3;
            if (d < bd) { bd = d; best = r; }
        }
        return best ? [best.x + best.width / 2, best.y + best.height / 2] : [t.right + 14, midY];
    }"""

    def _dump_page(self, page, tag):
        try:
            store.DEBUG_DIR.mkdir(exist_ok=True)
            base = store.DEBUG_DIR / f"{self.debug_tag}{tag}_{datetime.now():%H%M%S}"
            page.screenshot(path=str(base) + ".png", full_page=True)
            base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
            base.with_suffix(".txt").write_text(self._ev_text(page), encoding="utf-8")
            self.log(f"   đã lưu trang vào debug\\{base.name}.*")
        except Exception:
            pass

    def _ev_text(self, page):
        """Chữ của trang và mọi iframe (trang sự kiện có thể nằm trong iframe)."""
        parts = []
        for fr in page.frames:
            try:
                parts.append(fr.inner_text("body"))
            except Exception:
                pass
        return "\n".join(parts)

    _IN = re.compile(r"ĐĂNG\s*XUẤT|LOG\s*OUT", re.I)
    _OUT = re.compile(r"(?m)^\s*(ĐĂNG\s*NHẬP|LOG\s*IN)\s*$", re.I)

    _BLOCK = re.compile(r"Access is temporarily restricted|detected unusual activity|Automated \(bot\) activity", re.I)

    def _ev_blocked(self, page):
        """Garena chặn tạm thời (nghi bot theo IP). Không lách: dừng và báo để chờ."""
        try:
            if self._BLOCK.search(self._ev_text(page)):
                raise StepError("Garena đang chặn tạm thời trình duyệt/IP này (\"Access is temporarily restricted\"). Hãy DỪNG kiểm tra/đăng nhập tự động, đợi vài giờ, giảm 'Kiểm tra cùng lúc' xuống 1 rồi thử lại. App không lách chặn này.")
        except StepError:
            raise
        except Exception:
            pass

    def _ev_state(self, page, seconds=10):
        """'in' = đã đăng nhập (thấy ĐĂNG XUẤT), 'out' = chưa (thấy ĐĂNG NHẬP), None = chưa rõ. Trang chưa đăng nhập vẫn hiện FC: 0
        nên KHÔNG được dựa vào số FC để biết đã đăng nhập hay chưa."""
        end = time.time() + seconds
        while True:
            t = self._ev_text(page)
            if self._IN.search(t):
                return "in"
            if self._OUT.search(t) or re.search(r"Tài khoản Garena|Đăng Nhập Ngay", t):
                return "out"
            if time.time() >= end:
                return None
            self.sleep(1)

    def _ev_wait_balance(self, page, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self._BAL_FC.search(self._ev_text(page)):
                return True
            self.sleep(1)
        return False

    def _ev_icon_pos(self, page, kind):
        for fr in page.frames:
            try:
                pos = fr.evaluate(self._ICON_JS, kind)
            except Exception:
                continue
            if pos:
                if fr != page.main_frame:
                    try:
                        bb = fr.frame_element().bounding_box()
                        pos = [pos[0] + bb["x"], pos[1] + bb["y"]]
                    except Exception:
                        continue
                return pos
        return None

    def _ev_click(self, page, x, y, what):
        """Bấm một điểm, sau khi kiểm tra điểm đó không phải nút chơi."""
        try:
            if page.evaluate(self._GUARD_AT, [x, y]):
                self.log(f"   (bỏ qua: vị trí '{what}' trùng nút chơi, không bấm)")
                return False
        except Exception:
            pass
        page.mouse.click(x, y)
        return True

    def _ev_login(self, ctx, page, acc, url):
        """Đăng nhập Garena trên trang sự kiện. KHÔNG tự vượt captcha/OTP: gặp thì báo lỗi."""
        clicked = False
        for fr in page.frames:
            trig = fr.get_by_text(re.compile(r"^\s*(đăng nhập|login)\s*$", re.I))
            for i in range(trig.count()):
                if trig.nth(i).is_visible():
                    trig.nth(i).click()
                    clicked = True
                    break
            if clicked:
                break
        frame = pwd = None
        end = time.time() + 30
        while time.time() < end and pwd is None:
            for pg in ctx.pages:
                self._ev_blocked(pg)
                for fr in pg.frames:
                    try:
                        loc = fr.locator("input[type=password]:visible")
                        if loc.count():
                            frame, pwd = fr, loc.first
                            break
                    except Exception:
                        pass
                if pwd:
                    break
            if pwd is None:
                self.sleep(1)
        if pwd is None:
            seen = re.sub(r"\s+", " ", " ".join(self._ev_text(pg) for pg in ctx.pages)).strip()
            raise StepError(f"không thấy ô mật khẩu Garena sau khi bấm Đăng nhập (trang: {page.url[:60]}; chữ: {seen[:60]!r})")
        user = frame.locator("input:not([type=password]):not([type=hidden]):not([type=checkbox]):not([type=submit]):not([type=radio]):visible").first
        user.fill(acc["user"])
        pwd.fill(acc["pass"])
        btn = frame.locator(":is(button, a, input[type=submit], input[type=button], [role=button], div):visible:text-matches('^\\s*đăng nhập( ngay)?\\s*$|^\\s*login\\s*$', 'i')")
        if btn.count() == 0:
            btn = frame.locator("button[type=submit]:visible, input[type=submit]:visible")
        if btn.count():
            btn.last.click()
        else:
            pwd.press("Enter")
        end = time.time() + 45
        while time.time() < end:
            if self._IN.search(self._ev_text(page)):
                self._ev_back(page, url)
                return
            for pg in ctx.pages:
                self._ev_blocked(pg)
            texts = " ".join(self._ev_text(pg) for pg in ctx.pages)
            if re.search(r"sai (tên|tài khoản|mật khẩu)|không đúng|incorrect|invalid password", texts, re.I):
                raise StepError("Garena báo sai tài khoản/mật khẩu")
            if re.search(r"captcha|recaptcha|xác minh|verification|mã xác thực|\bOTP\b", texts, re.I):
                raise StepError("Garena yêu cầu xác minh (captcha/OTP): app không tự vượt được, hãy đăng nhập tay acc này một lần")
            if time.time() > end - 25 and page.url.rstrip("/") != url.rstrip("/") and not self._IN.search(self._ev_text(page)):
                try:
                    page.goto(url, wait_until="domcontentloaded")
                except Exception:
                    pass
            self.sleep(2)
        raise StepError("đã nhập tài khoản Garena nhưng trang sự kiện vẫn chưa ở trạng thái đăng nhập")

    def _ev_back(self, page, url):
        """Sau khi đăng nhập, đảm bảo đang ở trang sự kiện (không còn ở trang đăng nhập)."""
        for _ in range(3):
            self.sleep(2)
            if page.url.split("#")[0].rstrip("/") == url.split("#")[0].rstrip("/") and self._IN.search(self._ev_text(page)):
                return
            try:
                page.goto(url, wait_until="domcontentloaded")
            except Exception:
                pass

    def _ev_parse(self, text):
        mfc, mmc, mpt, mfr = self._BAL_FC.search(text), self._BAL_MC.search(text), self._BAL_PT.search(text), self._FREE.search(text)
        out = {}
        if mfc:
            out.update(fc=store.parse_amount(mfc.group(1)), fc_text=mfc.group(1), fc_src="event")
        if mmc:
            out.update(mc=store.parse_amount(mmc.group(1)), mc_text=mmc.group(1))
        if mpt:
            out["event_points"] = store.parse_amount(mpt.group(1))
        if mfr:
            out["free_turns"] = int(mfr.group(1))
        return out

    _SHARE_JS = r"""() => {
      const re1 = /share\s*mission/i, re2 = /share|chia\s*s[ẻe]/i;
      const vis = (e) => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
        return r.width > 8 && r.height > 8 && cs.visibility !== 'hidden' && cs.display !== 'none' && cs.pointerEvents !== 'none'; };
      const keyOf = (e) => [(e.children.length === 0 ? (e.innerText || e.textContent || '') : ''), e.getAttribute('alt'), e.getAttribute('title'),
        e.getAttribute('aria-label'), e.id, (typeof e.className === 'string' ? e.className : ''), e.getAttribute('src'), e.getAttribute('href'),
        getComputedStyle(e).backgroundImage].filter(Boolean).join(' ');
      let best = null;
      for (const rank of [re1, re2]) {
        let cand = [];
        for (const e of document.querySelectorAll('body *')) {
          if (/^(SCRIPT|STYLE|HTML|BODY|HEAD|META|LINK)$/.test(e.tagName)) continue;
          const k = keyOf(e);
          if (k.length > 200 || !rank.test(k)) continue;
          if (!vis(e)) continue;
          const r = e.getBoundingClientRect();
          cand.push({e, area: r.width * r.height});
        }
        if (cand.length) { cand.sort((x, y) => x.area - y.area); best = cand[0].e; break; }
      }
      if (!best) return null;
      best.scrollIntoView({block: 'center', inline: 'center'});
      const r = best.getBoundingClientRect();
      return {x: r.x + r.width / 2, y: r.y + r.height / 2, tag: best.tagName, w: r.width, h: r.height};
    }"""

    def _ev_share(self, ctx, page):
        """Bấm SHARE MISSION (chỉ bấm vào nút, không chia sẻ thật) để nhận lượt chơi miễn phí. Đóng cửa sổ chia sẻ nếu bật ra.
        Tìm theo chữ, rồi theo alt/title/class/ảnh nền (nút có thể là hình ảnh). Trả True nếu đã bấm."""
        for attempt in range(2):
            for fr in page.frames:
                try:
                    pos = fr.evaluate(self._SHARE_JS)
                except Exception:
                    continue
                if not pos:
                    continue
                self.sleep(0.5)
                try:
                    pos = fr.evaluate(self._SHARE_JS) or pos   # lấy lại toạ độ sau khi cuộn
                except Exception:
                    pass
                x, y = pos["x"], pos["y"]
                if fr != page.main_frame:
                    fb = fr.frame_element().bounding_box()
                    x, y = x + fb["x"], y + fb["y"]
                if not self._ev_click(page, x, y, "SHARE MISSION"):
                    self.log("   (SHARE MISSION bị chặn bởi lớp bảo vệ nút chơi: không bấm)")
                    return False
                self.sleep(3)
                for pg in list(ctx.pages):
                    if pg is not page:
                        try:
                            pg.close()
                        except Exception:
                            pass
                self.log("   đã bấm SHARE MISSION (không chia sẻ thật)")
                return True
            self.sleep(2)
        self.log("   (không tìm thấy nút SHARE MISSION trên trang: đã lưu trang vào debug)")
        self._dump_page(page, "share_khong_thay")
        return False

    def _ev_launch(self):
        if self.evb is None:
            order = [self.cfg.get("browser", "msedge")] + [c for c in ("msedge", "chrome") if c != self.cfg.get("browser")]
            for ch in order:
                try:
                    kw = dict(headless=bool(self.cfg["headless"]))
                    if ch in ("msedge", "chrome"):
                        kw["channel"] = ch
                    self.evb = self.pw.chromium.launch(**kw)
                    break
                except Exception:
                    continue
            if self.evb is None:
                raise StepError("không mở được trình duyệt để đọc trang sự kiện")

    def read_event_balance(self, acc):
        """Đọc FC, MC, Tổng điểm, lượt chơi miễn phí ở trang sự kiện, và bấm SHARE MISSION lấy lượt miễn phí.
        TUYỆT ĐỐI không bấm nút chơi. Mỗi acc dùng một phiên trình duyệt sạch (đăng nhập, đọc, rồi đóng = đăng xuất)."""
        url = (self.cfg.get("event_url") or "").strip()
        if not url:
            return {}
        self._ev_launch()
        ctx = self.evb.new_context(viewport={"width": 1500, "height": 900})
        ctx.add_init_script(self._GUARD_INIT)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        try:
            page.goto(url, wait_until="domcontentloaded")
            self.sleep(3)
            self._ev_blocked(page)
            st = self._ev_state(page, 10)
            if st != "in":
                self.log("   trang sự kiện chưa đăng nhập -> đăng nhập Garena" if st == "out" else "   chưa rõ trạng thái đăng nhập, thử đăng nhập")
                try:
                    self._ev_login(ctx, page, acc, url)
                except StepError as e:
                    if "không thấy ô mật khẩu" not in str(e):
                        raise
                    self.log("   chưa thấy ô mật khẩu -> tải lại trang và thử đăng nhập lần 2")
                    page.goto(url, wait_until="domcontentloaded")
                    self.sleep(4)
                    self._ev_login(ctx, page, acc, url)
            self.sleep(1)
            if not self._IN.search(self._ev_text(page)):
                raise StepError("không xác nhận được đã đăng nhập trang sự kiện (không thấy nút ĐĂNG XUẤT)")
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            before = self._ev_parse(self._ev_text(page))      # số đọc được trước khi bấm làm mới (thường là 0, chưa tải)
            clicked = []
            for kind in ("FC", "MC"):
                pos = self._ev_icon_pos(page, kind)
                if pos and self._ev_click(page, pos[0], pos[1], f"làm mới {kind}"):
                    clicked.append(kind)
                    self.sleep(1.5)
                    if page.url.split("#")[0].rstrip("/") != url.split("#")[0].rstrip("/") or not self._IN.search(self._ev_text(page)):
                        if re.search(r"Tài khoản Garena|Đăng Nhập Ngay", self._ev_text(page)):
                            raise StepError("bấm làm mới bị đẩy về trang đăng nhập Garena (phiên chưa đăng nhập)")
                        page.goto(url, wait_until="domcontentloaded")  # lỡ bị chuyển trang thì quay lại
                        self.sleep(3)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            # Chờ số ỔN ĐỊNH: trang thường hiện 0 rồi mới cập nhật số thật sau vài giây, nên không đọc ngay khi thấy "0".
            # Chấp nhận khi số không đổi 4 giây liên tiếp và (khác 0, hoặc đã chờ đủ 12 giây).
            t0, last, since, after = time.time(), None, time.time(), {}
            while time.time() - t0 < 25:
                after = self._ev_parse(self._ev_text(page))
                key = (after.get("fc"), after.get("mc"), after.get("event_points"))
                if key != last:
                    last, since = key, time.time()
                stable = time.time() - since >= 4
                nonzero = bool(after.get("fc") or after.get("mc") or after.get("event_points"))
                if "fc" in after and "mc" in after and stable and (nonzero or time.time() - t0 >= 12):
                    break
                self.sleep(1)
            out = {**before, **after}
            self.log(f"   làm mới: bấm {'+'.join(clicked) or 'không bấm được nút nào'}; "
                     f"trước FC={before.get('fc_text', '?')}/MC={before.get('mc_text', '?')} -> sau FC={after.get('fc_text', '?')}/MC={after.get('mc_text', '?')}")
            if not clicked or (out.get("fc") == 0 and out.get("mc") == 0):
                self.log("   (số = 0 hoặc không bấm được nút làm mới: đã lưu trang vào debug để kiểm tra)")
                self._dump_page(page, f"su_kien_so0_{acc['user']}")
            if "fc" not in out:
                seen = re.sub(r"\s+", " ", self._ev_text(page)).strip()
                loc = ("có mục 'FC' nhưng không kèm số" if re.search(r"\bFC\b", seen) else "không thấy chữ 'FC:'")
                raise StepError(f"không đọc được FC trên trang sự kiện ({loc}; trang đang ở {page.url[:70]}; chữ đầu trang: {seen[:70]!r})")
            if self.cfg.get("event_share", True):
                try:
                    if self._ev_share(ctx, page):
                        out["shared"] = True
                        self.sleep(1)
                        out.update({k: v for k, v in self._ev_parse(self._ev_text(page)).items() if k == "free_turns"})
                except Stopped:
                    raise
                except Exception as e:  # noqa
                    self.log(f"   (không bấm được SHARE MISSION: {str(e)[:80]})")
            return out
        except Exception:
            self._dump_page(page, f"su_kien_{acc['user']}")
            raise
        finally:
            try:
                ctx.close()
            except Exception:
                pass

    # ------------------------------------------------------------ ghi nhận quỹ JP (CHỈ ĐỌC, không bấm gì)
    _JP_KEY = re.compile(r"jack|pool|quy|fund|special|dacbiet|prize|reward", re.I)
    _JP_TXT = re.compile(r"(?:giải\s*đặc\s*biệt|jackpot|quỹ)[^\d\n]{0,40}([\d][\d.,]*)\s*FC", re.I)

    def _jp_walk(self, obj, path="", out=None, depth=0):
        out = [] if out is None else out
        if depth > 6:
            return out
        if isinstance(obj, dict):
            for k, v in obj.items():
                self._jp_walk(v, f"{path}.{k}", out, depth + 1)
        elif isinstance(obj, list):
            for v in obj[:5]:
                self._jp_walk(v, path + "[]", out, depth + 1)
        elif isinstance(obj, (int, float)) and not isinstance(obj, bool) and self._JP_KEY.search(path.split(".")[-1] or ""):
            out.append((path, obj))
        return out

    _JP_OBS = r"""(() => {
      const re = /(?:giải\s*đặc\s*biệt|jackpot|quỹ)[^\d\n]{0,40}([\d][\d.,]*)\s*FC/i;
      let last = '', t = 0;
      const scan = () => { t = 0; try { const m = re.exec(document.body.innerText || ''); if (m && m[1] !== last) { last = m[1]; window.__jpPush && window.__jpPush(m[1]); } } catch (e) {} };
      const start = () => { new MutationObserver(() => { if (!t) t = setTimeout(scan, 30); }).observe(document.documentElement, {subtree: true, childList: true, characterData: true}); setInterval(scan, 500); scan(); };
      if (document.readyState !== 'loading') start(); else document.addEventListener('DOMContentLoaded', start);
    })();"""

    def jp_watch(self, acc, interval, on_sample, on_wins=None):
        """Theo dõi quỹ JP gần như tức thời, KHÔNG cần đăng nhập (acc=None). Nguồn tin (nguồn nào có trước thì dùng):
        1) khung WebSocket đẩy về; 2) trả lời XHR/fetch của trang; 3) MutationObserver trong trang (bắt thay đổi chữ ngay khi trang cập nhật);
        4) tự gọi lại API đã phát hiện bằng fetch trong trang (mỗi `interval` giây, có thể < 1s) mà không tải lại trang;
        5) cuối cùng mới tải lại cả trang. Không bấm gì; nút chơi bị chặn như mọi nơi khác."""
        url = (self.cfg.get("event_url") or "").strip()
        if not url:
            raise StepError("chưa nhập link trang sự kiện (Cài đặt)")
        self._ev_launch()
        ctx = self.evb.new_context(viewport={"width": 1500, "height": 900})
        ctx.add_init_script(self._GUARD_INIT)
        ctx.add_init_script(self._JP_OBS)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        api_seen, ws_seen = {}, {}
        state = {"api": None, "last_ts": 0.0, "last": None, "n": 0}

        def push(val, src):
            if val is None or val <= 0:
                return
            state["last_ts"] = time.time()
            if val != state["last"]:
                state["last"] = val
                state["n"] += 1
                on_sample(int(val), src)

        def jwalk_best(data):
            vals = self._jp_walk(data)
            return max(vals, key=lambda t: t[1]) if vals else None

        def on_resp(resp):
            try:
                if "json" not in (resp.headers.get("content-type") or "") or resp.request.resource_type not in ("xhr", "fetch"):
                    return
                u = resp.url
                body = resp.text()
                api_seen.setdefault(u.split("?")[0], body[:300])
                parsed = json.loads(body)
                if on_wins:
                    wl = jpparse.find_win_lists(parsed)
                    if wl:
                        on_wins(wl, "API")
                best = jwalk_best(parsed)
                if best:
                    if state["api"] is None or state["api"][0].split("?")[0] == u.split("?")[0]:
                        state["api"] = (u, best[0])
                    push(best[1], "API " + u.split("/")[-1].split("?")[0])
            except Exception:
                pass

        def on_ws(ws):
            ws_seen[ws.url] = ws_seen.get(ws.url, 0)

            def frame(payload):
                try:
                    ws_seen[ws.url] += 1
                    text = payload if isinstance(payload, str) else payload.decode("utf-8", "ignore")
                    if len(ws_seen) and ws_seen[ws.url] <= 3:
                        api_seen.setdefault("WS " + ws.url, text[:300])
                    try:
                        parsed = json.loads(text)
                        if on_wins:
                            wl = jpparse.find_win_lists(parsed)
                            if wl:
                                on_wins(wl, "WebSocket")
                        best = jwalk_best(parsed)
                        if best:
                            push(best[1], "WebSocket")
                            return
                    except Exception:
                        pass
                    m = self._JP_TXT.search(text)
                    if m:
                        push(store.parse_amount(m.group(1)), "WebSocket")
                except Exception:
                    pass
            ws.on("framereceived", frame)

        page.on("response", on_resp)
        page.on("websocket", on_ws)
        page.expose_function("__jpPush", lambda txt: push(store.parse_amount(txt), "chữ trên trang"))
        try:
            page.goto(url, wait_until="domcontentloaded")
            self.sleep(3)
            if acc:
                if self._ev_state(page, 10) != "in":
                    self.log("   trang sự kiện chưa đăng nhập -> đăng nhập Garena")
                    self._ev_login(ctx, page, acc, url)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            self.sleep(2)
            try:
                store.DEBUG_DIR.mkdir(exist_ok=True)
                (store.DEBUG_DIR / "jp_api.txt").write_text(
                    "\n".join(f"{u}\n   {b}" for u, b in api_seen.items()) + f"\n\nWebSocket: {ws_seen}\nAPI chọn: {state['api']}", encoding="utf-8")
            except Exception:
                pass
            self._dump_page(page, "jp_trang")
            if on_wins:
                try:
                    rows = jpparse.parse_text_rows(self._ev_text(page))
                    if rows:
                        on_wins(rows, "trang")
                except Exception:
                    pass
            if state["n"] == 0:
                if not acc:
                    raise StepError("không đọc được quỹ JP khi chưa đăng nhập (trang cần đăng nhập, hoặc số nằm chỗ khác): chọn một acc để đăng nhập, hoặc gửi file debug\\jp_* để chỉnh")
                self.log("   (chưa tìm thấy số quỹ JP: đã lưu trang + danh sách API vào debug, gửi lại để chỉnh)")
            self.log(f"   nguồn tin: WebSocket {len(ws_seen)}, API {len(api_seen)}, tự gọi lại API: {'có' if state['api'] else 'không'}")
            last_reload = time.time()
            last_rows = 0.0
            fetch_fail = 0
            while True:
                self.sleep(min(max(0.3, interval), 5))
                now = time.time()
                if on_wins and now - last_rows >= 3:   # danh sách "lịch sử nổ / người trúng" hiện trên trang
                    last_rows = now
                    try:
                        rows = jpparse.parse_text_rows(self._ev_text(page))
                        if rows:
                            on_wins(rows, "trang")
                    except Exception:
                        pass
                if acc and not self._IN.search(self._ev_text(page)) and now - state["last_ts"] > 60:
                    raise StepError("phiên trang sự kiện bị đăng xuất / hết hạn")
                # tự gọi lại API đã phát hiện (không tải lại trang)
                if state["api"] and fetch_fail < 5 and now - state["last_ts"] >= max(0.3, interval) * 0.9:
                    try:
                        data = page.evaluate("async (u) => { const r = await fetch(u, {credentials: 'include', cache: 'no-store'}); return await r.json(); }", state["api"][0])
                        best = jwalk_best(data)
                        if best:
                            push(best[1], "API (gọi lại)")
                            state["last_ts"] = time.time()
                            fetch_fail = 0
                        else:
                            fetch_fail += 1
                    except Exception:
                        fetch_fail += 1
                # lâu không có tin mới -> tải lại cả trang (số có thể không đổi vì quỹ đứng, nên để thưa)
                if now - state["last_ts"] > 45 and now - last_reload > 45:
                    last_reload = now
                    try:
                        page.reload(wait_until="domcontentloaded")
                    except Exception:
                        pass
        finally:
            try:
                ctx.close()
            except Exception:
                pass

    # ------------------------------------------------------------ SĂN JP (quay thật bằng FC) – có giới hạn cứng
    def _fc_now(self, page):
        m = self._BAL_FC.search(self._ev_text(page))
        return store.parse_amount(m.group(1)) if m else None

    def jp_hunt(self, acc, prm, get_pool, get_boom, report):
        """Quay trên trang sự kiện khi quỹ JP vào vùng nổ. AN TOÀN: mặc định thử nghiệm (không bấm); chỉ quay thật khi prm['live'].
        Giới hạn cứng: ngân sách FC, FC giữ lại, số lượt tối đa, dừng ngay khi quỹ nổ; không đọc được FC / giá nút thì không bấm.
        get_pool() -> quỹ hiện tại; get_boom() -> số lần nổ đã thấy (tăng khi quỹ nổ); report(dict) -> trạng thái cho giao diện."""
        url = (self.cfg.get("event_url") or "").strip()
        if not url:
            raise StepError("chưa nhập link trang sự kiện (Cài đặt)")
        self._ev_launch()
        ctx = self.evb.new_context(viewport={"width": 1500, "height": 900})   # KHÔNG gắn lớp chặn nút chơi: đây là tính năng quay
        page = ctx.new_page()
        page.set_default_timeout(15000)
        btn_re = prm["btn"]
        live, budget, reserve = bool(prm["live"]), int(prm["budget"]), int(prm["reserve"])
        delay, max_spins = max(1.0, float(prm["delay"])), int(prm["max_spins"])
        st = {"spins": 0, "free": 0, "spent": 0, "phase": "chờ quỹ", "won": False}

        def rep(**kw):
            st.update(kw)
            report(dict(st))
        try:
            page.goto(url, wait_until="domcontentloaded")
            self.sleep(3)
            if self._ev_state(page, 10) != "in":
                self.log("   trang sự kiện chưa đăng nhập -> đăng nhập Garena")
                self._ev_login(ctx, page, acc, url)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            self.sleep(3)
            fc0 = self._fc_now(page)
            if fc0 is None:
                raise StepError("không đọc được số FC đang có trên trang: không dám quay (không kiểm soát được ngân sách)")
            self.log(f"   Săn JP: FC hiện có {fc0}; ngân sách {budget}; giữ lại {reserve}; {'QUAY THẬT' if live else 'THỬ NGHIỆM (không bấm)'}")
            rep(fc0=fc0, fc=fc0, live=live)
            boom0 = get_boom()
            while True:
                pool = get_pool()
                if get_boom() != boom0:
                    fc = self._fc_now(page)
                    rep(phase="quỹ đã nổ", fc=fc)
                    self.log(f"   Quỹ đã nổ. FC trước/sau: {fc0 - st['spent']} -> {fc} (nếu tăng mạnh là bạn đã trúng).")
                    return st
                if pool is None:
                    rep(phase="chưa có số quỹ (hãy bật theo dõi)")
                    self.sleep(2)
                    continue
                if pool < prm["start_pool"]:
                    rep(phase=f"chờ quỹ ≥ {prm['start_pool']} (đang {pool})", pool=pool)
                    self.sleep(0.5)
                    continue
                # --- tìm nút quay
                btn, cost, label = None, None, ""
                cand = page.locator("button, a, div[role=button], [class*=btn], [class*=button]").filter(has_text=re.compile(btn_re, re.I))
                for i in range(min(cand.count(), 12)):
                    el = cand.nth(i)
                    try:
                        if not el.is_visible():
                            continue
                        t = re.sub(r"\s+", " ", el.inner_text() or "").strip()
                        if len(t) > 60:
                            continue
                        isfree = bool(re.search(r"miễn\s*phí|free", t, re.I))
                        mc = re.search(r"(\d[\d.,]*)\s*FC", t, re.I)
                        c = 0 if isfree else (store.parse_amount(mc.group(1)) if mc else None)
                        if isfree and not prm["use_free"]:
                            continue
                        if btn is None or (c is not None and (cost is None or c < cost)):
                            btn, cost, label = el, c, t
                            if isfree:
                                break
                    except Exception:
                        continue
                if btn is None:
                    rep(phase="không thấy nút quay")
                    self.log("   (không thấy nút quay khớp mẫu: đã lưu trang vào debug)")
                    self._dump_page(page, "san_jp_khong_thay_nut")
                    raise StepError("không tìm thấy nút quay khớp mẫu '" + btn_re + "'")
                if cost is None:
                    raise StepError(f"nút '{label}' không ghi giá FC: không dám bấm (đổi mẫu nút ở phần săn JP)")
                fc = self._fc_now(page)
                if fc is None:
                    raise StepError("mất số FC trên trang: dừng để an toàn")
                st["spent"] = fc0 - fc
                if st["spins"] >= max_spins:
                    rep(phase="đã đủ số lượt tối đa", fc=fc)
                    return st
                if cost > 0 and (st["spent"] + cost > budget):
                    rep(phase="hết ngân sách", fc=fc)
                    self.log(f"   Dừng: đã dùng {st['spent']} + lượt tới {cost} vượt ngân sách {budget}")
                    return st
                if cost > 0 and fc - cost < reserve:
                    rep(phase="chạm mức FC giữ lại", fc=fc)
                    self.log(f"   Dừng: FC còn {fc}, giữ lại tối thiểu {reserve}")
                    return st
                if not live:
                    rep(phase=f"THỬ NGHIỆM: sẽ bấm '{label}' ({cost} FC), quỹ {pool}", fc=fc, pool=pool)
                    self.log(f"   [thử nghiệm] quỹ {pool} ≥ {prm['start_pool']}: sẽ bấm nút '{label}' giá {cost} FC (chưa bấm vì chưa bật quay thật)")
                    return st
                el_txt = label
                btn.click()
                st["spins"] += 1
                if cost == 0:
                    st["free"] += 1
                self.log(f"   Quay #{st['spins']}: '{el_txt}' ({cost} FC), quỹ {pool}")
                self.sleep(delay)
                # đóng hộp thoại kết quả / xác nhận mua nếu có
                for _ in range(2):
                    try:
                        ok = page.locator("button, a, div[role=button]").filter(has_text=re.compile(r"^\s*(xác nhận|đồng ý|ok|đóng|close|tiếp tục)\s*$", re.I))
                        shown = [ok.nth(i) for i in range(min(ok.count(), 4)) if ok.nth(i).is_visible()]
                        if shown:
                            shown[0].click()
                            self.sleep(0.8)
                    except Exception:
                        break
                fc2 = self._fc_now(page)
                if fc2 is not None:
                    st["spent"] = fc0 - fc2
                rep(phase=f"đang quay ({st['spins']} lượt)", fc=fc2, pool=pool)
        finally:
            try:
                ctx.close()
            except Exception:
                pass

    def collect_profile(self, acc, with_fc=False):
        prof = {}
        try:
            prof.update(self.read_header())
        except Stopped:
            raise
        except Exception as e:  # noqa
            self.log(f"   (không đọc được thông tin acc: {str(e)[:80]})")
        shown = {k: prof[k] for k in ("name", "level", "svip", "bp_text", "phieu") if k in prof}
        if shown:
            self.log("   Hồ sơ: " + ", ".join(f"{k}={v}" for k, v in shown.items()))
        return prof

    # ------------------------------------------------------------ một acc
    def run_fc_only(self, acc):
        """Chỉ đọc FC/MC/điểm ở trang sự kiện (không đăng nhập agios, không bị giới hạn 5 phút)."""
        name = acc["user"]
        row = {"date": datetime.now().strftime("%Y-%m-%d"), "time": "", "acc": name, "mode": "fc",
               "matches_target": "", "matches_played": "", "event": "", "status": "", "note": ""}
        self.log(f"=== {name} (cập nhật FC/MC) ===")
        try:
            if not (self.cfg.get("event_url") or "").strip():
                raise StepError("chưa nhập link trang sự kiện (Cài đặt)")
            bal = self.read_event_balance(acc)
            row["_profile"] = bal
            row["status"] = "xong"
            self.log(f"   FC={bal.get('fc_text')}, MC={bal.get('mc_text', '?')}, điểm={bal.get('event_points', '?')}, lượt free={bal.get('free_turns', '?')}")
        except Stopped:
            row["status"], row["note"] = "đã dừng", "dừng khi đọc FC/MC"
            row["time"] = datetime.now().strftime("%H:%M:%S")
            raise _StoppedWithRow(row)
        except Exception as e:  # noqa
            row["status"], row["note"] = "lỗi so_du_fc", str(e)[:300]
            self.log(f"   LỖI: {e}")
        row["time"] = datetime.now().strftime("%H:%M:%S")
        return row

    def run_account(self, acc, mode, n_override=None):
        c = self.cfg
        name = acc["user"]
        if mode == "fc":
            return self.run_fc_only(acc)
        gifts_only = mode in ("gifts", "info")
        n = 0 if gifts_only else (acc.get("matches") or n_override or random.randint(c["matches_min"], c["matches_max"]))
        row = {"date": datetime.now().strftime("%Y-%m-%d"), "time": "", "acc": name, "mode": mode,
               "matches_target": n, "matches_played": "", "event": "", "status": "", "note": ""}
        step = "dang_nhap"
        try:
            self.log(f"=== {name} ({'cập nhật thông tin' if mode == 'info' else 'chỉ nhận quà' if gifts_only else f'mục tiêu {n} trận'}) ===")
            resumed = self.try_resume(acc)
            if resumed is None:
                self.garena_login(acc)
                self.log("   đã đăng nhập Garena")
            if not gifts_only:
                step = "glxh"
                if resumed is None:
                    row["matches_played"] = self.run_glxh(n)
                else:
                    left = n - resumed
                    row["matches_played"] = resumed
                    if left > 0:
                        self.log(f"   đã đá {resumed}/{n} -> chạy tiếp {left} trận")
                        row["matches_played"] = resumed + self.run_glxh(left)
                    else:
                        self.log(f"   đã đá {resumed}/{n} -> đủ số trận, bỏ qua GLXH")
            if mode != "info" and c.get("manage_claims", True):
                step = "quan_ly"
                try:
                    self.log("   Quản lý: " + self.run_manage())
                except Stopped:
                    raise
                except Exception as e:  # noqa
                    self.log(f"   (bỏ qua Quản lý: {str(e)[:80]})")
            if mode != "info":
                step = "su_kien"
                row["event"] = self.run_events()
                self.log(f"   Sự kiện: {row['event']}")
            step = "ho_so"
            row["_profile"] = self.collect_profile(name)
            step = "dang_xuat"
            self.garena_logout()
            row["status"] = "xong"
            step = "so_du_fc"
            try:
                bal = self.read_event_balance(acc) if c.get("event_after_cycle") else None
                if bal:
                    row["_profile"].update(bal)
                    self.log(f"   Số dư sự kiện: FC={bal.get('fc_text')}, MC={bal.get('mc_text', '?')}, điểm={bal.get('event_points', '?')}, lượt free={bal.get('free_turns', '?')}")
            except Stopped:
                raise
            except Exception as e:  # noqa
                self.log(f"   (không đọc được FC/MC ở trang sự kiện: {str(e)[:120]})")
                row["note"] = ("không đọc được FC/MC: " + str(e)[:120]).strip()
            if not gifts_only and isinstance(row["matches_played"], int) and row["matches_played"] < n:
                row["status"] = "thiếu trận"
                row["note"] = f"mới đá {row['matches_played']}/{n}"
        except Stopped:
            row["status"], row["note"] = "đã dừng", f"dừng ở bước {step}"
            row["time"] = datetime.now().strftime("%H:%M:%S")
            raise _StoppedWithRow(row)
        except Exception as e:  # noqa
            row["status"] = f"lỗi {step}"
            row["note"] = str(e)[:300]
            self.log(f"   LỖI ở bước {step}: {e}")
            self.dump_debug(name, step)
            try:
                if "_profile" not in row and step != "dang_nhap":
                    row["_profile"] = self.collect_profile(name, with_fc=False)
            except Exception:
                pass
            try:
                if self.fresh_page() == "in":
                    self.garena_logout()
            except Exception:
                pass
        row["time"] = datetime.now().strftime("%H:%M:%S")
        self.log(f"   -> {row['status']}")
        return row

    def run_queue(self, next_acc, mode, n_override, on_row, on_start):
        """Lấy acc từ hàng đợi chung (next_acc() trả về acc hoặc None) và chạy lần lượt."""
        pause = self.cfg["pause_between_accounts"]
        try:
            self.start(light=(mode == "fc"))
            if mode != "fc":
                self.ensure_agios_login()
            first = True
            while True:
                self.check()
                acc = next_acc()
                if acc is None:
                    return
                if not first and mode != "fc":
                    self.sleep(random.uniform(*pause))
                first = False
                on_start(acc["user"])
                try:
                    row = self.run_account(acc, mode, n_override)
                except _StoppedWithRow as s:
                    on_row(s.row)
                    raise Stopped()
                on_row(row)
        finally:
            self.close()

    def run(self, accounts, mode, n_override, on_row, on_start):
        """Chạy lần lượt một danh sách acc bằng bot này."""
        items = list(accounts)
        lock_pop = lambda: items.pop(0) if items else None  # noqa
        self.run_queue(lock_pop, mode, n_override, on_row, on_start)


class _StoppedWithRow(Exception):
    def __init__(self, row):
        super().__init__("stopped")
        self.row = row
