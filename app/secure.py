"""Mã hóa mật khẩu lưu trên máy.

Trên Windows dùng DPAPI: chỉ đúng tài khoản Windows này, trên máy này, mới giải mã được.
Chép file dữ liệu sang máy khác thì mật khẩu không đọc được (phải nhập lại).
Trên hệ điều hành khác (chỉ dùng khi thử nghiệm) chỉ mã hóa base64, KHÔNG an toàn.
"""
import base64
import sys

_WIN = sys.platform == "win32"


def _win_crypt(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    src = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI lỗi")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def encrypt(text: str) -> str:
    if not text:
        return ""
    raw = text.encode("utf-8")
    if _WIN:
        try:
            return "dpapi:" + base64.b64encode(_win_crypt(raw, True)).decode()
        except Exception:
            pass
    return "b64:" + base64.b64encode(raw).decode()


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        if value.startswith("dpapi:"):
            return _win_crypt(base64.b64decode(value[6:]), False).decode("utf-8")
        if value.startswith("b64:"):
            return base64.b64decode(value[4:]).decode("utf-8")
    except Exception:
        return ""
    return value  # dữ liệu cũ chưa mã hóa
