"""Engine điều khiển trang bot agios.top bằng Playwright (trình duyệt Edge/Chrome có sẵn trên máy).

Mỗi acc: đăng nhập Garena + C2 -> (Auto GLXH: Leo rank, "Theo số trận") -> Sự kiện -> đăng xuất.
Tất cả lời gọi Playwright phải nằm trong cùng một luồng (luồng chạy engine).
"""
import random
import re
import time
from datetime import datetime

import store

READY = "Bot đang sẵn sàng"
LOGIN_BTN = "Đăng nhập Garena & C2"
LOGIN_FORM = "form:has(button.login-submit)"   # hộp đăng nhập Garena (cả 3 ô đều là type=text)
RATE_RE = re.compile(r"Mỗi\s*\d+\s*phút chỉ được đổi", re.I)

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
        self.fc_dumped = False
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
    def start(self):
        from playwright.sync_api import sync_playwright

        self.pw = sync_playwright().start()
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

    def login_outcome(self, form, timeout=40):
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
            self.sleep(0.5)
        msgs = self.page.locator("[role=alert], [class*=toast], [class*=error], [class*=alert]").all_inner_texts()
        return "fail:" + " | ".join(m.strip() for m in msgs if m.strip())[:200]

    def garena_login(self, acc):
        name = acc["user"]
        self.wait_switch_slot(name)
        for _ in range(3):
            if self.fresh_page() == "in":
                self.garena_logout()
            self.click_text(LOGIN_BTN)
            form = self.page.locator(LOGIN_FORM).first
            form.wait_for(state="visible", timeout=15000)
            inputs = form.locator("input.login-input")
            if inputs.count() < 3:
                raise StepError("hộp đăng nhập Garena không có đủ 3 ô nhập")
            inputs.nth(0).fill(name)
            inputs.nth(1).fill(acc["pass"])
            inputs.nth(2).fill(acc["c2"])
            stamp = time.time()  # agios tính 5 phút từ lúc bấm đăng nhập
            form.locator("button.login-submit").click()
            res = self.login_outcome(form)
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
        try:
            colors = self.page.evaluate(self._GOLD_JS)
            if colors:
                out["svip"] = any(self._is_gold(c) for c in colors)
        except Exception:
            pass
        return out

    def read_fc(self, acc):
        """Mở Sự kiện > Săn JP, bấm 'Đọc lại FC' (nếu có) rồi đọc số FC. Trả về (số, chữ) hoặc None."""
        self.click_text("Sự kiện")
        self.sleep(1)
        self.click_text("Săn JP", 10)
        self.sleep(2)
        for loc in (self.page.get_by_role("button", name=re.compile(r"đọc\s*lại", re.I)),
                    self.page.get_by_text(re.compile(r"đọc\s*lại", re.I))):
            for i in range(loc.count()):
                el = loc.nth(i)
                if el.is_visible():
                    el.click()
                    self.log("   Săn JP: đã bấm 'Đọc lại FC'")
                    self.sleep(4)
                    break
            else:
                continue
            break
        t = self.body()
        for rx in (r"\bFC\b\s*[:：]?\s*(\d[\d.,]*\s*[KMBkmb]?)(?![\w.,])", r"(\d[\d.,]*\s*[KMBkmb]?)\s*FC\b"):
            for m in re.finditer(rx, t):
                txt = re.sub(r"\s+", "", m.group(1))
                val = store.parse_amount(txt)
                if val is not None:
                    return val, txt
        if not self.fc_dumped:  # lưu lại trang để chỉnh cách đọc nếu bố cục khác
            self.fc_dumped = True
            try:
                store.DEBUG_DIR.mkdir(exist_ok=True)
                base = store.DEBUG_DIR / f"{self.debug_tag}san_jp_{acc}"
                self.page.screenshot(path=str(base) + ".png", full_page=True)
                base.with_suffix(".html").write_text(self.page.content(), encoding="utf-8")
                base.with_suffix(".txt").write_text(t, encoding="utf-8")
                self.log(f"   không đọc được FC, đã lưu trang vào debug\\{base.name}.*")
            except Exception:
                pass
        return None

    def collect_profile(self, acc, with_fc=True):
        prof = {}
        try:
            prof.update(self.read_header())
        except Stopped:
            raise
        except Exception as e:  # noqa
            self.log(f"   (không đọc được thông tin acc: {str(e)[:80]})")
        if with_fc:
            try:
                r = self.read_fc(acc)
                if r:
                    prof["fc"], prof["fc_text"] = r
            except Stopped:
                raise
            except Exception as e:  # noqa
                self.log(f"   (không đọc được FC: {str(e)[:80]})")
        shown = {k: prof[k] for k in ("name", "level", "svip", "bp_text", "fc_text", "phieu") if k in prof}
        if shown:
            self.log("   Hồ sơ: " + ", ".join(f"{k}={v}" for k, v in shown.items()))
        return prof

    # ------------------------------------------------------------ một acc
    def run_account(self, acc, mode, n_override=None):
        c = self.cfg
        name = acc["user"]
        gifts_only = mode == "gifts"
        n = 0 if gifts_only else (acc.get("matches") or n_override or random.randint(c["matches_min"], c["matches_max"]))
        row = {"date": datetime.now().strftime("%Y-%m-%d"), "time": "", "acc": name, "mode": mode,
               "matches_target": n, "matches_played": "", "event": "", "status": "", "note": ""}
        step = "dang_nhap"
        try:
            self.log(f"=== {name} ({'chỉ nhận quà' if gifts_only else f'mục tiêu {n} trận'}) ===")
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
            step = "su_kien"
            row["event"] = self.run_events()
            self.log(f"   Sự kiện: {row['event']}")
            step = "ho_so"
            row["_profile"] = self.collect_profile(name)
            step = "dang_xuat"
            self.garena_logout()
            row["status"] = "xong"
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
            self.start()
            self.ensure_agios_login()
            first = True
            while True:
                self.check()
                acc = next_acc()
                if acc is None:
                    return
                if not first:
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
