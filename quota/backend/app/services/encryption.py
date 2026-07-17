"""
对称加密工具 — 用于加密存储用户的 LLM API Key

使用 Fernet（AES-128-CBC + HMAC-SHA256），密钥派生自 JWT_SECRET。
"""
import base64
import hashlib

from cryptography.fernet import Fernet

from app.config import JWT_SECRET


def _derive_key() -> bytes:
    """把 JWT_SECRET 派生为 32 字节 url-safe base64 密钥（Fernet 要求）"""
    digest = hashlib.sha256(JWT_SECRET.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


_FERNET = Fernet(_derive_key())


def encrypt_api_key(plain: str) -> str:
    """加密 API key 明文 → 密文（str，可直接存 Text 字段）"""
    if not plain:
        return ""
    return _FERNET.encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_api_key(cipher: str) -> str:
    """解密密文 → 明文；解密失败返回空串"""
    if not cipher:
        return ""
    try:
        return _FERNET.decrypt(cipher.encode("ascii")).decode("utf-8")
    except Exception:
        return ""