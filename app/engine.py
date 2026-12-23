"""Điều khiển trang agios.top (giao diện 12/2026). Mỗi acc: chọn trong "Acc đã lưu" -> tài nguyên -> nhận + quay -> quà -> GLXH -> nhận + quay -> tài nguyên.
App KHÔNG tự đăng nhập Garena: người dùng đăng nhập bằng trình duyệt thường rồi lưu sso_key vào app; app dùng key + mật khẩu cấp 2 trên agios."""
import re
import time
from datetime import datetime, timedelta

import store

READY = "Bot đang sẵn sàng"
RATE = re.compile(r"Mỗi\s*(\d+)\s*phút chỉ được đổi", re.I)


class Stopped(Exception):
    pass


class StepError(Exception):
    pass


def parse_saved(rows):
    """[chữ của từng dòng] -> [{name, level, last}]. Dòng gồm tên HLV, cấp độ, lần dùng gần nhất."""
    out = []
    for t in rows:
        parts = [x.strip() for x in re.split(r"[\n\t·|]+", t) if x.strip()]
        if not parts:
            continue
        joined = " ".join(parts)
        m = re.search(r"\b(?:LV|Lv|Level|Cấp)\.?\s*(\d+)", joined)
        name = re.split(r"\s+(?:LV|Lv|Level|Cấp)\.?\s*\d+", parts[0])[0].strip()
        if name and name not in [o["name"] for o in out]:
            last = next((p for p in parts[1:] if re.search(r"trước|vừa|hôm|\d{1,2}:\d{2}|\d+/\d+", p)), "")
            out.append({"name": name, "level": int(m.group(1)) if m else None, "last": last})
    return out


def parse_jp(text, now=None):
    now = now or datetime.now()
    num = lambda s: int(re.sub(r"\D", "", s))
    out = {}
    for key, pat in (("pool", r"Giải đặc biệt lúc này\s*([\d.]+)\s*FC"), ("rate", r"\+\s*([\d.]+)\s*FC/phút"), ("count", r"Đã ghi\s*([\d.]+)\s*lần"),
                     ("median", r"Mức nổ giữa\s*([\d.]+)\s*FC")):
        m = re.search(pat, text)
        if m:
            out[key] = num(m.group(1))
    for key, pat in (("range", r"Thấp – cao nhất\s*([\d.]+\s*–\s*[\d.]+)\s*FC"), ("every", r"Bao lâu nổ 1 lần\s*([\d.,]+\s*phút)"), ("next", r"Mức nổ dự kiến:\s*([^\n]+)")):
        m = re.search(pat, text)
        if m:
            out[key] = m.group(1).strip()
    wins, day, prev = [], now, None
    hist = text.split("Lịch sử nổ", 1)[-1]
    for m in re.finditer(r"(\d{2}):(\d{2}):(\d{2})\s+([\d.]+)\s*FC\s+(.+?)\s+([\d.,]+\s*(?:phút|giờ|giây)|—)(?=\s|$)", hist):
        h, mi, s = int(m[1]), int(m[2]), int(m[3])
        t = day.replace(hour=h, minute=mi, second=s, microsecond=0)
        if t > (prev or now + timedelta(minutes=5)):    # danh sách mới -> cũ: giờ tăng ngược nghĩa là sang ngày hôm trước
            t -= timedelta(days=1)
            day = t
        prev = t
        wins.append({"time": t.strftime("%Y-%m-%d %H:%M:%S"), "level": num(m[4]), "winner": m[5].strip()[:60], "gap": m[6]})
    if out:
        out["read"] = now.strftime("%H:%M %d/%m")
    out["wins"] = wins
    return out


