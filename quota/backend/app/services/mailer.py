"""SMTP 邮件发送(注册验证码)。

公司内网 Exchange: 25 明文默认; SMTP_PORT=587 时 STARTTLS; =465 时隐式 TLS。
发送失败向上抛 aiosmtplib 异常, 由 API 层捕获转 502 并回滚验证码存储。
"""
import logging
from email.header import Header
from email.mime.text import MIMEText

import aiosmtplib

from app.config import (
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_FROM,
    SMTP_PORT,
    SMTP_START_TLS,
    SMTP_USER,
)

logger = logging.getLogger(__name__)


def render_code_html(code: str) -> str:
    """验证码邮件正文(纯排版 HTML, 不夹带链接/图片, 内网客户端兼容最稳)。"""
    minutes = 600 // 60
    return f"""
    <div style="font-family: Arial, 'Microsoft YaHei', sans-serif; max-width: 480px; margin: 0 auto;">
      <h2 style="color:#0f172a;">通信工程概预算系统</h2>
      <p>您正在注册通信工程概预算系统, 验证码如下:</p>
      <p style="font-size: 28px; font-weight: bold; letter-spacing: 6px;
         color:#0ea5e9; margin: 16px 0;">{code}</p>
      <p style="color:#64748b;">{minutes} 分钟内有效。如非本人操作, 请忽略此邮件。</p>
    </div>"""


async def send_verification_code(to_email: str, code: str) -> None:
    """异步发送验证码邮件(不阻塞事件循环), 10s 超时。"""
    msg = MIMEText(render_code_html(code), "html", "utf-8")
    msg["Subject"] = Header("【通信工程概预算系统】您的邮箱验证码", "utf-8")
    msg["From"] = SMTP_FROM
    msg["To"] = to_email
    await aiosmtplib.send(
        msg,
        hostname=SMTP_HOST,
        port=SMTP_PORT,
        username=SMTP_USER or None,
        password=SMTP_PASSWORD or None,
        start_tls=SMTP_START_TLS and SMTP_PORT == 587,
        use_tls=SMTP_PORT == 465,
        timeout=10,
    )
    logger.info("验证码邮件已发送: %s", to_email)
