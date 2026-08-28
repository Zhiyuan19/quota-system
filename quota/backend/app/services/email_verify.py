"""注册邮箱验证码: 生成/内存存储/频控/校验。

单实例假设(单容器 uvicorn), 见设计文档 docs/superpowers/specs/2026-08-28-email-verification-design.md 第 6 节。
未来扩多副本时仅需把 _store 替换为 Redis/DB 实现, 对外函数签名不变。

两段式流程(API 层负责时序):
  1. check_rate_limit(email) -> 剩余秒数(0=可发)
  2. store_code(email) -> 明文码(已落内存), 调用方负责 await mailer 发送; 发送失败须 pop 掉该条目回滚
  3. verify_code(email, code) -> 成功删除条目; 失败/过期/作废 raise EmailVerifyError
"""
import hashlib
import re
import secrets
import time

from app.config import (
    EMAIL_DOMAIN_WHITELIST,
    EMAIL_CODE_TTL_SECONDS,
    EMAIL_SEND_INTERVAL_SECONDS,
    EMAIL_SEND_HOURLY_LIMIT,
    EMAIL_VERIFY_MAX_ATTEMPTS,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class EmailVerifyError(Exception):
    """验证码业务错误; status 用于映射 HTTP 状态码。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# {email: {"code_hash": str, "expires_at": float, "failed": int,
#          "sent_at": float, "hourly": [float]}}
_store: dict = {}


def normalize_email(email: str) -> str:
    """统一邮箱格式: 去首尾空白 + 转小写。"""
    return (email or "").strip().lower()


def domain_allowed(email: str) -> bool:
    """邮箱格式合法且域名在白名单内(精确匹配域名, 防子域绕过如 a@chinaccs.cn.evil.com)。"""
    e = normalize_email(email)
    if not EMAIL_RE.match(e):
        return False
    domain = e.partition("@")[2]
    return domain in EMAIL_DOMAIN_WHITELIST


def _hash_code(code: str) -> str:
    """只存哈希不存明文, 降低内存泄露风险。"""
    return hashlib.sha256(code.encode()).hexdigest()


def _cleanup(now: float | None = None) -> None:
    """清理过期条目(已过期且超过 1 小时窗口)与 hourly 窗口外时间戳。每次写入前顺带执行。"""
    now = now or time.time()
    for k in [
        k for k, v in _store.items()
        if v["expires_at"] < now and now - v["sent_at"] > 3600
    ]:
        _store.pop(k, None)
    for v in _store.values():
        v["hourly"] = [t for t in v.get("hourly", []) if now - t < 3600]


def check_rate_limit(email: str) -> int:
    """两级频控检查: 60s 重发间隔 + 每小时条数上限。返回剩余等待秒数(0=可发)。"""
    e = normalize_email(email)
    now = time.time()
    _cleanup(now)
    entry = _store.get(e)
    if entry:
        since = now - entry["sent_at"]
        if since < EMAIL_SEND_INTERVAL_SECONDS:
            return int(EMAIL_SEND_INTERVAL_SECONDS - since) + 1
        if len(entry["hourly"]) >= EMAIL_SEND_HOURLY_LIMIT:
            return int(3600 - (now - entry["hourly"][0])) + 1
    return 0


def store_code(email: str) -> str:
    """生成 6 位验证码(secrets, 密码学安全)并以哈希落内存, 返回明文码供发送。

    发送失败时 API 层必须 _store.pop(email) 回滚, 保证"先发信成功才算数"的状态语义。
    """
    e = normalize_email(email)
    now = time.time()
    _cleanup(now)
    entry = _store.get(e)
    code = "".join(secrets.choice("0123456789") for _ in range(6))
    _store[e] = {
        "code_hash": _hash_code(code),
        "expires_at": now + EMAIL_CODE_TTL_SECONDS,
        "failed": 0,
        "sent_at": now,
        "hourly": (entry.get("hourly", []) if entry else []) + [now],
    }
    return code


def verify_code(email: str, code: str) -> None:
    """校验验证码。成功即删除(一次性); 失败累计, 超上限作废; 过期即清。

    所有失败路径抛 EmailVerifyError(status=400)。
    """
    e = normalize_email(email)
    entry = _store.get(e)
    now = time.time()
    if not entry:
        raise EmailVerifyError(400, "请先获取验证码")
    if entry["expires_at"] < now:
        _store.pop(e, None)
        raise EmailVerifyError(400, "验证码已过期, 请重新发送")
    if entry["code_hash"] != _hash_code((code or "").strip()):
        entry["failed"] += 1
        if entry["failed"] >= EMAIL_VERIFY_MAX_ATTEMPTS:
            _store.pop(e, None)
            raise EmailVerifyError(400, "错误次数过多, 验证码已作废, 请重新发送")
        raise EmailVerifyError(400, "验证码错误")
    _store.pop(e, None)
