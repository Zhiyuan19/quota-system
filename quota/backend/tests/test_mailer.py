"""mailer 单元测试: 模板渲染 + 发送委托(monkeypatch aiosmtplib.send)"""
import pytest
from app.services import mailer


async def test_render_html_contains_code():
    html = mailer.render_code_html("385921")
    assert "385921" in html
    assert "通信工程概预算系统" in html


async def test_send_verification_code_uses_smtp(monkeypatch):
    captured = {}

    async def fake_send(msg, **kwargs):
        captured["msg"] = msg
        captured["kwargs"] = kwargs

    monkeypatch.setattr(mailer.aiosmtplib, "send", fake_send)
    await mailer.send_verification_code("u@chinaccs.cn", "246810")
    assert captured["msg"]["To"] == "u@chinaccs.cn"
    # MIMEText utf-8 的 payload 是 base64, 解码后断言
    body = captured["msg"].get_payload(decode=True).decode("utf-8")
    assert "246810" in body
    assert captured["kwargs"]["hostname"] == mailer.SMTP_HOST
    assert captured["kwargs"]["timeout"] == 10
