"""Clientes de LLM com uma interface única.

    client.decide(system, text, image_png) -> LLMResult (chamadas de ferramenta)
    client.summarize(system, text)         -> LLMResult (texto)

O GeminiClient fala direto com a API REST do Gemini (só biblioteca padrão),
lê a chave da variável de ambiente GEMINI_API_KEY e calcula o custo de cada
chamada. O MockLLM responde sem rede, para testes e para o modo --mock.
Para outro provedor (Claude, um modelo local no Ollama), basta escrever
outra classe com os mesmos dois métodos.
"""

from __future__ import annotations

import base64
import json
import os
import random
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .tools import TOOL_DECLARATIONS

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(RuntimeError):
    pass


class QuotaExhausted(LLMError):
    """Cota do provedor acabou (por exemplo, o limite diário do plano grátis)."""


@dataclass
class LLMResult:
    calls: list[dict] = field(default_factory=list)
    text: str = ""
    thoughts: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_thoughts: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    finish_reason: str = ""
    model: str = ""


class RateLimiter:
    def __init__(self, per_minute: float, sleep=time.sleep, clock=time.monotonic):
        self.interval = 60.0 / per_minute if per_minute and per_minute > 0 else 0.0
        self.sleep = sleep
        self.clock = clock
        self._last: float | None = None

    def wait(self) -> None:
        if self.interval and self._last is not None:
            remaining = self.interval - (self.clock() - self._last)
            if remaining > 0:
                self.sleep(remaining)
        self._last = self.clock()


def model_prices(lc: dict) -> tuple[float, float]:
    """Preço (entrada, saída) por milhão de tokens do modelo configurado.

    A tabela [llm.prices] manda; price_input_per_m/price_output_per_m só valem para um
    modelo que não está nela. Sem preço nenhum, não roda: o teto de gasto depende disso.
    """
    model = lc.get("model", "")
    table = lc.get("prices") or {}
    if model in table:
        pin, pout = table[model]
        return float(pin), float(pout)
    if "price_input_per_m" in lc and "price_output_per_m" in lc:
        return float(lc["price_input_per_m"]), float(lc["price_output_per_m"])
    raise LLMError(
        f"O modelo {model!r} não tem preço em [llm.prices] no config.toml. Adicione o preço "
        "(entrada e saída por 1 milhão de tokens) antes de rodar, para o teto de gasto valer."
    )


def cost_of(tokens_in: int, tokens_out: int, price_in_per_m: float, price_out_per_m: float) -> float:
    return tokens_in * price_in_per_m / 1e6 + tokens_out * price_out_per_m / 1e6


def _urllib_transport(url: str, headers: dict, body: bytes, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


class GeminiClient:
    def __init__(self, cfg: dict, api_key: str | None = None, transport=None, sleep=time.sleep):
        lc = cfg["llm"]
        self.model = lc["model"]
        self.price_in, self.price_out = model_prices(lc)
        self.temperature = float(lc.get("temperature", 1.0))
        self.max_output_tokens = int(lc.get("max_output_tokens", 1024))
        self.thinking_level = lc.get("thinking_level") or ""
        self.include_thoughts = bool(lc.get("include_thoughts", True))
        self.timeout = float(lc.get("timeout_s", 60))
        self.max_retries = int(lc.get("max_retries", 4))
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not self.api_key:
            raise LLMError(
                "Falta a chave da API do Gemini. Crie uma no Google AI Studio e defina a variável "
                "de ambiente GEMINI_API_KEY (ou coloque no arquivo .env)."
            )
        self.transport = transport or _urllib_transport
        self.sleep = sleep
        self.limiter = RateLimiter(float(lc.get("max_requests_per_minute", 0)), sleep=sleep)
        self._thinking_ok = True

    # -- API pública -------------------------------------------------------
    def decide(self, system: str, text: str, image_png: bytes | None) -> LLMResult:
        parts: list[dict] = [{"text": text}]
        if image_png:
            parts.append({"inlineData": {"mimeType": "image/png",
                                         "data": base64.b64encode(image_png).decode("ascii")}})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "tools": [{"functionDeclarations": TOOL_DECLARATIONS}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY"}},
        }
        return self._generate(body)

    def summarize(self, system: str, text: str) -> LLMResult:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
        }
        return self._generate(body)

    # -- detalhes ----------------------------------------------------------
    def _generation_config(self) -> dict:
        gc = {"temperature": self.temperature, "maxOutputTokens": self.max_output_tokens}
        if self._thinking_ok and (self.thinking_level or self.include_thoughts):
            tc: dict = {}
            if self.thinking_level:
                tc["thinkingLevel"] = self.thinking_level
            if self.include_thoughts:
                tc["includeThoughts"] = True
            gc["thinkingConfig"] = tc
        return gc

    def _generate(self, body: dict) -> LLMResult:
        url = GEMINI_URL.format(model=self.model)
        attempt = 0
        while True:
            body["generationConfig"] = self._generation_config()
            headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}
            self.limiter.wait()
            t0 = time.monotonic()
            try:
                status, raw = self.transport(url, headers, json.dumps(body).encode("utf-8"), self.timeout)
            except (OSError, TimeoutError) as err:
                status, raw = 0, str(err).encode()
            latency = int((time.monotonic() - t0) * 1000)
            if status == 200:
                return self._parse(json.loads(raw), latency)

            message, retry_after, per_day = _parse_error(raw)
            if status == 400 and self._thinking_ok and "think" in message.lower():
                # Modelo não aceita a configuração de raciocínio: tenta sem ela.
                self._thinking_ok = False
                continue
            if status == 429 and per_day:
                raise QuotaExhausted(f"cota diária do Gemini esgotada: {message}")
            retryable = status in (0, 429, 500, 502, 503, 504)
            if not retryable or attempt >= self.max_retries:
                if status == 429:
                    raise QuotaExhausted(f"limite de uso do Gemini atingido: {message}")
                raise LLMError(f"Gemini respondeu HTTP {status}: {message}")
            if retry_after is not None:
                delay = retry_after
            elif status == 503:
                # Modelo sobrecarregado ("high demand"): costuma passar em minutos, então espera mais.
                delay = min(120.0, 10.0 * 2.0 ** attempt + random.random())
            else:
                delay = min(60.0, 2.0 ** attempt + random.random())
            self.sleep(delay)
            attempt += 1

    def _parse(self, data: dict, latency: int) -> LLMResult:
        usage = data.get("usageMetadata") or {}
        tin = int(usage.get("promptTokenCount") or 0)
        tout = int(usage.get("candidatesTokenCount") or 0)
        tthought = int(usage.get("thoughtsTokenCount") or 0)
        res = LLMResult(tokens_in=tin, tokens_out=tout, tokens_thoughts=tthought,
                        cost_usd=cost_of(tin, tout + tthought, self.price_in, self.price_out),
                        latency_ms=latency, model=data.get("modelVersion") or self.model)
        cands = data.get("candidates") or []
        if not cands:
            block = (data.get("promptFeedback") or {}).get("blockReason")
            res.finish_reason = f"sem resposta ({block or 'vazio'})"
            return res
        cand = cands[0]
        res.finish_reason = cand.get("finishReason") or ""
        texts, thoughts = [], []
        for part in (cand.get("content") or {}).get("parts") or []:
            if "functionCall" in part:
                fc = part["functionCall"]
                res.calls.append({"name": fc.get("name"), "args": fc.get("args") or {}})
            elif part.get("thought"):
                thoughts.append(part.get("text") or "")
            elif "text" in part:
                texts.append(part["text"])
        res.text = "\n".join(t for t in texts if t).strip()
        res.thoughts = "\n".join(t for t in thoughts if t).strip()
        return res


