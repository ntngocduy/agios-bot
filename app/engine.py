"""Điều khiển trang agios.top (giao diện 12/2026). Mỗi acc: chọn trong "Acc đã lưu" -> nhận + quay -> GLXH -> nhận + quay -> mở BP, Star Point -> ghi tài nguyên.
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

    def wake(self):
        """Để lâu agios tự tắt bot và che màn hình bằng hộp 'Bot đang tắt'. Bấm bật lại thì nó vào đúng acc cũ."""
        b = self.btn("Bật lại bot", exact=True)
        if not b:
            return False
        self.log("agios đã tắt bot vì để lâu, bật lại")
        b.click()
        self.wait(lambda: not self.btn("Bật lại bot", exact=True), 20)
        self.sleep(3)
        self.wait(lambda: self.who() or self.btn("Đăng nhập Garena"), 30)
        return True

    def nav(self, name):
        self.wake()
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
        # Câu hỏi đăng xuất của agios có chữ "xóa phiên" nhưng là an toàn: acc vẫn nằm trong Acc đã lưu. Các câu khác nói tới bán, xóa, tốn tiền thì từ chối.
        bad = not d.message.startswith("Đăng xuất acc khỏi bot") and re.search(r"\bbán\b|xóa|\bxả\b|tốn|trừ\s+\d|hoàn tác", d.message, re.I)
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
        """Khung đăng nhập là một <form> có thanh tab 'Chọn cách đăng nhập sso_key' (tiêu đề nằm NGOÀI form, không có role=dialog)."""
        return self.seen(self.page.locator('form:has([role=tablist][aria-label*="sso_key"]), form:has(input[placeholder*="sso_key"])'))

    def open_form(self, tab):
        """Mở khung đăng nhập và chuyển sang tab. Trả về form, hoặc None nếu không có tab đó."""
        d = self.dialog()
        if not d:
            b = self.wait(lambda: self.btn("Đăng nhập Garena"), 15)
            if not b:
                self.dump("khong_thay_nut_dang_nhap")
                raise StepError("không thấy nút Đăng nhập Garena trên agios")
            b.click()
            d = self.wait(self.dialog, 12)
        if not d:
            self.dump("khong_thay_khung_dang_nhap")
            raise StepError("bấm Đăng nhập Garena nhưng khung đăng nhập không hiện")
        t = self.seen(d.locator("[role=tab]").filter(has_text=tab))
        if not t:
            return None if tab == "Acc đã lưu" else d
        t.click()
        self.sleep(0.8)
        return self.dialog()

    def saved(self):
        """[(tên HLV, cấp, dòng)] trong tab Acc đã lưu. Tên lấy từ nút 'Xóa <tên> khỏi danh sách' nên luôn đúng."""
        d = self.open_form("Acc đã lưu")
        if not d:
            return []
        self.wait(lambda: d.locator("[role=option]").count(), 8)
        out, rows = [], d.locator("[role=option]")
        for i in range(rows.count()):
            r = rows.nth(i)
            for k in range(r.locator("button").count()):
                x = r.locator("button").nth(k)
                m = re.match(r"\s*Xóa (.+) khỏi danh sách", x.get_attribute("aria-label") or x.get_attribute("title") or "")
                if m:
                    lv = re.search(r"LV\s*(\d+)", r.inner_text())
                    out.append((m[1].strip(), int(lv[1]) if lv else None, r))
        return out

    def session_ready(self):
        """Chờ trang nạp xong: đang có acc hoặc đang hiện nút đăng nhập."""
        self.sleep(1)
        self.wake()
        self.wait(lambda: self.who() or self.dialog() or (not self.titled("Đăng xuất acc Garena") and self.btn("Đăng nhập")), 25)
        self.sleep(1.5)
        return self.who()

    def scan(self):
        """Đọc danh sách Acc đã lưu của bot này (acc đang ở trong bot phải đăng xuất tạm rồi vào lại)."""
        cur = self.session_ready()
        if cur and self.playing():
            raise StepError(f"{cur} đang đá trận, chờ xong rồi quét lại")
        self.logout()
        out = [{"name": n, "level": lv} for n, lv, _ in self.saved()]
        if not out:
            self.dump("acc_da_luu")
        if any(o["name"] == cur for o in out):
            self.pick(cur)
        elif cur:
            self.log(f"{cur} đã được đăng xuất khi quét và không có trong Acc đã lưu")
        return out

    def logout(self):
        self.wake()
        if not self.who():
            return
        old = self._notice()
        self.titled("Đăng xuất acc Garena").click()
        self.sleep(1)
        b = self.seen(self.page.locator("[role=dialog] button, [role=alertdialog] button").filter(has_text=re.compile(r"^\s*(Đăng xuất|Xác nhận|Đồng ý)\s*$", re.I)))
        if b:
            b.click()
        if not self.wait(lambda: not self.titled("Đăng xuất acc Garena"), 30):
            said = " ".join(x for x in self._notice().split("\n") if x.strip() and x not in old)[:150]
            self.dump("dang_xuat")
            raise StepError("bấm Đăng xuất nhưng acc vẫn còn trong bot" + (f": {said}" if said else ". Có thể tài khoản agios này đang chạy việc khác (GLXH, nâng cấp, mua phôi)"))
        self.sleep(1.5)

    def _notice(self):
        """Chữ đang hiện trong cả khung đăng nhập (kể cả ngoài form) và các dòng thông báo."""
        try:
            d = self.dialog()
            return (d.locator("xpath=..").inner_text() if d else "") + "\n" + " ".join(
                self.page.locator("[role=alert], [role=status], [class*=toast]").all_inner_texts())
        except Stopped:
            raise
        except Exception:
            return ""

    def _submit(self, d, mark, must):
        b = self.seen(d.locator("button[type=submit]"))
        if not b or must not in b.inner_text() or not b.is_enabled():
            self.dump("nut_dang_nhap")
            raise StepError(f"nút đăng nhập của agios chưa sẵn sàng ({b.inner_text().strip()[:60] if b else 'không thấy'})")
        mark()
        b.click()

    def pick(self, name):
        """Vào acc bằng một dòng trong 'Acc đã lưu': chọn dòng, rồi bấm 'Đăng nhập · <tên>'."""
        def press(mark):
            row = next((r for n, _, r in self.saved() if n == name), None)
            if not row:
                raise StepError("acc không có trong Acc đã lưu của agios: vào mục Tài khoản để lấy key")
            row.locator("button").first.click()
            self.sleep(0.6)
            self._submit(self.dialog(), mark, name)
        return self._enter(press, name)

    def use_key(self, cred, name=None):
        """Vào acc bằng sso_key đã lưu + mật khẩu cấp 2 (tab 'Dán sso_key mới')."""
        def press(mark):
            d = self.open_form("Dán sso_key mới")
            key = self.wait(lambda: self.seen(d.locator('input[placeholder="Dán sso_key"]')), 6)
            c2 = self.seen(d.locator('input[placeholder="4 chữ số"]'))
            if not key or not c2:
                self.dump("khung_sso_key")
                raise StepError("khung Dán sso_key của agios đã đổi, không thấy ô để điền")
            key.fill(cred["key"])
            c2.fill(cred["c2"])
            box = d.locator("input[type=checkbox]")
            if box.count() and not box.first.is_checked():
                box.first.check(force=True)
            self.sleep(0.5)
            self._submit(d, mark, "sso_key")
        return self._enter(press, name)

    def _enter(self, press, name):
        """Bấm đăng nhập rồi chờ vào acc. Chỉ thử lại khi agios bắt chờ đổi acc; sai C2 hay hỏng key thì dừng ngay, không thử lại."""
        for _ in range(4):
            seen = {}
            press(lambda: seen.update(old=self._notice(), t=time.time()))     # chốt chữ đang hiện NGAY trước khi bấm
            old, stamp = seen["old"], seen["t"]
            end, rate, t = time.time() + 90, None, ""
            while time.time() < end:
                who = self.who()
                if who:
                    if name and who != name:
                        raise StepError(f"agios mở acc {who} thay vì {name}")
                    store.save_switch(self.idx, who, stamp)
                    return who
                t = self._notice()
                if t == old and time.time() - stamp < 20:      # dòng báo cũ còn sót lại từ lần bấm trước
                    t = ""
                rate = RATE.search(t)
                if rate:
                    break
                if re.search(r"(sai|không đúng)[^\n]{0,30}(C2|cấp 2)|(C2|cấp 2)[^\n]{0,30}(sai|không đúng)", t, re.I):
                    raise StepError("agios báo sai mật khẩu cấp 2: sửa lại ở mục Tài khoản trước khi chạy tiếp")
                if re.search(r"sso_key[^\n]{0,40}(hết hạn|không dùng được|không hợp lệ|không đúng|sai)", t, re.I):
                    raise StepError("sso_key đã hết hạn hoặc không dùng được: vào mục Tài khoản để lấy key mới")
                self.sleep(0.5)
            if not rate:
                self.dump("dang_nhap")
                raise StepError("bấm đăng nhập nhưng không vào được acc" + (": " + " ".join(t.split())[-150:] if t.strip() else ""))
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
                raise StepError("chưa có sso_key hoặc mật khẩu cấp 2: vào mục Tài khoản")
            return self.use_key(cred)
        try:
            return self.pick(name)
        except StepError as e:
            if not cred or "mục Tài khoản" not in str(e) or "cấp 2" in str(e):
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
        want = [(k, t) for k, t in (("gift_svip", "Nhận SVIP"), ("gift_mail", "Nhận Hộp Thư"), ("gift_club", "Nhận Điểm CLB"), ("open_bp", "Mở BP"), ("open_sp", "Mở Star Point")) if self.cfg.get(k)]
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
            done.append(t)
        return done

    def predict(self):
        """Dự đoán nhanh mọi trận đang mở. Trả về chữ kết quả."""
        self.nav("Sự kiện")
        self.click("Sự kiện", self.page.locator('[role=tablist][aria-label="Sự kiện"]'), exact=True)
        b = self.wait(lambda: self.btn("Dự đoán", self.page.locator("main"), exact=True), 8)
        if not b:
            return "không có trận để dự đoán"
        b.click()
        box = self.wait(lambda: self.titled("Dự đoán trận đấu"), 10)
        if not box:
            raise StepError("khung dự đoán không hiện")
        self.sleep(1.5)
        if "Đã dự đoán hết" in box.inner_text():
            return "đã dự đoán hết từ trước"
        q = self.seen(box.locator("button").filter(has_text=re.compile("Dự đoán nhanh", re.I)))
        if not q or not q.is_enabled():
            raise StepError("không thấy nút Dự đoán nhanh")
        q.click()
        return "đã dự đoán hết" if self.wait(lambda: "Đã dự đoán hết" in self.titled("Dự đoán trận đấu").inner_text(), 90, 1) else "đã bấm dự đoán nhanh"

    def codes(self, name):
        """Nhập các code acc này chưa nhập. Mỗi code mỗi acc một lần."""
        todo = store.codes_todo(name, self.cfg.get("codes", ""))
        if not todo:
            return []
        self.nav("Sự kiện")
        self.click("Nhập code", self.page.locator('[role=tablist][aria-label="Sự kiện"]'), exact=True)
        out, main = [], self.page.locator("main").first
        for c in todo:
            box = self.wait(lambda: self.seen(main.locator('input[placeholder="Nhập code của bạn"]')), 10)
            if not box:
                raise StepError("không thấy ô nhập code")
            box.fill(c)
            before = main.inner_text().split("\n")
            self.click("Nhận quà", main, exact=True)
            self.sleep(2)
            self.wait(lambda: self.btn("Nhận quà", main, exact=True), 30)
            self.sleep(1)
            new = [x.strip() for x in main.inner_text().split("\n") if x.strip() and x not in before]
            store.code_done(name, c)
            out.append(c + (": " + " ".join(new)[:100] if new else ""))
        return out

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
            if self.wake():
                self.nav("Auto GLXH")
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
            soft("sự kiện", spin)                 # có sự kiện bắt nhận nhiệm vụ TRƯỚC khi đá
            if self.cfg.get("codes"):
                done = soft("nhập code", lambda: self.codes(name))
                if done:
                    self.log(f"{name}: code {'; '.join(done)}")
            if self.cfg.get("predict"):
                tell("Dự đoán trận")
                self.log(f"{name}: {soft('dự đoán', self.predict) or 'dự đoán bị lỗi'}")
            if n > already:
                step = "GLXH"
                tell(f"Đá {already}/{n}")
                row["matches_played"] = already + self.glxh(n - already, lambda k: tell(f"Đá {already + k}/{n}"))
                soft("sự kiện", spin)
            tell("Mở quà")
            got = soft("mở quà", self.gifts)      # sau lượt quay cuối để mở được cả quà vừa trúng
            if got:
                self.log(f"{name}: {', '.join(got)}")
            soft("quỹ JP", lambda: on_jp(self.jackpot()))
            soft("tài nguyên", res)
            short = n and row["matches_played"] < n
            row["status"] = "thiếu trận" if short else ("xong, có lỗi phụ" if notes else "xong")
        except Stopped:
            row["status"] = "đã dừng"
        except Exception as e:  # noqa
            self.dump(f"{step}_{name}")
            row["status"] = "cần đăng nhập lại" if "mục Tài khoản" in str(e) else f"lỗi {step}"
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
