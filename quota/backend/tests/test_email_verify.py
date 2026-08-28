"""email_verify 单元测试(纯内存, 不需要 DB/SMTP)"""
import time
import pytest
from app.services import email_verify as ev


@pytest.fixture(autouse=True)
def _reset_store():
    ev._store.clear()
    yield
    ev._store.clear()


def test_domain_allowed():
    assert ev.domain_allowed("a@chinaccs.cn") is True
    assert ev.domain_allowed("A@ChinaCCS.cn") is True
    assert ev.domain_allowed("a@gmail.com") is False
    assert ev.domain_allowed("not-an-email") is False
    assert ev.domain_allowed("a@chinaccs.cn.evil.com") is False
    assert ev.domain_allowed("") is False


def test_normalize_email():
    assert ev.normalize_email("  A@ChinaCCS.CN ") == "a@chinaccs.cn"


def test_generate_and_verify_roundtrip():
    email = "u1@chinaccs.cn"
    assert ev.check_rate_limit(email) == 0
    code = ev.store_code(email)
    assert len(code) == 6 and code.isdigit()
    ev.verify_code(email, code)  # 不抛异常即成功
    assert email not in ev._store  # 成功后删除


def test_verify_wrong_code_counts_attempts():
    email = "u2@chinaccs.cn"
    code = ev.store_code(email)
    wrong = "000000" if code != "000000" else "111111"
    for i in range(4):
        with pytest.raises(ev.EmailVerifyError) as ei:
            ev.verify_code(email, wrong)
        assert ei.value.status == 400
        assert "验证码错误" in ei.value.message
    # 第 5 次: 触发作废, 提示重新发送
    with pytest.raises(ev.EmailVerifyError) as ei:
        ev.verify_code(email, wrong)
    assert "重新发送" in ei.value.message
    # 作废后即使输对也不行
    with pytest.raises(ev.EmailVerifyError):
        ev.verify_code(email, code)
    assert email not in ev._store


def test_verify_expired_code():
    email = "u3@chinaccs.cn"
    code = ev.store_code(email)
    ev._store[email]["expires_at"] -= ev.EMAIL_CODE_TTL_SECONDS + 1
    with pytest.raises(ev.EmailVerifyError) as ei:
        ev.verify_code(email, code)
    assert "过期" in ei.value.message
    assert email not in ev._store  # 过期条目被清掉


def test_verify_no_code_sent():
    with pytest.raises(ev.EmailVerifyError) as ei:
        ev.verify_code("nobody@chinaccs.cn", "123456")
    assert ei.value.status == 400
    assert "请先获取验证码" in ei.value.message


def test_rate_limit_interval():
    email = "u4@chinaccs.cn"
    assert ev.check_rate_limit(email) == 0
    ev.store_code(email)
    r2 = ev.check_rate_limit(email)
    assert r2 > 0  # 60s 内第二次被拒并返回剩余秒数


def test_rate_limit_hourly():
    email = "u5@chinaccs.cn"
    now = time.time()
    for i in range(ev.EMAIL_SEND_HOURLY_LIMIT):
        code = ev.store_code(email)
        # 回拨 sent_at 与 hourly, 绕开 60s 间隔, 但保留 1 小时窗口内
        ev._store[email]["sent_at"] = now - 120 * (i + 1)
        ev._store[email]["hourly"] = [now - 120 * (j + 1) for j in range(i + 1)]
    r = ev.check_rate_limit(email)
    assert r > 0  # 小时限额已满


def test_cleanup_on_store():
    email = "u6@chinaccs.cn"
    now = time.time()
    ev._store[email] = {"code_hash": "x", "expires_at": now - 10,
                        "failed": 0, "sent_at": now - 9999, "hourly": []}
    ev._cleanup()
    assert email not in ev._store


def test_store_code_keeps_hourly_history():
    email = "u7@chinaccs.cn"
    now = time.time()
    ev.store_code(email)
    ev._store[email]["sent_at"] = now - 120  # 绕开间隔
    ev.store_code(email)
    assert len(ev._store[email]["hourly"]) == 2  # 两次发送都计入小时窗口
