"""Monta o contexto de UM cliente para os agentes.

Só lê dados com `client_id` do cliente em questão — é aqui que a separação
entre clientes é garantida do lado da IA (nenhum prompt recebe dados de outro).
"""
from __future__ import annotations

import json
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..services import metrics as mt

FIELD_LABELS = {
    "brand": "Marca/empresa", "segment": "Segmento", "business_description": "Descrição do negócio",
    "marketing_goals": "Objetivos de marketing", "target_audience": "Público-alvo",
    "tone_of_voice": "Linguagem desejada", "positioning": "Posicionamento", "products": "Produtos/serviços",
    "differentials": "Diferenciais", "strategic_notes": "Observações estratégicas",
    "production_capacity": "Capacidade de produção",
}


def client_profile(c: m.Client) -> dict:
    out = {"nome_cliente": c.name, "instagram": f"@{c.instagram_handle}" if c.instagram_handle else "(não informado)"}
    for f, label in FIELD_LABELS.items():
        v = getattr(c, f, "") or ""
        if v.strip():
            out[label] = {"valor": v, "origem": "informado pelo social media (fonte de verdade)"}
        elif f in (c.ai_inferred or {}):
            inf = c.ai_inferred[f]
            out[label] = {"valor": inf.get("valor"), "origem": f"inferido pela IA ({inf.get('fonte')}), confiança {inf.get('confianca')} — NÃO confirmado"}
    return out


def latest_snapshot(db: Session, client_id: int, source: str) -> m.ProfileSnapshot | None:
    return db.scalar(select(m.ProfileSnapshot).where(m.ProfileSnapshot.client_id == client_id,
                                                     m.ProfileSnapshot.source == source)
                     .order_by(m.ProfileSnapshot.created_at.desc()).limit(1))


def followers(db: Session, client_id: int) -> float | None:
    s = latest_snapshot(db, client_id, "instagram_graph")
    if s and s.data.get("followers_count"):
        return float(s.data["followers_count"])
    s = latest_snapshot(db, client_id, "manual_account")
    if s and s.data.get("followers"):
        return float(s.data["followers"])
    return None


def own_posts(db: Session, client_id: int) -> list[m.Post]:
    return list(db.scalars(select(m.Post).where(m.Post.client_id == client_id, m.Post.competitor_id.is_(None))
                           .order_by(m.Post.published_at.desc().nullslast())))


def memory(db: Session, client_id: int) -> list[dict]:
    rows = db.scalars(select(m.StrategicMemory).where(m.StrategicMemory.client_id == client_id,
                                                      m.StrategicMemory.active.is_(True))
                      .order_by(m.StrategicMemory.created_at.desc()).limit(60))
    return [{"tipo": r.kind, "texto": r.text, "evidencia": r.evidence, "origem": r.source,
             "data": r.created_at.date().isoformat()} for r in rows]


