"""Agentes local, OpenAI e DeepSeek."""

from __future__ import annotations

import base64
import json
import random
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any

from .actions import Action, VALID_BUTTONS
from .config import Settings


SYSTEM_PROMPT = """Voce controla Pokemon FireRed por um botao a cada decisao.
Seu objetivo e progredir no jogo autonomamente: atravesse dialogos, explore, lute e evite ciclos.
Use somente um botao permitido. Em menus e dialogos, normalmente use A ou B. Para caminhar,
use uma direcao por 6 a 20 frames. Responda estritamente conforme o schema JSON fornecido.
O historico contem apenas as decisoes recentes; use coordenadas e mapa para perceber repeticoes.
Obedeca gameContext: (0,0) com phase=title_intro_or_name NAO e um spawn no mapa.
Nunca afirme que andou, saiu de casa ou chegou a um lugar se as coordenadas nao mudaram.
Se positionUnchangedSteps crescer apos comandos de movimento, considere dialogo, menu ou obstaculo
e tente A, B ou outra direcao. Baseie o motivo somente em evidencias do estado recebido."""


class Agent(ABC):
    @abstractmethod
    def decide(self, state: dict[str, Any], history: list[dict[str, Any]]) -> Action:
        raise NotImplementedError

    def choose_name(self) -> str:
        return random.choice(("RED", "EMBER", "FLARE", "ORION", "NERO"))

    def choose_gender(self) -> str:
        return random.choice(("boy", "girl"))

    def choose_rival_name(self, player_name: str = "") -> str:
        player_name = player_name.upper()
        choices = tuple(
            name
            for name in ("BLUE", "GARY", "ASH", "BLAZE", "NOVA")
            if name != player_name
        )
        return random.choice(choices or ("BLUE",))


