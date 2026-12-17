import json

import pytest

from agent.config import load_config
from agent.llm import GeminiClient, LLMError, QuotaExhausted


def cfg():
    c = load_config(overrides={"llm": {"model": "gemini-teste", "max_requests_per_minute": 0,
                                       "price_input_per_m": 0.25, "price_output_per_m": 1.5}})
    return c


OK_BODY = {
    "candidates": [{
        "finishReason": "STOP",
        "content": {"parts": [
            {"text": "vejo uma casa", "thought": True},
            {"functionCall": {"name": "press_buttons", "args": {"buttons": ["UP"], "reason": "porta"}}},
        ]},
    }],
    "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 200},
    "modelVersion": "gemini-teste-001",
}


class FakeTransport:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, url, headers, body, timeout):
        self.requests.append({"url": url, "headers": headers, "body": json.loads(body)})
        status, data = self.replies.pop(0)
        return status, json.dumps(data).encode()


def test_request_and_parse():
    t = FakeTransport([(200, OK_BODY)])
    client = GeminiClient(cfg(), api_key="segredo", transport=t, sleep=lambda s: None)
    res = client.decide("sistema", "turno 1", b"\x89PNG fake")
    req = t.requests[0]
    assert "segredo" not in req["url"]
    assert req["headers"]["x-goog-api-key"] == "segredo"
    assert req["url"].endswith("/models/gemini-teste:generateContent")
    body = req["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "sistema"
    parts = body["contents"][0]["parts"]
    assert parts[0]["text"] == "turno 1" and parts[1]["inlineData"]["mimeType"] == "image/png"
    assert body["toolConfig"]["functionCallingConfig"]["mode"] == "ANY"
    names = [f["name"] for f in body["tools"][0]["functionDeclarations"]]
    assert names == ["press_buttons", "update_notes", "set_goal"]
    assert body["generationConfig"]["thinkingConfig"]["includeThoughts"] is True
    assert res.calls == [{"name": "press_buttons", "args": {"buttons": ["UP"], "reason": "porta"}}]
    assert res.thoughts == "vejo uma casa"
    # 1000 * 0.25/1M + (100 + 200) * 1.5/1M
    assert res.cost_usd == pytest.approx(0.00025 + 0.00045)
    assert res.model == "gemini-teste-001"


def test_retry_on_rate_limit_then_ok():
    err = {"error": {"code": 429, "message": "slow down", "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3s"}]}}
    slept = []
    t = FakeTransport([(429, err), (200, OK_BODY)])
    client = GeminiClient(cfg(), api_key="k", transport=t, sleep=slept.append)
    res = client.decide("s", "t", None)
    assert res.calls and slept == [3.0]


def test_daily_quota_stops():
    err = {"error": {"code": 429, "message": "quota", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
         "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
    client = GeminiClient(cfg(), api_key="k", transport=FakeTransport([(429, err)]), sleep=lambda s: None)
    with pytest.raises(QuotaExhausted):
        client.decide("s", "t", None)


def test_drops_thinking_config_when_rejected():
    err = {"error": {"code": 400, "message": "Thinking level is not supported for this model."}}
    t = FakeTransport([(400, err), (200, OK_BODY)])
    client = GeminiClient(cfg(), api_key="k", transport=t, sleep=lambda s: None)
    client.decide("s", "t", None)
    assert "thinkingConfig" in t.requests[0]["body"]["generationConfig"]
    assert "thinkingConfig" not in t.requests[1]["body"]["generationConfig"]


def test_other_errors_raise():
    err = {"error": {"code": 403, "message": "API key not valid"}}
    client = GeminiClient(cfg(), api_key="k", transport=FakeTransport([(403, err)]), sleep=lambda s: None)
    with pytest.raises(LLMError):
        client.decide("s", "t", None)


def test_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(LLMError):
        GeminiClient(cfg())


def test_price_comes_from_model_table():
    from agent.llm import model_prices
    c = load_config(overrides={"llm": {"model": "gemini-3.8-flash"}})
    assert model_prices(c["llm"]) == (0.75, 3.75)
    # Preço avulso antigo não vale para um modelo que está na tabela.
    c["llm"].update({"price_input_per_m": 0.25, "price_output_per_m": 1.5})
    assert model_prices(c["llm"]) == (0.75, 3.75)
    client = GeminiClient(c, api_key="k", transport=FakeTransport([(200, OK_BODY)]), sleep=lambda s: None)
    res = client.decide("sys", "oi", None)
    assert res.cost_usd == pytest.approx((1000 * 0.75 + 300 * 3.75) / 1e6)


def test_model_without_price_does_not_run():
    c = load_config(overrides={"llm": {"model": "gemini-sem-preco"}})
    with pytest.raises(LLMError, match="não tem preço"):
        GeminiClient(c, api_key="k")


def test_overloaded_model_waits_longer():
    err = {"error": {"code": 503, "message": "This model is currently experiencing high demand."}}
    slept = []
    t = FakeTransport([(503, err), (503, err), (200, OK_BODY)])
    client = GeminiClient(cfg(), api_key="k", transport=t, sleep=slept.append)
    res = client.decide("s", "t", None)
    assert res.calls
    assert 10 <= slept[0] < 11 and 20 <= slept[1] < 21