def build(db: Session, client: m.Client, *, posts_limit: int = 40, include: tuple = ("all",)) -> str:
    cid = client.id
    ctx: dict = {"data_de_hoje": date.today().isoformat(), "cliente": client_profile(client)}
    want = lambda k: "all" in include or k in include  # noqa: E731

    g = latest_snapshot(db, cid, "instagram_graph")
    if g:
        d = {k: v for k, v in g.data.items() if k != "media"}
        ctx["perfil_publico_instagram"] = {"origem": "Instagram Graph API (Business Discovery)",
                                           "coletado_em": g.created_at.date().isoformat(), **d}
    w = latest_snapshot(db, cid, "web_research")
    if w and want("research"):
        ctx["pesquisa_publica"] = {"coletado_em": w.created_at.date().isoformat(),
                                   "resumo": w.data.get("resumo_do_perfil"), "fatos": w.data.get("fatos_publicos"),
                                   "nao_acessado": w.data.get("o_que_nao_foi_possivel_acessar")}
    acc = latest_snapshot(db, cid, "manual_account")
    if acc:
        ctx["dados_da_conta_informados"] = acc.data

    posts = own_posts(db, cid)
    if want("posts"):
        ctx["publicacoes"] = [{
            "id": p.id, "formato": p.format, "data": p.published_at.date().isoformat() if p.published_at else None,
            "legenda": (p.caption or "")[:500], "origem": p.source,
            "metricas": {k: {"valor": v["value"], "tipo": "pública" if v["origin"] == "public" else "privada"}
                         for k, v in (p.metrics or {}).items()},
            "analise": {k: p.analysis.get(k) for k in ("tema", "objetivo_aparente", "tipo_abordagem", "gancho_inicial",
                                                       "chamada_para_acao")} if p.analysis else None,
        } for p in posts[:posts_limit]]
    if want("metrics"):
        ctx["estatisticas_calculadas"] = mt.compute(posts, followers(db, cid))

    perf = latest_snapshot(db, cid, "performance_insights")
    if perf and want("performance"):
        ctx["leitura_de_desempenho"] = perf.data
    comp = latest_snapshot(db, cid, "competitive_analysis")
    if comp and want("competitive"):
        ctx["inteligencia_competitiva"] = comp.data
    if want("trends"):
        trends = db.scalars(select(m.Trend).where(m.Trend.client_id == cid, m.Trend.dismissed.is_(False))
                            .order_by(m.Trend.relevance.desc()).limit(15))
        ctx["tendencias"] = [{"nome": t.name, "tipo": t.kind, "certeza": t.certainty, "relevancia": t.relevance,
                              "ideia": t.adaptation_idea, "formato": t.recommended_format,
                              "data_evento": t.event_date.isoformat() if t.event_date else None} for t in trends]
    diag = db.scalar(select(m.Diagnosis).where(m.Diagnosis.client_id == cid).order_by(m.Diagnosis.created_at.desc()).limit(1))
    if diag and want("diagnosis"):
        ctx["diagnostico_atual"] = {"data": diag.created_at.date().isoformat(), **diag.data}
    if want("memory"):
        ctx["memoria_estrategica"] = memory(db, cid)
    return json.dumps(ctx, ensure_ascii=False, default=str, indent=1)


def data_inventory(db: Session, client: m.Client) -> dict:
    """Inventário determinístico do que foi efetivamente analisado e de onde veio."""
    cid = client.id
    posts = own_posts(db, cid)
    assets = list(db.scalars(select(m.Asset).where(m.Asset.client_id == cid)))
    analyzed = [p for p in posts if p.analysis]
    video_analyzed = [p for p in analyzed if any("frames" in i or "vídeo" in i for i in (p.analysis_inputs or []))]
    with_private = [p for p in posts if any(v.get("origin") == "private" for v in (p.metrics or {}).values())]
    sources = []
    if latest_snapshot(db, cid, "instagram_graph"):
        sources.append({"fonte": "Instagram Graph API (Business Discovery)", "tipo": "dados públicos oficiais"})
    w = latest_snapshot(db, cid, "web_research")
    if w:
        sources.append({"fonte": "Pesquisa em fontes públicas indexadas", "tipo": "web",
                        "urls": [s.get("url") for s in w.data.get("_sources", [])][:20]})
    kinds: dict = {}
    for a in assets:
        kinds[a.kind] = kinds.get(a.kind, 0) + 1
    if kinds:
        sources.append({"fonte": "Materiais enviados", "tipo": "upload", "quantidade": kinds})
    if with_private:
        sources.append({"fonte": "Métricas privadas (relatórios/inserção manual)", "tipo": "privado",
                        "publicacoes": len(with_private)})
    score = 0
    score += 2 if latest_snapshot(db, cid, "instagram_graph") else 0
    score += 1 if w else 0
    score += 2 if len(analyzed) >= 9 else (1 if analyzed else 0)
    score += 2 if len(with_private) >= 5 else (1 if with_private else 0)
    score += 1 if video_analyzed else 0
    level = "alta" if score >= 6 else "media" if score >= 3 else "baixa"
    return {
        "publicacoes_cadastradas": len(posts), "publicacoes_analisadas": len(analyzed),
        "videos_analisados_com_frames": len(video_analyzed),
        "publicacoes_com_metricas_privadas": len(with_private), "fontes": sources,
        "confianca": level,
        "faltando": [x for x in [
            None if posts else "Publicações do perfil (links, prints ou integração Instagram)",
            None if with_private else "Métricas privadas (prints/relatórios dos Insights) para análise completa",
            None if video_analyzed else "Vídeos/Reels em arquivo para análise de gancho, ritmo e retenção",
        ] if x],
    }
