"""Camada de acesso ao modelo (Claude API).

- `structured()`  -> resposta validada por um schema Pydantic (saídas estruturadas).
- `research()`    -> pesquisa na internet com as ferramentas oficiais web_search/web_fetch
                     e devolve o texto + a lista de URLs realmente consultadas.
- `vision` é feito passando blocos de imagem no `content`.

Sem chave configurada, `AINotConfigured` é levantada e a interface mostra como
ativar — nunca são gerados resultados fictícios no lugar.
"""
from __future__ import annotations

import base64
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Type, TypeVar

from pydantic import BaseModel

from ..config import settings

T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AINotConfigured(RuntimeError):
    pass


class AIRefused(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, u) -> None:
        if u is None:
            return
        self.input_tokens += getattr(u, "input_tokens", 0) or 0
        self.output_tokens += getattr(u, "output_tokens", 0) or 0


@dataclass
class ResearchResult:
    text: str
    sources: list[dict] = field(default_factory=list)  # [{"url","title"}]

    @property
    def urls(self) -> set[str]:
        return {s["url"] for s in self.sources}


def image_block(path: str | Path) -> dict:
    p = Path(path)
    mime = mimetypes.guess_type(p.name)[0] or "image/jpeg"
    if mime not in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        mime = "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": mime,
                                        "data": base64.standard_b64encode(p.read_bytes()).decode()}}


def image_url_block(url: str) -> dict:
    return {"type": "image", "source": {"type": "url", "url": url}}


def pdf_block(path: str | Path) -> dict:
    return {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                           "data": base64.standard_b64encode(Path(path).read_bytes()).decode()}}


class LLM:
    def __init__(self, client=None, model: str | None = None, effort: str | None = None):
        self._client = client
        self.model = model or settings.ai_model
        self.effort = effort or settings.ai_effort
        self.usage = Usage()

    @property
    def client(self):
        if self._client is None:
            if not settings.ai_enabled:
                raise AINotConfigured(
                    "A IA ainda não está ativada. Defina ANTHROPIC_API_KEY no arquivo .env e reinicie o servidor.")
            import anthropic
            self._client = anthropic.Anthropic(max_retries=3, timeout=900)
        return self._client

    def _common(self, effort: str | None) -> dict:
        return dict(
            model=self.model,
            thinking={"type": "adaptive"},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        ), {"effort": effort or self.effort}

    @staticmethod
    def _check(resp) -> None:
        if getattr(resp, "stop_reason", None) == "refusal":
            raise AIRefused("O modelo recusou esta solicitação.")

    def structured(self, system: str, content: Any, schema: Type[T], *, effort: str | None = None,
                   max_tokens: int = 32000) -> T:
        common, oc = self._common(effort)
        messages = [{"role": "user", "content": content}]
        resp = self.client.beta.messages.parse(
            max_tokens=max_tokens, system=system, messages=messages,
            output_format=schema, output_config=oc, **common,
        )
        self.usage.add(resp.usage)
        self._check(resp)
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("Resposta da IA truncada (limite de tokens). Tente novamente.")
        out = resp.parsed_output
        if out is None:
            raise RuntimeError("A IA não devolveu uma resposta no formato esperado.")
        return out

    def research(self, system: str, prompt: str, *, max_searches: int = 8, effort: str | None = None,
                 allow_fetch: bool = True) -> ResearchResult:
        common, oc = self._common(effort)
        tools: list[dict] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": max_searches}]
        if allow_fetch:
            tools.append({"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": max_searches})
        messages: list[dict] = [{"role": "user", "content": prompt}]
        texts: list[str] = []
        sources: dict[str, str] = {}
        for _ in range(6):  # continua enquanto o servidor pausar o turno
            resp = self.client.beta.messages.create(
                max_tokens=32000, system=system, messages=messages, tools=tools, output_config=oc, **common)
            self.usage.add(resp.usage)
            self._check(resp)
            for b in resp.content:
                t = getattr(b, "type", "")
                if t == "text":
                    texts.append(b.text)
                    for c in getattr(b, "citations", None) or []:
                        u = getattr(c, "url", None)
                        if u:
                            sources.setdefault(u, getattr(c, "title", "") or "")
                elif t == "web_search_tool_result":
                    content = getattr(b, "content", None)
                    if isinstance(content, list):
                        for r in content:
                            u = getattr(r, "url", None)
                            if u:
                                sources.setdefault(u, getattr(r, "title", "") or "")
                elif t == "web_fetch_tool_result":
                    c = getattr(b, "content", None)
                    u = getattr(c, "url", None)
                    if u:
                        sources.setdefault(u, "")
            if resp.stop_reason == "pause_turn":
                messages = [messages[0], {"role": "assistant", "content": resp.content}]
                continue
            break
        return ResearchResult(text="\n".join(texts).strip(),
                              sources=[{"url": u, "title": t} for u, t in sources.items()])


_default: LLM | None = None


def get_llm() -> LLM:
    """Instância usada pelos agentes. Os testes trocam por um cliente falso via `set_llm`."""
    global _default
    if _default is None:
        _default = LLM()
    return _default


def set_llm(llm: LLM | None) -> None:
    global _default
    _default = llm
