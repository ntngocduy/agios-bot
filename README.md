# Agios Bot – ứng dụng quản lý nhiều acc FC Online

Giao diện web chạy trên máy (127.0.0.1), cài bằng **AgiosBot-Setup.exe** 1 click, **cập nhật tự động từ GitHub Releases** (không cần gỡ bản cũ).
Dữ liệu (acc, cài đặt, kết quả) nằm ở `%LOCALAPPDATA%\AgiosBot\data` — cập nhật/cài lại không làm mất.

## Dành cho người dùng (tải và dùng)
1. Vào trang **Releases** của kho `ntngocduy/agios-bot` → tải **AgiosBot-Setup.exe** (bản mới nhất) → chạy. Không cần quyền Admin, không cần cài Python.
2. Windows có thể hiện *"Windows protected your PC"* vì bản cài chưa ký số: bấm **More info → Run anyway**.
3. Mở **Agios Bot** (lối tắt trên Desktop / Start). Lần đầu có màn hình chào hướng dẫn điền: tài khoản bot agios.top (tab Cài đặt), link trang sự kiện (tab Cài đặt), danh sách acc Garena (tab Tài khoản).
4. Cần Microsoft Edge hoặc Chrome (Windows có sẵn Edge).
5. Cập nhật: tab Cài đặt → **Kiểm tra / Cập nhật**. Dữ liệu của bạn được giữ nguyên.

> Đọc **DISCLAIMER.md** trước khi dùng: có rủi ro khóa acc, tính năng săn JP tiêu FC thật, và app tự cập nhật từ kho GitHub của tác giả. Dùng cho acc của chính bạn, miễn phí, không bán lại.

## 1. (Dành cho tác giả) Tạo kho GitHub và build Setup.exe
1. Tạo tài khoản GitHub (bật 2FA). Tạo repo mới, ví dụ `agios-bot` (**Public** là dễ nhất; nếu **Private** thì mỗi máy cần GitHub token chỉ-đọc, nhập ở tab Cài đặt).
2. Giải nén thư mục này, đẩy toàn bộ lên repo (GitHub Desktop hoặc `git push`).
3. Tạo bản phát hành đầu tiên: trên GitHub → Releases → *Draft a new release* → tag `v1.0.0` → Publish. (Hoặc `git tag v1.0.0 && git push --tags`.)
4. Chờ tab **Actions** chạy xong (~5–10 phút). Trang Release sẽ có `AgiosBot-Setup.exe`, `app-update.zip`, `app-update.zip.sha256`.
5. Gửi `AgiosBot-Setup.exe` cho máy khác, chạy là cài xong (không cần quyền Admin, không cần cài Python).

## 2. Mỗi máy: thiết lập 1 lần
Mở app → tab **Cài đặt**: nhập tài khoản/mật khẩu bot agios, ô **Kho GitHub** = `ten-ban/agios-bot`. Cần Microsoft Edge hoặc Chrome (Windows có sẵn Edge).

## 3. Phát hành bản cập nhật
Sửa code → đẩy lên → tạo tag mới `v1.0.1` (số phải tăng). Các máy sẽ thấy thông báo "Có bản mới" trong app, bấm **Cập nhật** → app tự tải, kiểm tra sha256, khởi động lại. Nếu bản mới lỗi lúc khởi động, app tự quay về bản cũ.
Chỉ khi `manifest.json` có `min_runtime` lớn hơn launcher hiện tại (hiếm: đổi Python/thư viện) thì mới phải cài lại bằng Setup.exe — dữ liệu vẫn giữ.

## 4. Lưu ý an toàn
- Ai ghi được vào repo = chạy được code trên mọi máy đã cài. Bật 2FA, không chia sẻ quyền ghi, không đưa mật khẩu/acc vào repo.
- Mật khẩu lưu mã hóa DPAPI theo user Windows (không đọc được trên máy/tài khoản khác).
- Agios giới hạn **5 phút / lần đổi acc Garena** → chế độ "Chỉ nhận quà" khoảng 5 phút/acc; app tự chờ, không lách.
- Dùng bot có thể vi phạm điều khoản của agios/Garena; tự chịu rủi ro.

## Chưa kiểm thử thực tế
Đã test (giả lập agios): giao diện, chạy nhiều acc, chờ giới hạn 5 phút, nút Dừng, cập nhật + rollback.
Chưa test: build Setup.exe/GitHub Actions, DPAPI, mở Edge/Chrome thật, và các bước GLXH/quay sự kiện trên agios.top thật. Lần chạy thật đầu tiên hãy thử 1 acc; nếu lỗi, gửi file trong `data\debug` để sửa qua bản cập nhật.

## Dev
`python installer/build.py --version v1.0.0 --skip-runtime` tạo `dist/app-update.zip`.
