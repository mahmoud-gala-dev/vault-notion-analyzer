"""PIN و جلسات الواجهة.

الـPIN بيتخزن hashed بـPBKDF2-HMAC-SHA256 مع salt عشوائي، عمره ما بيتخزن كنص.
الجلسات في الذاكرة بس، وبتموت لما السيرفر يقفل.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Dict, Tuple

ITERATIONS = 260_000
ALGORITHM = "pbkdf2_sha256"


def hash_pin(pin: str, salt: bytes = None, iterations: int = ITERATIONS) -> str:
    """`pbkdf2_sha256$iterations$salt_hex$hash_hex`."""
    pin = str(pin)
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return f"{ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", str(pin).encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def validate_pin_format(pin: str) -> Tuple[bool, str]:
    pin = str(pin or "").strip()
    if not pin.isdigit():
        return False, "الـPIN لازم يكون أرقام بس."
    if len(pin) < 4 or len(pin) > 12:
        return False, "طول الـPIN من 4 لـ12 رقم."
    if pin in ("1234", "0000", "1111", "123456"):
        return False, "الـPIN ده سهل جدًا، اختار رقم تاني."
    return True, ""


class Sessions:
    """جلسات في الذاكرة بعد تسجيل الدخول."""

    def __init__(self, ttl_seconds: int = 12 * 3600) -> None:
        self.ttl = ttl_seconds
        self._tokens: Dict[str, float] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._tokens[token] = time.time() + self.ttl
        return token

    def valid(self, token: str) -> bool:
        if not token:
            return False
        with self._lock:
            expiry = self._tokens.get(token)
            if not expiry:
                return False
            if expiry < time.time():
                self._tokens.pop(token, None)
                return False
            return True

    def destroy(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(token, None)

    def clear(self) -> None:
        """يمسح كل الجلسات (بعد تغيير الـPIN)."""
        with self._lock:
            self._tokens.clear()


class LoginThrottle:
    """حماية بسيطة من التخمين: بعد 5 محاولات غلط، قفل دقيقة."""

    def __init__(self, max_attempts: int = 5, lock_seconds: int = 60) -> None:
        self.max_attempts = max_attempts
        self.lock_seconds = lock_seconds
        self.failures = 0
        self.locked_until = 0.0
        self._lock = threading.Lock()

    def check(self) -> Tuple[bool, int]:
        with self._lock:
            remaining = int(self.locked_until - time.time())
            if remaining > 0:
                return False, remaining
            return True, 0

    def fail(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.max_attempts:
                self.locked_until = time.time() + self.lock_seconds
                self.failures = 0

    def reset(self) -> None:
        with self._lock:
            self.failures = 0
            self.locked_until = 0.0