class RuleAgent(Agent):
    """Agente simples para testar o circuito completo sem gastar API."""

    def __init__(self) -> None:
        self._step = 0
        self._directions = ["UP", "RIGHT", "DOWN", "LEFT"]

    def decide(self, state: dict[str, Any], history: list[dict[str, Any]]) -> Action:
        self._step += 1
        if self._step <= 4:
            return Action("A" if self._step % 3 else "START", 3, "avancar tela inicial")
        if self._step % 6 == 0:
            return Action("A", 3, "interagir ou confirmar dialogo")
        direction = self._directions[(self._step // 6) % len(self._directions)]
        if random.random() < 0.15:
            direction = random.choice(self._directions)
        return Action(direction, 10, "exploracao local de teste")


class OpenAIAgent(Agent):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def decide(self, state: dict[str, Any], history: list[dict[str, Any]]) -> Action:
        user_data = {"estado_atual": state, "historico_recente": history[-12:]}
        schema = {
            "type": "object",
            "properties": {
                "button": {"type": "string", "enum": sorted(VALID_BUTTONS)},
                "frames": {"type": "integer", "minimum": 1, "maximum": 120},
                "reason": {"type": "string", "maxLength": 160},
            },
            "required": ["button", "frames", "reason"],
            "additionalProperties": False,
        }
        content: list[dict[str, Any]] = [
            {
                "type": "input_text",
                "text": json.dumps(user_data, ensure_ascii=False),
            }
        ]
        screenshot = self.settings.ipc_dir / "screen.png"
        try:
            encoded = base64.b64encode(screenshot.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:image/png;base64,{encoded}",
                    "detail": "low",
                }
            )
        except OSError:
            pass

        payload = {
            "model": self.settings.model,
            "instructions": SYSTEM_PROMPT,
            "input": [{"role": "user", "content": content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "pokemon_action",
                    "strict": True,
                    "schema": schema,
                }
            },
        }
        request = urllib.request.Request(
            self.settings.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"API respondeu HTTP {exc.code}: {details[:500]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Nao foi possivel acessar a API: {exc.reason}") from exc

        output_text = self._output_text(result)
        try:
            action = json.loads(output_text)
            return Action(action["button"], action["frames"], action.get("reason", ""))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Resposta de agente invalida: {output_text[:300]!r}") from exc

    @staticmethod
    def _output_text(response: dict[str, Any]) -> str:
        if isinstance(response.get("output_text"), str):
            return response["output_text"]
        for item in response.get("output", []):
            for content in item.get("content", []):
                if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                    return content["text"]
        raise RuntimeError("A API nao retornou output_text.")


class DeepSeekAgent(Agent):
    """Adaptador para o endpoint Chat Completions da DeepSeek."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def decide(self, state: dict[str, Any], history: list[dict[str, Any]]) -> Action:
        user_data = {"estado_atual": state, "historico_recente": history[-12:]}
        json_instruction = """Retorne somente um objeto JSON neste formato exato:
{"button":"UP","frames":10,"reason":"explorar caminho"}
button deve ser um de: A, B, SELECT, START, RIGHT, LEFT, UP, DOWN, R, L, WAIT.
frames deve ser um inteiro entre 1 e 120. reason deve ser uma frase curta."""
        payload = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT + "\n" + json_instruction},
                {
                    "role": "user",
                    "content": json.dumps(user_data, ensure_ascii=False),
                },
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "max_tokens": 250,
            "stream": False,
        }
        request = urllib.request.Request(
            self.settings.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        output_text = ""
        for attempt in range(2):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    result = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                details = exc.read().decode("utf-8", errors="replace")
                raise RuntimeError(
                    f"DeepSeek respondeu HTTP {exc.code}: {details[:500]}"
                ) from exc
            except urllib.error.URLError as exc:
                raise RuntimeError(
                    f"Nao foi possivel acessar a DeepSeek: {exc.reason}"
                ) from exc

            try:
                output_text = self._output_text(result)
                break
            except RuntimeError:
                if attempt == 1:
                    raise

        try:
            action = json.loads(output_text)
            return Action(action["button"], action["frames"], action.get("reason", ""))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"Resposta da DeepSeek invalida: {output_text[:300]!r}"
            ) from exc

    @staticmethod
    def _output_text(response: dict[str, Any]) -> str:
        try:
            content = response["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("A DeepSeek nao retornou choices[0].message.content.") from exc
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("A DeepSeek retornou uma resposta vazia.")
        return content

    def choose_name(self) -> str:
        instruction = """Crie um nome original e curto para o personagem atual de Pokemon.
Responda somente JSON no formato {"name":"NOME"}. Use de 3 a 7 letras maiusculas e
somente letras de A ate Z. Nao use numeros, espacos, acentos ou explicacoes."""
        payload = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": "Pense em um nome apropriado e memoravel."},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "max_tokens": 50,
            "stream": False,
        }
        request = urllib.request.Request(
            self.settings.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
            raw_name = json.loads(self._output_text(result)).get("name", "")
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return super().choose_name()
        clean_name = "".join(
            char for char in str(raw_name).upper() if "A" <= char <= "Z"
        )[:7]
        return clean_name if len(clean_name) >= 3 else super().choose_name()

    def choose_gender(self) -> str:
        instruction = """Escolha o genero do personagem para uma nova aventura Pokemon.
Pense livremente, mas responda somente JSON: {"gender":"boy"} ou {"gender":"girl"}.
Nao inclua explicacoes fora do JSON."""
        payload = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": "Escolha o protagonista desta aventura."},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "max_tokens": 30,
            "stream": False,
        }
        request = urllib.request.Request(
            self.settings.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
            gender = str(json.loads(self._output_text(result)).get("gender", "")).lower()
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return super().choose_gender()
        return gender if gender in ("boy", "girl") else super().choose_gender()

    def choose_rival_name(self, player_name: str = "") -> str:
        instruction = f"""Crie um nome curto para o rival do protagonista de Pokemon.
O protagonista se chama {player_name or 'DESCONHECIDO'}; escolha outro nome.
Responda somente JSON no formato {{"name":"NOME"}}. Use de 3 a 7 letras maiusculas
e somente letras de A ate Z. Nao use numeros, espacos, acentos ou explicacoes."""
        payload = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": "Escolha um nome memoravel para o rival."},
            ],
            "response_format": {"type": "json_object"},
            "thinking": {"type": "disabled"},
            "max_tokens": 50,
            "stream": False,
        }
        request = urllib.request.Request(
            self.settings.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
            raw_name = json.loads(self._output_text(result)).get("name", "")
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return super().choose_rival_name(player_name)
        clean_name = "".join(
            char for char in str(raw_name).upper() if "A" <= char <= "Z"
        )[:7]
        if len(clean_name) < 3 or clean_name == player_name.upper():
            return super().choose_rival_name(player_name)
        return clean_name


def create_agent(settings: Settings) -> Agent:
    if settings.agent == "openai":
        return OpenAIAgent(settings)
    if settings.agent == "deepseek":
        return DeepSeekAgent(settings)
    return RuleAgent()