class Bot:
    def __init__(self, cfg, idx, cred, log, should_stop):
        self.cfg, self.idx, self.cred, self._log, self._stop = cfg, idx, cred, log, should_stop
        self.pw = self.ctx = self.page = None

    # ---------------------------------------------------------------- tiện ích
    def log(self, m):
        self._log(m)

    def sleep(self, sec):
        end = time.time() + sec
        while True:
            if self._stop():
                raise Stopped()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.25, left))

    def text(self):
        return self.page.inner_text("body")

    def seen(self, loc):
        for i in range(loc.count()):
            try:
                if loc.nth(i).is_visible():
                    return loc.nth(i)
            except Exception:
                pass
        return None

    def wait(self, fn, timeout, step=0.4):
        end = time.time() + timeout
        while True:
            try:
                r = fn()
            except Stopped:
                raise
            except Exception:
                r = None
            if r:
                return r
            if time.time() > end:
                return None
            self.sleep(step)

    def btn(self, text, root=None, exact=False):
        """Nút đang hiện có chứa chữ này (nhiều nút của agios có aria-label khác với chữ trên nút)."""
        rx = re.compile((r"^\s*%s\s*$" if exact else r"%s") % re.escape(text), re.I)
        return self.seen((root or self.page).locator("button, a, [role=button], [role=tab]").filter(has_text=rx))

    def click(self, text, root=None, exact=False, timeout=15):
        b = self.wait(lambda: self.btn(text, root, exact), timeout)
        if not b:
            raise StepError(f"không thấy nút '{text}'")
        b.click()

    def titled(self, prefix):
        return self.seen(self.page.locator(f'[title^="{prefix}"], [aria-label^="{prefix}"]'))

    def nav(self, name):
        root = self.page.locator('nav[aria-label="Chức năng bot"]')
        if not root.count():
            root = None
        self.click(name, root)
        self.page.mouse.move(700, 5)

    def dump(self, name):
        try:
            store.DEBUG_DIR.mkdir(exist_ok=True)
            base = store.DEBUG_DIR / re.sub(r"[^\w.-]", "_", f"{name}_{datetime.now():%d%m_%H%M%S}")
            self.page.screenshot(path=f"{base}.png")
            open(f"{base}.html", "w", encoding="utf-8").write(self.page.content())
        except Exception:
            pass

    # ---------------------------------------------------------------- mở trình duyệt + vào agios
    def open(self):
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        first = self.cfg.get("browser", "msedge")
        order = [first] + [c for c in ("msedge", "chrome") if c != first and first != "chromium"]
        err = None
        for ch in order:
            try:
                kw = {"channel": ch} if ch != "chromium" else {}
                self.ctx = self.pw.chromium.launch_persistent_context(str(store.profile_dir(self.idx)), headless=bool(self.cfg["headless"]),
                                                                      viewport={"width": 1440, "height": 900}, **kw)
                break
            except Exception as e:  # noqa
                err = e
        if not self.ctx:
            raise StepError("không mở được Edge/Chrome: " + str(err)[:150])
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.page.set_default_timeout(20000)
        self.page.on("dialog", self._dialog)
        self.enter()

    def _dialog(self, d):
        # chỉ đồng ý hộp hỏi khi đăng xuất / nhận quà; câu hỏi nào nói tới việc tốn tiền, bán, xóa thì từ chối
        bad = re.search(r"\bbán\b|xóa|\bxả\b|tốn|trừ\s+\d|hoàn tác", d.message, re.I)
        try:
            d.dismiss() if bad else d.accept()
        except Exception:
            pass
        if bad:
            self.log("Từ chối hộp hỏi: " + d.message[:80])

    def close(self):
        for f in (lambda: self.ctx.close(), lambda: self.pw.stop()):
            try:
                f()
            except Exception:
                pass
        self.ctx = self.pw = self.page = None

    def enter(self):
        self.page.goto(self.cfg["base_url"], wait_until="domcontentloaded")
        sent, end = False, time.time() + 90
        while time.time() < end:
            if self.seen(self.page.locator('nav[aria-label="Chức năng bot"] button')) or self.btn("Auto GLXH"):
                return
            pw = self.seen(self.page.locator("input[type=password]"))
            if pw:
                if sent:
                    raise StepError("agios không nhận tên đăng nhập hoặc mật khẩu bot")
                form = self.page.locator("form").filter(has=self.page.locator("input[type=password]")).first
                form.locator("input:not([type=password]):not([type=hidden])").first.fill(self.cred["user"])
                pw.fill(self.cred["pass"])
                form.locator("button[type=submit]").first.click()
                sent = True
                self.sleep(4)
                continue
            b = self.btn("Vào Bot Ngay") or self.btn("Vào Bot")
            if b:
                b.click()
            self.sleep(1.5)
        raise StepError("không vào được trang bot agios sau 90 giây")

    # ---------------------------------------------------------------- phiên acc
    def who(self):
        """Tên HLV của acc đang ở trong bot, '' nếu chưa có acc nào."""
        if not self.titled("Đăng xuất acc Garena"):
            return ""
        el = self.seen(self.page.locator('[title*=" · Tài khoản:"], [aria-label*=" · Tài khoản:"]'))
        if el:
            t = el.get_attribute("title") or el.get_attribute("aria-label") or ""
            if " · Tài khoản:" in t:
                return t.split(" · Tài khoản:")[0].strip()
        m = re.search(r"(.+?)\s+LV\s*\d+", self.page.locator("header").first.inner_text())
        return m.group(1).strip().split("\n")[-1] if m else ""

    def dialog(self):
        box = self.page.locator("[role=dialog], dialog, form, div").filter(has_text=re.compile("Đăng Nhập Tài Khoản Garena", re.I)).filter(
            has=self.page.locator("button"))
        return self.seen(self.page.locator("[role=dialog], dialog").filter(has_text=re.compile("Đăng Nhập Tài Khoản Garena", re.I))) or (
            box.last if box.count() and box.last.is_visible() else None)

    def open_saved(self):
        """Mở khung đăng nhập, sang tab 'Acc đã lưu'. Trả về khung."""
        d = self.dialog()
        if not d:
            b = self.wait(lambda: self.btn("Đăng nhập Garena") or self.btn("Đăng nhập acc") or self.btn("Đăng nhập", exact=True), 15)
            if not b:
                self.dump("khong_thay_nut_dang_nhap")
                raise StepError("không thấy nút đăng nhập Garena trên agios")
            b.click()
            d = self.wait(self.dialog, 10)
        if not d:
            self.dump("khong_thay_khung_dang_nhap")
            raise StepError("không thấy khung đăng nhập Garena")
        tab = self.btn("Acc đã lưu", d)
        if not tab:
            return None
        tab.click()
        self.sleep(1)
        return self.dialog()

    _ROWS = r"""(box) => {
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 40 && r.height > 14 };
      const skip = /^(\s*)(Acc đã lưu|\+?\s*Dán sso_key|Đăng nhập|Ghi nhớ|Đóng|Hủy)/i;
      const lv = /(LV|Lv|Level|Cấp)\.?\s*\d+/;
      let el = [...box.querySelectorAll('li, button, [role=button], [role=option], [role=listitem], [role=radio], div')]
        .filter(e => vis(e) && lv.test(e.innerText || '') && !skip.test(e.innerText) && (e.innerText.match(/(LV|Lv|Level|Cấp)\.?\s*\d+/g) || []).length === 1);
      el = el.filter(e => !el.some(o => o !== e && o.contains(e)));      // lấy khối lớn nhất chứa đúng 1 acc = 1 dòng
      document.querySelectorAll('[data-acc-row]').forEach(e => e.removeAttribute('data-acc-row'));
      return el.map((e, i) => { e.setAttribute('data-acc-row', i); return e.innerText });
    }"""

    def rows(self, box):
        return self.wait(lambda: box.evaluate(self._ROWS), 6) or []

    def close_dialog(self):
        self.page.keyboard.press("Escape")
        self.sleep(0.5)
        d = self.dialog()
        if d:
            x = self.seen(d.locator('button[aria-label*="Đóng"], button[title*="Đóng"]'))
            if x:
                x.click()
                self.sleep(0.5)

    def session_ready(self):
        """Chờ trang nạp xong: đang có acc hoặc đang hiện nút đăng nhập."""
        self.wait(lambda: self.who() or self.dialog() or (not self.titled("Đăng xuất acc Garena") and self.btn("Đăng nhập")), 25)
        self.sleep(1.5)
        return self.who()

    def scan(self):
        """Đọc danh sách Acc đã lưu của bot này. Acc đang ở trong bot được đọc thẳng, phần còn lại cần đăng xuất tạm."""
        cur = self.session_ready()
        if cur and self.playing():
            raise StepError(f"{cur} đang đá trận, chờ xong rồi quét lại")
        if cur:
            self.logout()
        box = self.open_saved()
        rows = self.rows(box) if box else []
        self.dump("acc_da_luu")
        out = parse_saved(rows)
        if cur and any(o["name"] == cur for o in out):      # trả acc cũ về chỗ
            self.pick(cur, box)
        else:
            self.close_dialog()
            if cur:
                self.log(f"{cur} đã được đăng xuất khi quét và không có trong Acc đã lưu")
        return out

    def logout(self):
        if not self.who():
            return
        self.titled("Đăng xuất acc Garena").click()
        self.sleep(1)
        b = self.seen(self.page.locator("[role=dialog] button, [role=alertdialog] button").filter(has_text=re.compile(r"^\s*(Đăng xuất|Xác nhận|Đồng ý)\s*$", re.I)))
        if b:
            b.click()
        if not self.wait(lambda: not self.titled("Đăng xuất acc Garena"), 30):
            raise StepError("bấm Đăng xuất nhưng acc vẫn còn trong bot (bot có thể đang chạy việc khác)")
        self.sleep(1.5)

    def _notice(self):
        """Chữ báo lỗi / giới hạn đang hiện trong khung đăng nhập và các dòng thông báo."""
        try:
            d = self.dialog()
            return (d.inner_text() if d else "") + "\n" + " ".join(self.page.locator("[role=alert], [role=status]").all_inner_texts())
        except Stopped:
            raise
        except Exception:
            return ""

    def pick(self, name, box):
        """Vào acc bằng một dòng trong 'Acc đã lưu'."""
        rows = self.rows(box)
        names = [(parse_saved([r]) or [{"name": ""}])[0]["name"] for r in rows]
        if name not in names:
            raise StepError("acc không còn trong Acc đã lưu của agios: bấm Thêm acc để lấy key")

        def press(mark):
            self.rows(self.dialog() or self.open_saved())
            i = [(parse_saved([r]) or [{"name": ""}])[0]["name"] for r in self.rows(self.dialog())].index(name)
            row = self.page.locator(f'[data-acc-row="{i}"]')
            mark()
            (self.seen(row.locator("button, [role=button]").filter(has_text=name)) or row).click(position={"x": 24, "y": 12})
        return self._enter(press, name, True)

    def use_key(self, cred, name=None):
        """Vào acc bằng sso_key đã lưu + mật khẩu cấp 2 (tab 'Dán sso_key mới')."""
        def press(mark):
            d = self.dialog()
            if not d:
                self.open_saved()
                d = self.dialog()
            tab = self.btn("Dán sso_key mới", d)
            if tab:
                tab.click()
                self.sleep(0.8)
                d = self.dialog()
            key = self.seen(d.locator('input[placeholder*="sso_key"], textarea[placeholder*="sso_key"]'))
            c2 = self.seen(d.locator('input[placeholder*="chữ số"]'))
            if not key or not c2:
                self.dump("khung_sso_key")
                raise StepError("khung Dán sso_key của agios đã đổi, không thấy ô để điền")
            key.fill(cred["key"])
            c2.fill(cred["c2"])
            box = d.locator("input[type=checkbox]")
            if box.count() and not box.first.is_checked():
                box.first.check(force=True)
            b = self.seen(d.locator("button").filter(has_text=re.compile(r"Đăng nhập bằng sso_key", re.I)))
            if not b:
                raise StepError("không thấy nút Đăng nhập bằng sso_key")
            mark()
            b.click()
        return self._enter(press, name, False)

    def _enter(self, press, name, saved):
        """Bấm đăng nhập rồi chờ vào acc. Chỉ thử lại khi agios bắt chờ đổi acc; sai C2 hay hỏng key thì dừng ngay, không thử lại."""
        for _ in range(4):
            seen = {}
            press(lambda: seen.update(old=self._notice(), t=time.time()))     # chốt chữ đang hiện NGAY trước khi bấm
            old, stamp = seen["old"], seen["t"]
            pushed, end, rate, t = False, time.time() + 75, None, ""
            while time.time() < end:
                who = self.who()
                if who:
                    if name and who != name:
                        raise StepError(f"agios mở acc {who} thay vì {name}")
                    store.save_switch(self.idx, who, stamp)
                    return who
                d, t = self.dialog(), self._notice()
                if t == old and time.time() - stamp < 20:      # dòng báo cũ còn sót lại từ lần bấm trước
                    t = ""
                rate = RATE.search(t)
                if rate:
                    break
                if re.search(r"(sai|không đúng)[^\n]{0,30}(C2|cấp 2)|(C2|cấp 2)[^\n]{0,30}(sai|không đúng)", t, re.I):
                    raise StepError("agios báo sai mật khẩu cấp 2: sửa lại ở Thêm acc trước khi chạy tiếp")
                if re.search(r"sso_key[^\n]{0,40}(hết hạn|không dùng được|không hợp lệ|không đúng|sai)", t, re.I):
                    raise StepError("sso_key đã hết hạn hoặc không dùng được: bấm Thêm acc để lấy key mới")
                if saved and d and not pushed and time.time() - stamp > 4:     # chọn dòng xong còn phải bấm nút Đăng nhập
                    b = self.btn("Đăng nhập", d, exact=True) or self.btn("Đăng nhập acc", d)
                    if b and b.is_enabled():
                        b.click()
                    pushed = True
                self.sleep(0.5)
            if not rate:
                self.dump("dang_nhap")
                raise StepError("bấm đăng nhập nhưng không vào được acc" + (": " + " ".join(t.split())[-150:] if t.strip() and not saved else ""))
            m = re.search(r"(?:đợi|chờ|còn)\D{0,12}(\d+)\s*phút", t, re.I)
            self.hold((int(m.group(1)) if m else int(rate.group(1))) * 60 + 15, "agios giới hạn đổi acc")
        raise StepError("agios vẫn giới hạn đổi acc")

    def hold(self, sec, why):
        self.log(f"{why}: chờ {int(sec // 60)} phút {int(sec % 60)} giây")
        self.sleep(sec)

    def login(self, acc):
        """Vào acc: ưu tiên Acc đã lưu của agios, không có hoặc hỏng thì dùng sso_key đã lưu trong app. Trả về tên HLV."""
        name, cred = acc["name"], store.cred_for(acc)
        if not acc.get("new") and self.who() == name:
            return name
        self.logout()
        sw = store.load_switch(self.idx)
        left = sw.get("t", 0) + int(self.cfg["switch_minutes"]) * 60 + 5 - time.time()
        if sw.get("name") != name and left > 0:
            self.hold(left, "Chưa tới giờ được đổi acc")
        if acc.get("new"):
            if not cred:
                raise StepError("chưa có sso_key hoặc mật khẩu cấp 2: bấm Thêm acc")
            return self.use_key(cred)
        box = self.open_saved()
        try:
            if not box:
                raise StepError("agios chưa lưu acc nào: bấm Thêm acc để lấy key")
            return self.pick(name, box)
        except StepError as e:
            if not cred or "Thêm acc" not in str(e) or "cấp 2" in str(e):
                raise
            self.log(f"{name}: dùng sso_key đã lưu trong app")
            return self.use_key(cred, name)

    # ---------------------------------------------------------------- tài nguyên
    def resources(self):
        """Bấm ô BP, đọc bảng 'Số dư trong game' + thanh trên. Chờ số nạp xong (2 lần đọc giống nhau)."""
        def read():
            r = {}
            if not self.titled("Số dư trong game"):
                b = self.titled("Số dư BP")
                if b:
                    b.click()
                    self.sleep(0.6)
            box = self.titled("Số dư trong game")
            if box:
                for key, lab in (("bp", "BP"), ("fc", "FC"), ("mc", "MC"), ("cup", "Cúp"), ("sp", "SP")):
                    m = re.search(rf"(?:^|\n)\s*{lab}\s+([\d.,]+)\s*(?=\n|$)", box.inner_text())
                    if m:
                        r[key] = store.parse_amount(m.group(1))
            for key, pre, pat in (("evo", "Số EVO Coin", r"([\d.,]+)"), ("icon", "Số ICON TM Coin", r"([\d.,]+)"), ("phieu", "Xem danh sách phiếu", r"([\d.,]+)")):
                el = self.titled(pre)
                m = re.search(pat, el.inner_text()) if el else None
                if m:
                    r[key] = store.parse_amount(m.group(1))
            el = self.seen(self.page.locator('[title*="thẻ nâng cấp lại"], [aria-label*="thẻ nâng cấp lại"]'))
            m = re.search(r"(\d+)\s*NCL\D+(\d+)\s*TBV", el.inner_text()) if el else None
            if m:
                r["ncl"], r["tbv"] = int(m[1]), int(m[2])
            m = re.search(r"LV\s*(\d+)", self.page.locator("header").first.inner_text())
            if m:
                r["level"] = int(m[1])
            el = self.titled("SVIP đang kích hoạt")
            r["svip"] = bool(el)
            m = re.search(r"Hạn dùng:\s*(.+)", (el.get_attribute("title") or el.get_attribute("aria-label") or "")) if el else None
            r["svip_until"] = m[1].strip() if m else ""
            return r
        last, end = None, time.time() + 30
        while time.time() < end:
            try:
                cur = read()
            except Stopped:
                raise
            except Exception:
                cur = {}
            if cur.get("bp") is not None and cur == last:
                break
            last = cur
            self.sleep(1.2)
        self.page.keyboard.press("Escape")
        if not last or last.get("bp") is None:
            self.dump("tai_nguyen")
            raise StepError("không đọc được bảng tài nguyên")
        return last

    # ---------------------------------------------------------------- sự kiện, quà, JP
    def events(self):
        """Nhận lượt và quay tất cả sự kiện; trả về {tên sự kiện: kết quả}."""
        self.nav("Sự kiện")
        self.click("Sự kiện", self.page.locator('[role=tablist][aria-label="Sự kiện"]'), exact=True)
        b = self.wait(lambda: (lambda x: x if x and x.is_enabled() else None)(self.btn("Nhận và quay tất cả")), 30)
        if not b:
            raise StepError("không thấy nút Nhận và quay tất cả")
        b.click()
        main, last, since, end = self.page.locator("main").first, None, time.time(), time.time() + 240
        while time.time() < end:
            self.sleep(1)
            cur = main.inner_text()
            n = self.btn("Nhận và quay tất cả")
            if cur != last or not n or not n.is_enabled():
                last, since = cur, time.time()
            elif time.time() - since >= 5:
                break
        else:
            raise StepError("quay sự kiện quá 4 phút chưa xong")
        res = main.evaluate(r"""(m) => { const o = {}; for (const h of m.querySelectorAll('h1,h2,h3,h4')) { if (!h.offsetParent) continue;
            let r = h; for (let i = 0; i < 6 && r.parentElement && r.parentElement !== m; i++) { if (r.parentElement.querySelectorAll('h1,h2,h3,h4').length > 1) break; r = r.parentElement }
            const s = r.querySelector('[role=status], [role=alert]'); if (s && s.innerText.trim()) o[(h.childNodes[0].textContent || h.innerText).trim()] = s.innerText.trim() } return o }""")
        m = re.search(r"Lượt chưa dùng\s*([\d.]+)", last)
        return res, (int(m[1].replace(".", "")) if m else None)

    def gifts(self):
        done = []
        want = [(k, t) for k, t in (("gift_svip", "Nhận SVIP"), ("gift_mail", "Nhận Hộp Thư"), ("gift_club", "Nhận Điểm CLB")) if self.cfg.get(k)]
        if not want:
            return done
        self.nav("Quản lý cầu thủ")
        self.sleep(1.5)
        for _, t in want:
            b = self.wait(lambda: self.btn(t), 8)
            if not b or not b.is_enabled():
                continue
            b.click()
            self.sleep(2)
            ok = self.seen(self.page.locator("[role=dialog] button, [role=alertdialog] button").filter(has_text=re.compile(r"^\s*(Xác nhận|Đồng ý|Nhận|OK)\s*$", re.I)))
            if ok:
                ok.click()
            self.wait(lambda: (lambda x: x and x.is_enabled())(self.btn(t)), 90, 1)
            self.sleep(1)
            done.append(t.replace("Nhận ", ""))
        return done

    def jackpot(self):
        self.nav("Sự kiện")
        self.click("Lịch sử JP", exact=True)
        self.wait(lambda: re.search(r"Giải đặc biệt lúc này\s*[\d.]+", self.text()), 15)
        self.sleep(1)
        return parse_jp(self.page.locator("main").first.inner_text())

    # ---------------------------------------------------------------- GLXH
    def played(self):
        m = re.search(r"Trận đã đá\s*(\d+)", self.text())
        return int(m[1]) if m else None

    def playing(self):
        self.nav("Auto GLXH")
        self.wait(lambda: READY in self.text() or "Trận đã đá" in self.text(), 20)
        self.sleep(1)
        t = self.text()
        return READY not in t and "Bot đã dừng" not in t and any(k in t for k in ("Dừng sau trận", "Rời trận", "Đang thi đấu", "Đang chạy"))

    def watch(self, target, tell):
        end, calm, last = time.time() + max(target, 1) * int(self.cfg["minutes_per_match"]) * 60, 0, -1
        while time.time() < end:
            t = self.text()
            m = re.search(r"Bot đã dừng do lỗi[\s\S]*?Bot đã dừng\s*\n\s*(.+)", t)
            if "Bot đã dừng do lỗi" in t:
                raise StepError("GLXH dừng: " + (m[1].strip()[:160] if m else "không rõ lý do"))
            n = self.played()
            if n is not None and n != last:
                last = n
                tell(n)
            calm = calm + 1 if READY in t else 0
            if calm and n is not None and n >= target or calm >= 3:
                return max(last, 0)
            self.sleep(int(self.cfg["poll_seconds"]))
        raise StepError(f"quá giờ chờ GLXH (đã đá {max(last, 0)})")

    def glxh(self, n, tell):
        self.nav("Auto GLXH")
        if not self.wait(lambda: READY in self.text(), 30):
            raise StepError("Auto GLXH chưa sẵn sàng")
        self.click("Theo số trận", exact=True)
        box = self.wait(lambda: self.seen(self.page.locator('input[type=number][title="Số trận"], input[type=number][aria-label="Số trận"], input[type=number]')), 8)
        box.fill(str(n))
        self.click("Bắt đầu", self.page.locator("main"), exact=True)
        if not self.wait(lambda: READY not in self.text(), 90, 1):
            raise StepError("bấm Bắt đầu nhưng GLXH không chạy")
        return self.watch(n, tell)

    # ---------------------------------------------------------------- một acc
    def cycle(self, acc, mode, tell, on_res, on_jp, already=0, on_name=lambda n: None):
        """tell(chữ trạng thái); on_res(tài nguyên) gọi ngay khi đọc xong; on_jp(dữ liệu JP). Trả về dòng kết quả."""
        name, n = acc["name"], (int(acc.get("matches") or self.cfg["matches"]) if mode == "full" else 0)
        row = {"date": datetime.now().strftime("%Y-%m-%d"), "acc": name, "mode": mode, "matches_target": n, "matches_played": already if n else "",
               "event": "", "status": "", "note": ""}
        notes, step = [], "đăng nhập"

        def soft(what, fn):
            """Bước phụ lỗi thì ghi chú và đi tiếp, không bỏ cả acc."""
            try:
                return fn()
            except Stopped:
                raise
            except Exception as e:  # noqa
                self.dump(f"{what}_{name}")
                notes.append(f"{what}: {str(e)[:90]}")
                self.log(f"{name}: {what} lỗi, {str(e)[:120]}")

        def res():
            tell("Đọc tài nguyên")
            on_res(self.resources())

        def spin():
            tell("Nhận và quay")
            r, left = self.events()
            row["event"] = "; ".join(f"{k}: {v}" for k, v in r.items())[:400] or f"còn {left} lượt"
            self.log(f"{name}: sự kiện {row['event']}")
        try:
            tell("Đăng nhập")
            real = self.login(acc)
            if acc.get("new"):                    # lần đầu vào: đổi tên đăng nhập thành tên HLV
                on_name(real)
                self.log(f"{name} là HLV {real}")
                name = row["acc"] = real
            soft("tài nguyên", res)
            soft("sự kiện", spin)                 # có sự kiện bắt nhận nhiệm vụ TRƯỚC khi đá
            tell("Nhận quà")
            got = soft("nhận quà", self.gifts)
            if got:
                self.log(f"{name}: đã nhận {', '.join(got)}")
            if n > already:
                step = "GLXH"
                tell(f"Đá {already}/{n}")
                row["matches_played"] = already + self.glxh(n - already, lambda k: tell(f"Đá {already + k}/{n}"))
                soft("sự kiện", spin)
            soft("quỹ JP", lambda: on_jp(self.jackpot()))
            soft("tài nguyên", res)
            short = n and row["matches_played"] < n
            row["status"] = "thiếu trận" if short else ("xong, có lỗi phụ" if notes else "xong")
        except Stopped:
            row["status"] = "đã dừng"
        except Exception as e:  # noqa
            self.dump(f"{step}_{name}")
            row["status"] = "cần đăng nhập lại" if "Thêm acc" in str(e) else f"lỗi {step}"
            notes.insert(0, str(e)[:250])
            self.log(f"{name}: lỗi {step}, {e}")
            try:                                  # đã vào được acc thì vẫn cập nhật tài nguyên lần cuối
                if self.who() == name:
                    on_res(self.resources())
            except Exception:
                pass
        row["note"] = "; ".join(notes)
        row["time"] = datetime.now().strftime("%H:%M:%S")
        return row