def _parse_error(raw: bytes) -> tuple[str, float | None, bool]:
    """Devolve (mensagem, segundos para tentar de novo, se é cota diária)."""
    try:
        err = json.loads(raw).get("error") or {}
    except (ValueError, AttributeError):
        return raw.decode("utf-8", "replace")[:300], None, False
    message = str(err.get("message") or "")[:500]
    retry_after = None
    per_day = False
    for detail in err.get("details") or []:
        kind = detail.get("@type", "")
        if kind.endswith("RetryInfo"):
            m = re.match(r"([\d.]+)s", str(detail.get("retryDelay", "")))
            if m:
                retry_after = float(m.group(1))
        if kind.endswith("QuotaFailure"):
            for v in detail.get("violations") or []:
                if "perday" in str(v.get("quotaId", "")).lower():
                    per_day = True
    return message, retry_after, per_day


class MockLLM:
    """LLM de mentira: anda pelo mundo do emulador falso, sem rede e sem custo real."""

    PLAN = [
        ["DOWN", "DOWN", "DOWN", "DOWN", "DOWN"],
        ["DOWN", "DOWN", "DOWN", "DOWN", "DOWN"],
        ["DOWN", "DOWN", "DOWN", "DOWN", "DOWN"],
        ["RIGHT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"],
        ["RIGHT", "RIGHT", "RIGHT", "RIGHT", "RIGHT"],
        ["RIGHT", "A"],
        ["A"],
        ["LEFT", "LEFT", "LEFT", "LEFT", "LEFT"],
        ["LEFT", "LEFT", "LEFT", "LEFT", "LEFT"],
        ["UP", "UP", "UP", "UP", "UP"],
        ["UP", "UP", "UP", "UP", "UP"],
    ]

    def __init__(self, cfg: dict | None = None, stuck: bool = False):
        lc = (cfg or {}).get("llm", {})
        self.price_in = float(lc.get("price_input_per_m", 0.25))
        self.price_out = float(lc.get("price_output_per_m", 1.50))
        self.model = "mock"
        self.calls = 0
        self.stuck = stuck

    def decide(self, system: str, text: str, image_png: bytes | None) -> LLMResult:
        step = self.calls
        self.calls += 1
        buttons = ["A"] if self.stuck else self.PLAN[step % len(self.PLAN)]
        calls = [{"name": "press_buttons",
                  "args": {"buttons": buttons, "reason": f"passo {step} do plano de teste"}}]
        if step == 0:
            calls.insert(0, {"name": "set_goal", "args": {"goal": "Sair de casa e explorar."}})
        if step % 7 == 3:
            calls.append({"name": "update_notes",
                          "args": {"section": "mapa", "text": f"Anotação do turno {step}."}})
        return self._result(calls, text, image_png, thoughts=f"(mock) vou apertar {' '.join(buttons)}")

    def summarize(self, system: str, text: str) -> LLMResult:
        res = self._result([], text, None)
        res.text = f"Resumo (mock) de {text.count(chr(10)) + 1} linhas."
        return res

    def _result(self, calls, text, image_png, thoughts: str = "") -> LLMResult:
        tin = 600 + len(text) // 4 + (260 if image_png else 0)
        tout = 60
        return LLMResult(calls=calls, thoughts=thoughts, tokens_in=tin, tokens_out=tout,
                         cost_usd=cost_of(tin, tout, self.price_in, self.price_out),
                         latency_ms=1, finish_reason="STOP", model=self.model)


def make_llm(cfg: dict):
    provider = cfg["llm"]["provider"]
    if provider == "gemini":
        return GeminiClient(cfg)
    if provider == "mock":
        return MockLLM(cfg)
    raise LLMError(f"[llm].provider desconhecido: {provider}")
