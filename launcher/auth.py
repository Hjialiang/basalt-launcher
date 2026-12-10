"""单用户登录：PBKDF2 口令散列 + 内存会话 + 失败限流。

设计取舍：
- 只有一个账号，账号名可改，密码用 PBKDF2-HMAC-SHA256（20 万轮 + 16 字节随机盐）存散列；
- 会话只活在内存里（启动器重启即失效），cookie 是 HttpOnly + SameSite=Lax；
- 本机（127.0.0.1 / ::1）不走登录，局域网/浏览器访问才要。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time

ITERATIONS = 200_000
SESSION_COOKIE = "basalt_session"
LOCK_AFTER = 5            # 默认：连续失败几次开始锁
LOCK_SECONDS = 1800       # 默认：锁多久（30 分钟）
SESSION_HOURS = 24

_sessions: dict[str, float] = {}
_fails: dict[str, list[float]] = {}


# ---------- 口令 ----------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, expected = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(digest.hex(), expected)
    except Exception:      # noqa: BLE001
        return False


def password_is_set(stored: str) -> bool:
    return bool(stored) and stored.startswith("pbkdf2_sha256$")


# ---------- 会话 ----------
def new_session(hours: float = SESSION_HOURS) -> str:
    token = secrets.token_urlsafe(32)
    _sessions[token] = time.time() + max(0.1, hours) * 3600
    return token


def session_valid(token: str) -> bool:
    if not token:
        return False
    expiry = _sessions.get(token)
    if expiry is None:
        return False
    if expiry < time.time():
        _sessions.pop(token, None)
        return False
    return True


def drop_session(token: str) -> None:
    _sessions.pop(token or "", None)


def drop_all_sessions() -> None:
    _sessions.clear()


def session_count() -> int:
    now = time.time()
    for key, expiry in list(_sessions.items()):
        if expiry < now:
            _sessions.pop(key, None)
    return len(_sessions)


# ---------- 失败限流 ----------
def _recent(ip: str, window: float) -> list[float]:
    now = time.time()
    hits = [t for t in _fails.get(ip, []) if now - t < window]
    if hits:
        _fails[ip] = hits
    else:
        _fails.pop(ip, None)
    return hits


def locked_for(ip: str, max_fails: int = LOCK_AFTER, lock_seconds: float = LOCK_SECONDS) -> float:
    """还要锁多久（秒）；0 表示没锁。"""
    max_fails = max(1, int(max_fails or LOCK_AFTER))
    lock_seconds = max(1.0, float(lock_seconds or LOCK_SECONDS))
    hits = _recent(ip, lock_seconds)
    if len(hits) < max_fails:
        return 0.0
    return max(0.0, lock_seconds - (time.time() - hits[0]))


def note_failure(ip: str, max_fails: int = LOCK_AFTER, lock_seconds: float = LOCK_SECONDS) -> float:
    max_fails = max(1, int(max_fails or LOCK_AFTER))
    lock_seconds = max(1.0, float(lock_seconds or LOCK_SECONDS))
    hits = _recent(ip, lock_seconds)
    hits.append(time.time())
    _fails[ip] = hits
    return locked_for(ip, max_fails, lock_seconds)


def clear_failures(ip: str) -> None:
    _fails.pop(ip, None)


def locked_ips(max_fails: int = LOCK_AFTER, lock_seconds: float = LOCK_SECONDS) -> list[str]:
    """当前被锁住的 IP 列表。"""
    return [ip for ip in list(_fails) if locked_for(ip, max_fails, lock_seconds) > 0]


def clear_all_failures() -> int:
    """解除所有锁定，返回清掉的记录数。"""
    count = len(_fails)
    _fails.clear()
    return count
