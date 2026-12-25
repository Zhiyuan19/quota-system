"""模型调用重试策略的回归测试。

锁定：
1. MiniMax 的 500 `unknown error (1000)` 必须可重试（否则用户直接看到 InternalServerError）；
2. 4xx 不重试（提示参数/鉴权问题，重试也没用）；
3. 连接错误 / 超时 / 流式中断可重试；
4. 重试耗尽后给用户的是人话，不是原始 JSON。
"""
import httpx
import openai
import pytest

from app.agent.hermes_adapter import _StreamTruncated, _is_retryable
from app.api.agent import _friendly_llm_error

URL = "https://api.minimaxi.com/v1/chat/completions"


def _status_error(cls, code):
    req = httpx.Request("POST", URL)
    resp = httpx.Response(code, request=req, json={"error": {"message": "x"}})
    return cls("boom", response=resp, body=None)


def test_server_error_is_retryable():
    # MiniMax 抖动时就是这个：500 server_error unknown error (1000)
    assert _is_retryable(_status_error(openai.InternalServerError, 500))


def test_429_is_retryable():
    assert _is_retryable(_status_error(openai.RateLimitError, 429))


@pytest.mark.parametrize("cls,code", [
    (openai.BadRequestError, 400),
    (openai.AuthenticationError, 401),
    (openai.NotFoundError, 404),
])
def test_client_errors_are_not_retryable(cls, code):
    assert not _is_retryable(_status_error(cls, code))


def test_stream_truncated_is_retryable():
    assert _is_retryable(_StreamTruncated("no finish_reason"))


def test_friendly_message_hides_raw_json():
    msg = _friendly_llm_error(_status_error(openai.InternalServerError, 500))
    assert "MiniMax" in msg and "稍后重试" in msg
    assert "{type" not in msg and "http_code" not in msg
