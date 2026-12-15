"""LLM falso para testes: gera respostas válidas a partir dos schemas, sem chamar a API."""
from __future__ import annotations

import typing
from datetime import date, timedelta
from typing import Literal, get_args, get_origin

from pydantic import BaseModel

from app.ai import schemas as s
from app.ai.llm import LLM, ResearchResult

SOURCE = "https://exemplo.com/fonte"


def synth(tp, name=""):
    origin = get_origin(tp)
    if origin is typing.Union:
        args = [a for a in get_args(tp) if a is not type(None)]
        return synth(args[0], name)
    if origin is Literal:
        return get_args(tp)[0]
    if origin in (list, typing.List):
        return [synth(get_args(tp)[0], name) for _ in range(2)]
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        return tp(**{k: synth(f.annotation, k) for k, f in tp.model_fields.items()})
    if tp is str:
        return SOURCE if name in ("url", "fonte") else f"{name} de teste"
    if tp is int:
        return 70
    if tp is float:
        return 1.0
    if tp is bool:
        return True
    raise TypeError(tp)


class FakeLLM(LLM):
    def __init__(self):
        super().__init__(client=object())
        self.calls: list[str] = []
        self.validation_calls = 0

    def research(self, system, prompt, **kw):
        self.calls.append("research")
        return ResearchResult(text="Resultado de pesquisa de teste", sources=[{"url": SOURCE, "title": "Fonte"}])

    def structured(self, system, content, schema, **kw):
        self.calls.append(schema.__name__)
        self.last_content = content
        if schema is s.PlanOut:
            text = content if isinstance(content, str) else ""
            import re
            start = date.fromisoformat(re.search(r"de (\d{4}-\d{2}-\d{2}) a", text).group(1))
            items = [s.PlanItemOut(data=(start + timedelta(days=i * 3)).isoformat(), horario="18:00",
                                   formato=["reels", "carrossel", "card", "stories"][i % 4], tema=f"Tema {i}",
                                   pilar=["Autoridade", "Educação", "Conversão", "Tendências"][i % 4], objetivo="obj",
                                   justificativa="just", referencia="", tendencia_relacionada=None) for i in range(8)]
            items.append(s.PlanItemOut(data="2099-01-01", horario="10:00", formato="reels", tema="fora do período",
                                       pilar="Autoridade", objetivo="", justificativa="", referencia="", tendencia_relacionada=None))
            return s.PlanOut(objetivo_do_mes="Objetivo", cadencia=synth(s.Cadence), logica_de_distribuicao="lógica", itens=items)
        if schema is s.StrategyValidation:
            import re
            kind = re.search(r'tipo="(\w+)"', content).group(1)
            self.seen = getattr(self, "seen", set())
            first = kind not in self.seen
            self.seen.add(kind)
            return s.StrategyValidation(aprovado=not first, observacoes="ok",
                                        problemas=[s.ValidationIssue(referencia="x", problema="p", correcao="c")] if first else [])
        if schema is s.CreativeConcepts:
            return s.CreativeConcepts(conceitos=[s.Concept(indice=i, estilo_de_abordagem="POV", conceito="c",
                                                           referencias_visuais="r", direcao_de_tom="t") for i in range(20)])
        if schema is s.TrendReport:
            r = synth(s.TrendReport)
            r.tendencias[0].certeza = "confirmada"
            r.tendencias[1].certeza = "confirmada"
            r.tendencias[1].fontes = ["https://nao-pesquisada.com"]
            r.tendencias[0].data_do_evento = date.today().isoformat()
            return r
        return synth(schema)
