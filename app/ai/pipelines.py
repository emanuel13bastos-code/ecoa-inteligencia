"""Orquestração dos agentes (o "time" trabalhando junto dentro do ambiente de cada cliente).

Cada pipeline roda em segundo plano, registra um AgentRun (status/etapa/erros/tokens)
e grava resultados somente no cliente indicado.
"""
from __future__ import annotations

import json
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..collectors import instagram_graph as ig
from ..collectors import media as media_proc
from ..db import SessionLocal
from ..services import metrics as mt
from ..services.activity import log
from ..services.storage import client_dir
from . import agents as A
from . import context as C
from .llm import AINotConfigured, get_llm, image_block

# --------------------------------------------------------------------------- runner

PIPELINES = {
    "onboarding": "Investigação completa + diagnóstico",
    "collect": "Coleta de dados públicos",
    "analyze_posts": "Análise de conteúdo das publicações",
    "performance": "Leitura de desempenho",
    "trends": "Radar de tendências",
    "competitive": "Inteligência competitiva",
    "diagnosis": "Diagnóstico estratégico",
    "plan": "Planejamento de 30 dias + conteúdos",
    "write_contents": "Roteiros e textos",
    "regenerate_item": "Nova versão de conteúdo",
    "replace_item": "Substituição de publicação",
    "learn": "Aprendizado com resultados",
    "report": "Relatório mensal",
    "process_asset": "Processamento de material",
}

SYNC_MODE = False  # testes executam pipelines de forma síncrona


class Run:
    def __init__(self, run_id: int):
        self.id = run_id

    def step(self, text: str, agent: str = "") -> None:
        with SessionLocal() as db:
            r = db.get(m.AgentRun, self.id)
            r.step = text
            if agent:
                r.agent = A.AGENT_NAMES.get(agent, agent)
            db.commit()


def start(pipeline: str, client_id: int | None, fn, *args, **kwargs) -> int:
    with SessionLocal() as db:
        run = m.AgentRun(client_id=client_id, pipeline=pipeline, status="na_fila", step="Na fila")
        db.add(run)
        db.commit()
        run_id = run.id

    def _work():
        llm = get_llm()
        before = (llm.usage.input_tokens, llm.usage.output_tokens)
        with SessionLocal() as db:
            r = db.get(m.AgentRun, run_id)
            r.status, r.step = "executando", "Iniciando"
            db.commit()
        status, err, output = "concluido", "", {}
        try:
            output = fn(Run(run_id), client_id, *args, **kwargs) or {}
        except AINotConfigured as e:
            status, err = "erro", str(e)
        except Exception as e:  # noqa: BLE001
            status, err = "erro", f"{e}\n\n{traceback.format_exc()[-1500:]}"
        with SessionLocal() as db:
            r = db.get(m.AgentRun, run_id)
            r.status, r.error, r.output = status, err, output if isinstance(output, dict) else {}
            r.step = "Concluído" if status == "concluido" else "Falhou"
            r.finished_at = datetime.utcnow()
            r.tokens_in = llm.usage.input_tokens - before[0]
            r.tokens_out = llm.usage.output_tokens - before[1]
            if client_id:
                c = db.get(m.Client, client_id)
                if c and c.status == "em_analise" and pipeline in ("onboarding", "diagnosis"):
                    c.status = "ativo"
            db.commit()

    if SYNC_MODE:
        _work()
    else:
        threading.Thread(target=_work, daemon=True, name=f"run-{run_id}").start()
    return run_id


# --------------------------------------------------------------------------- coleta

def _upsert_graph_posts(db: Session, client_id: int, media: list[dict], competitor_id: int | None = None) -> int:
    n = 0
    for it in media:
        p = db.scalar(select(m.Post).where(m.Post.client_id == client_id, m.Post.external_id == it["id"]))
        if p is None:
            p = m.Post(client_id=client_id, external_id=it["id"], competitor_id=competitor_id, source="instagram_graph")
            db.add(p)
            n += 1
        p.permalink = it.get("permalink", "")
        p.media_url = it.get("media_url") or it.get("thumbnail_url") or ""
        p.format = it.get("format", p.format)
        p.caption = it.get("caption", "") or ""
        if it.get("published_at"):
            p.published_at = datetime.fromisoformat(it["published_at"])
        mets = p.metrics or {}
        if it.get("like_count") is not None:
            mets = mt.set_metric(mets, "likes", it["like_count"], "Instagram Graph API", "public")
        if it.get("comments_count") is not None:
            mets = mt.set_metric(mets, "comments", it["comments_count"], "Instagram Graph API", "public")
        p.metrics = mets
    return n


def collect(run: Run, client_id: int) -> dict:
    """Coleta dados públicos via integrações autorizadas + pesquisa pública."""
    out: dict = {}
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        if c.instagram_handle:
            run.step("Consultando Instagram Graph API (Business Discovery)", "analista_perfil")
            try:
                data = ig.business_discovery(c.instagram_handle)
                db.add(m.ProfileSnapshot(client_id=client_id, source="instagram_graph", data=data))
                out["novas_publicacoes"] = _upsert_graph_posts(db, client_id, data.get("media", []))
                out["instagram"] = "ok"
                log(db, "Dados públicos coletados via Instagram Graph API", client_id, "ia",
                    publicacoes=len(data.get("media", [])))
            except ig.InstagramUnavailable as e:
                out["instagram"] = str(e)
                log(db, "Instagram Graph API indisponível para este perfil", client_id, "ia", motivo=str(e))
            db.commit()
        run.step("Pesquisando informações públicas do perfil e da marca", "analista_perfil")
        ctx = C.build(db, c, include=("posts", "memory"))
        inv, sources, raw = A.investigate_profile(get_llm(), ctx, c.instagram_handle or "(sem @)", c.brand or c.name)
        data = inv.model_dump()
        data["_sources"] = sources
        data["_raw"] = raw[:20000]
        db.add(m.ProfileSnapshot(client_id=client_id, source="web_research", data=data))
        inferred = dict(c.ai_inferred or {})
        for f in inv.campos_inferidos:
            inferred[f.campo] = {"valor": f.valor, "fonte": f.fonte, "confianca": f.confianca,
                                 "em": date.today().isoformat()}
        c.ai_inferred = inferred
        existing = {x.handle.lower() for x in db.scalars(select(m.Competitor).where(m.Competitor.client_id == client_id))}
        for sp in inv.concorrentes_sugeridos[:8]:
            h = ig.normalize_handle(sp.nome_ou_handle) if "instagram" in sp.url or sp.nome_ou_handle.startswith("@") else sp.nome_ou_handle
            if h.lower() not in existing:
                db.add(m.Competitor(client_id=client_id, handle=h, url=sp.url, notes=sp.motivo,
                                    suggested_by_ai=True, kind="referência"))
        log(db, "Investigação pública do perfil concluída", client_id, "ia", fontes=len(sources))
        db.commit()
        out["fontes_pesquisadas"] = len(sources)
    return out


# --------------------------------------------------------------------------- análise de conteúdo

def _download(url: str, dest: Path, max_mb: int = 120) -> Path | None:
    try:
        with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
            if r.status_code != 200:
                return None
            size = 0
            with dest.open("wb") as f:
                for chunk in r.iter_bytes():
                    size += len(chunk)
                    if size > max_mb * 1024 * 1024:
                        return None
                    f.write(chunk)
        return dest
    except Exception:
        return None


def _post_media(db: Session, post: m.Post) -> tuple[list[dict], list[str], dict]:
    """Reúne materiais REALMENTE disponíveis do post e descreve-os com honestidade."""
    blocks, inputs, extra = [], [], {}
    if post.caption:
        inputs.append("legenda")
    if post.metrics:
        inputs.append("métricas: " + ", ".join(sorted(post.metrics)))
    assets = list(db.scalars(select(m.Asset).where(m.Asset.client_id == post.client_id, m.Asset.post_id == post.id)))
    for a in assets:
        ex = a.extracted or {}
        if a.kind == "video" and ex.get("frames"):
            for fr in ex["frames"][:10]:
                blocks.append({"type": "text", "text": f"Frame do vídeo em {fr['t']}s:"})
                blocks.append(image_block(fr["path"]))
            inputs.append(f"vídeo enviado: {len(ex['frames'])} frames (incl. 3 primeiros segundos)")
            if ex.get("duration_s"):
                extra["duracao_s"] = round(ex["duration_s"], 1)
            if ex.get("transcript"):
                extra["transcricao_audio"] = ex["transcript"][:6000]
                inputs.append("transcrição do áudio")
            else:
                extra["observacao_audio"] = ex.get("transcript_note", "áudio não analisado")
        elif a.kind in ("screenshot", "image"):
            blocks.append(image_block(a.path))
            inputs.append(f"imagem enviada ({a.filename})")
        if a.extracted.get("manual_transcript"):
            extra["transcricao_audio"] = a.extracted["manual_transcript"][:6000]
            inputs.append("transcrição informada manualmente")
    if not assets and post.media_url and post.source == "instagram_graph":
        d = client_dir(post.client_id, "graph_media")
        if post.format in ("reels", "video"):
            vid = _download(post.media_url, d / f"post_{post.id}.mp4")
            if vid:
                info = media_proc.process_video(vid, d / f"post_{post.id}_frames")
                for fr in info.get("frames", [])[:10]:
                    blocks.append({"type": "text", "text": f"Frame do vídeo em {fr['t']}s:"})
                    blocks.append(image_block(fr["path"]))
                if info.get("frames"):
                    inputs.append(f"vídeo público (via API oficial): {len(info['frames'])} frames")
                    extra["duracao_s"] = info.get("duration_s")
                if info.get("transcript"):
                    extra["transcricao_audio"] = info["transcript"][:6000]
                    inputs.append("transcrição do áudio")
                else:
                    extra["observacao_audio"] = info.get("transcript_note")
                if info.get("duration_s"):
                    post.duration_s = info["duration_s"]
        else:
            img = _download(post.media_url, d / f"post_{post.id}.jpg", 20)
            if img:
                blocks.append(image_block(img))
                inputs.append("imagem pública da publicação (via API oficial)")
    return blocks, inputs, extra


def analyze_posts(run: Run, client_id: int, post_ids: list[int] | None = None, only_new: bool = True) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        q = select(m.Post).where(m.Post.client_id == client_id, m.Post.competitor_id.is_(None))
        if post_ids:
            q = q.where(m.Post.id.in_(post_ids))
        posts = [p for p in db.scalars(q.order_by(m.Post.published_at.desc().nullslast()).limit(40))
                 if not (only_new and p.analysis and not post_ids)]
        ctx = C.build(db, c, include=("memory",))
        done = 0
        for i, p in enumerate(posts, 1):
            run.step(f"Analisando publicação {i}/{len(posts)}", "analista_perfil")
            blocks, inputs, extra = _post_media(db, p)
            if not inputs:
                p.analysis = {"sem_material": True}
                p.analysis_inputs = []
                continue
            payload = {"formato": p.format, "data": p.published_at, "link": p.permalink, "legenda": p.caption,
                       "metricas": {k: v["value"] for k, v in (p.metrics or {}).items()}, **extra}
            res = A.analyze_post(get_llm(), ctx, payload, blocks, inputs)
            p.analysis = res.model_dump()
            p.analysis_inputs = inputs
            done += 1
            db.commit()
        log(db, f"Análise de conteúdo: {done} publicações", client_id, "ia")
        db.commit()
    return {"analisadas": done}


def performance(run: Run, client_id: int) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        stats = mt.compute(C.own_posts(db, client_id), C.followers(db, client_id))
        if not stats.get("scored_posts"):
            db.add(m.ProfileSnapshot(client_id=client_id, source="performance_insights",
                                     data={"resumo": "Sem métricas suficientes para leitura de desempenho.",
                                           "limitacoes": stats.get("note", ""), "stats": stats}))
            db.commit()
            return {"aviso": "sem métricas"}
        run.step("Interpretando métricas e padrões", "analista_desempenho")
        res = A.performance(get_llm(), C.build(db, c, include=("posts", "metrics", "memory")))
        data = res.model_dump()
        data["stats"] = stats
        db.add(m.ProfileSnapshot(client_id=client_id, source="performance_insights", data=data))
        log(db, "Leitura de desempenho atualizada", client_id, "ia")
        db.commit()
    return {"ok": True}


def trends(run: Run, client_id: int) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        seg = c.segment or (c.ai_inferred or {}).get("segment", {}).get("valor") or c.business_description[:120]
        run.step("Pesquisando tendências atuais", "pesquisador_tendencias")
        rep, urls = A.trends(get_llm(), C.build(db, c, include=("diagnosis", "memory", "performance")), seg)
        for t in rep.tendencias:
            ev = None
            if t.data_do_evento:
                try:
                    ev = date.fromisoformat(t.data_do_evento[:10])
                except ValueError:
                    ev = None
            srcs = [{"url": u, "verified": u in urls} for u in t.fontes]
            certainty = t.certeza
            if certainty == "confirmada" and not any(x["verified"] for x in srcs):
                certainty = "emergente"  # sem fonte verificada não pode ser "confirmada"
            db.add(m.Trend(client_id=client_id, name=t.nome, kind=t.tipo, segment=t.segmento, why_now=t.por_que_em_evidencia,
                           sources=srcs, certainty=certainty, relevance=max(0, min(100, t.relevancia)),
                           potential=f"{t.potencial_para_cliente}\n\nPor que é relevante: {t.motivo_relevancia}",
                           adaptation_idea=t.ideia_de_adaptacao, recommended_format=t.formato_recomendado,
                           script_suggestion=t.sugestao_de_roteiro, event_date=ev))
        log(db, f"Radar de tendências: {len(rep.tendencias)} tendências", client_id, "ia", descartadas=rep.descartadas)
        db.commit()
    return {"tendencias": len(rep.tendencias), "descartadas": rep.descartadas}


def competitive(run: Run, client_id: int) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        comps = list(db.scalars(select(m.Competitor).where(m.Competitor.client_id == client_id)))
        if not comps:
            return {"aviso": "Nenhum concorrente/referência cadastrado."}
        payload = []
        for comp in comps[:8]:
            entry = {"perfil": comp.handle, "url": comp.url, "tipo": comp.kind, "notas": comp.notes}
            if settings_instagram() and comp.handle:
                run.step(f"Lendo dados públicos de @{comp.handle}", "analista_perfil")
                try:
                    data = ig.business_discovery(comp.handle, limit=25)
                    entry["dados_publicos"] = {k: data.get(k) for k in ("name", "biography", "followers_count", "media_count")}
                    entry["publicacoes"] = [{"formato": x.get("format"), "legenda": (x.get("caption") or "")[:300],
                                             "curtidas": x.get("like_count"), "comentarios": x.get("comments_count"),
                                             "data": x.get("published_at")} for x in data.get("media", [])]
                    _upsert_graph_posts(db, client_id, data.get("media", []), competitor_id=comp.id)
                except ig.InstagramUnavailable as e:
                    entry["limitacao"] = str(e)
            payload.append(entry)
        run.step("Mapeando mercado e oportunidades de diferenciação", "estrategista")
        res, sources = A.competitive(get_llm(), C.build(db, c, include=("diagnosis", "memory")), payload)
        data = res.model_dump()
        data["_sources"] = sources
        db.add(m.ProfileSnapshot(client_id=client_id, source="competitive_analysis", data=data))
        by = {p.perfil.lstrip("@").lower(): p for p in res.perfis}
        for comp in comps:
            if comp.handle.lower() in by:
                comp.analysis = by[comp.handle.lower()].model_dump()
        log(db, "Inteligência competitiva atualizada", client_id, "ia")
        db.commit()
    return {"perfis": len(res.perfis)}


def settings_instagram() -> bool:
    from ..config import settings
    return settings.instagram_enabled


def diagnosis(run: Run, client_id: int) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        inv = C.data_inventory(db, c)
        ctx = C.build(db, c)
        run.step("Elaborando diagnóstico estratégico", "estrategista")
        llm = get_llm()
        d = A.diagnosis(llm, ctx, inv)
        run.step("Validando recomendações", "estrategista")
        v = A.validate(llm, ctx, "diagnostico", d.model_dump_json())
        if not v.aprovado and v.problemas:
            notes = "\n".join(f"- {p.referencia}: {p.problema} → {p.correcao}" for p in v.problemas)
            run.step("Revisando diagnóstico com as correções do estrategista", "estrategista")
            d = A.diagnosis(llm, ctx + f"\n\nCORREÇÕES OBRIGATÓRIAS DA VALIDAÇÃO:\n{notes}", inv)
        order = {"baixa": 0, "media": 1, "alta": 2}
        conf = d.confianca_geral if order[d.confianca_geral] <= order[inv["confianca"]] else inv["confianca"]
        db.add(m.Diagnosis(client_id=client_id, data=d.model_dump(), data_inventory=inv, confidence=conf,
                           validated_by_strategist=True,
                           validation_notes=v.observacoes + ("" if v.aprovado else " (revisado após validação)")))
        log(db, "Diagnóstico estratégico gerado", client_id, "ia", confianca=conf)
        db.commit()
    return {"confianca": conf}


def onboarding(run: Run, client_id: int) -> dict:
    """Fluxo completo do Módulo 18, passos 5 a 7."""
    out = {"coleta": collect(run, client_id)}
    out["analise"] = analyze_posts(run, client_id)
    out["desempenho"] = performance(run, client_id)
    with SessionLocal() as db:
        has_comp = db.scalar(select(m.Competitor.id).where(m.Competitor.client_id == client_id).limit(1))
    if has_comp:
        out["competitivo"] = competitive(run, client_id)
    out["tendencias"] = trends(run, client_id)
    out["diagnostico"] = diagnosis(run, client_id)
    return out


# --------------------------------------------------------------------------- planejamento

def _item_dict(it: m.ContentItem, idx: int | None = None) -> dict:
    d = {"data": it.scheduled_date.isoformat(), "horario": it.scheduled_time, "formato": it.format, "tema": it.theme,
         "pilar": it.pillar, "objetivo": it.objective, "justificativa": it.justification, "referencia": it.reference}
    if idx is not None:
        d["indice"] = idx
    return d


def plan(run: Run, client_id: int, start_date: str | None = None, plan_id: int | None = None) -> dict:
    llm = get_llm()
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        start = date.fromisoformat(start_date) if start_date else date.today() + timedelta(days=1)
        end = start + timedelta(days=29)
        ctx = C.build(db, c)
        run.step("Definindo cadência e calendário de 30 dias", "planejador")
        p = A.plan(llm, ctx, start, [])
        run.step("Estrategista validando o planejamento", "estrategista")
        v = A.validate(llm, ctx, "planejamento_30_dias", p.model_dump_json())
        validation = {"aprovado_na_primeira": v.aprovado, "problemas": [x.model_dump() for x in v.problemas],
                      "observacoes": v.observacoes}
        if not v.aprovado and v.problemas:
            notes = "\n".join(f"- {x.referencia}: {x.problema} → {x.correcao}" for x in v.problemas)
            run.step("Planejador aplicando correções do estrategista", "planejador")
            p = A.plan(llm, ctx, start, [], fix_notes=notes)
            validation["revisado"] = True

        plan_row = db.get(m.Plan, plan_id) if plan_id else None
        if plan_row is None or plan_row.client_id != client_id:
            plan_row = m.Plan(client_id=client_id, start_date=start, end_date=end)
            db.add(plan_row)
        plan_row.title = f"Planejamento {start.strftime('%d/%m')} – {end.strftime('%d/%m/%Y')}"
        plan_row.strategy = {"objetivo_do_mes": p.objetivo_do_mes, "cadencia": p.cadencia.model_dump(),
                             "logica_de_distribuicao": p.logica_de_distribuicao}
        plan_row.validation = validation
        plan_row.status = "gerando"
        db.flush()
        trends_by_name = {t.name.lower(): t.id for t in db.scalars(select(m.Trend).where(m.Trend.client_id == client_id))}
        created = []
        for it in p.itens:
            try:
                d = date.fromisoformat(it.data[:10])
            except ValueError:
                continue
            if not (start <= d <= end):
                continue
            row = m.ContentItem(client_id=client_id, plan_id=plan_row.id, scheduled_date=d, scheduled_time=it.horario[:5],
                                format=it.formato, theme=it.tema, pillar=it.pilar, objective=it.objetivo,
                                justification=it.justificativa, reference=it.referencia,
                                trend_id=trends_by_name.get((it.tendencia_relacionada or "").lower()))
            db.add(row)
            created.append(row)
        log(db, f"Planejamento criado com {len(created)} publicações", client_id, "ia",
            cadencia=p.cadencia.model_dump())
        db.commit()
        plan_id = plan_row.id
    write_contents(run, client_id, plan_id)
    with SessionLocal() as db:
        pr = db.get(m.Plan, plan_id)
        pr.status = "rascunho"
        db.commit()
    return {"plan_id": plan_id, "itens": len(created)}


def write_contents(run: Run, client_id: int, plan_id: int, item_ids: list[int] | None = None) -> dict:
    llm = get_llm()
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        items = [it for it in db.scalars(select(m.ContentItem).where(m.ContentItem.client_id == client_id,
                                                                     m.ContentItem.plan_id == plan_id)
                                         .order_by(m.ContentItem.scheduled_date))
                 if (item_ids is None and not it.content and not it.locked) or (item_ids and it.id in item_ids)]
        if not items:
            return {"escritos": 0}
        ctx = C.build(db, c, include=("diagnosis", "memory", "trends", "performance"))
        run.step(f"Diretor criativo definindo conceitos para {len(items)} peças", "diretor_criativo")
        cc = A.concepts(llm, ctx, [_item_dict(it, i) for i, it in enumerate(items)])
        by_idx = {x.indice: x.model_dump() for x in cc.conceitos}
        payloads = [(it.id, _item_dict(it), by_idx.get(i)) for i, it in enumerate(items)]

    total, done = len(payloads), 0
    lock = threading.Lock()

    def _one(args):
        nonlocal done
        item_id, item, concept = args
        res = A.write_content(llm, ctx, item, concept)
        with lock:
            done += 1
            run.step(f"Roteirista escrevendo conteúdos ({done}/{total})", "roteirista")
        return item_id, concept, res.model_dump()

    results, errors = [], []
    with ThreadPoolExecutor(max_workers=1 if SYNC_MODE else 4) as ex:
        for fut in [ex.submit(_one, a) for a in payloads]:
            try:
                results.append(fut.result())
            except Exception as e:  # noqa: BLE001 — uma peça com erro não derruba o plano inteiro
                errors.append(str(e))
    with SessionLocal() as db:
        for item_id, concept, content in results:
            it = db.get(m.ContentItem, item_id)
            if it.content:
                db.add(m.ContentVersion(client_id=client_id, item_id=it.id, version=it.version,
                                        snapshot=_snapshot(it), reason="substituído por nova geração", author="ia"))
                it.version += 1
            it.creative_concept = concept or {}
            it.content = content
            if it.status == "planejado":
                it.status = "roteirizado"
        db.commit()
    return {"escritos": len(results), "erros": errors[:5]}


def _snapshot(it: m.ContentItem) -> dict:
    return {**_item_dict(it), "conceito": it.creative_concept, "conteudo": it.content, "status": it.status}


def regenerate_item(run: Run, client_id: int, item_id: int, instruction: str) -> dict:
    """Nova versão de UMA peça. O restante do plano não é tocado."""
    llm = get_llm()
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        it = db.scalar(select(m.ContentItem).where(m.ContentItem.id == item_id, m.ContentItem.client_id == client_id))
        ctx = C.build(db, c, include=("diagnosis", "memory", "trends"))
        run.step("Roteirista criando nova versão", "roteirista")
        res = A.write_content(llm, ctx, _item_dict(it), it.creative_concept, instruction=instruction, previous=it.content)
        db.add(m.ContentVersion(client_id=client_id, item_id=it.id, version=it.version, snapshot=_snapshot(it),
                                reason=f"Nova versão solicitada: {instruction}"[:500], author="ia"))
        it.version += 1
        it.content = res.model_dump()
        if instruction:
            db.add(m.Note(client_id=client_id, item_id=it.id, text=f"Pedido de nova versão: {instruction}"))
        log(db, f"Nova versão (v{it.version}) de '{it.theme}'", client_id, "ia")
        db.commit()
    return {"versao": it.version}


def replace_item(run: Run, client_id: int, item_id: int, instruction: str) -> dict:
    """Substitui UMA publicação por nova ideia, preservando todas as demais decisões."""
    llm = get_llm()
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        it = db.scalar(select(m.ContentItem).where(m.ContentItem.id == item_id, m.ContentItem.client_id == client_id))
        others = [_item_dict(x) for x in it.plan.items if x.id != it.id]
        ctx = C.build(db, c, include=("diagnosis", "memory", "trends"))
        run.step("Planejador propondo nova ideia", "planejador")
        new = A.replace_item(llm, ctx, others, _item_dict(it), instruction)
        db.add(m.ContentVersion(client_id=client_id, item_id=it.id, version=it.version, snapshot=_snapshot(it),
                                reason=f"Publicação substituída: {instruction}"[:500], author="ia"))
        it.version += 1
        try:
            d = date.fromisoformat(new.data[:10])
            if it.plan.start_date <= d <= it.plan.end_date:
                it.scheduled_date = d
        except ValueError:
            pass
        it.scheduled_time, it.format, it.theme, it.pillar = new.horario[:5], new.formato, new.tema, new.pilar
        it.objective, it.justification, it.reference = new.objetivo, new.justificativa, new.referencia
        it.status = "planejado"
        it.creative_concept = {}
        db.commit()
        run.step("Roteirista escrevendo a nova peça", "roteirista")
        res = A.write_content(llm, ctx, _item_dict(it), None, instruction=instruction)
        it.content = res.model_dump()
        it.status = "roteirizado"
        log(db, f"Publicação substituída por '{it.theme}'", client_id, "ia")
        db.commit()
    return {"novo_tema": new.tema}


# --------------------------------------------------------------------------- aprendizado e relatórios

def _published_payload(db: Session, client_id: int, start: date, end: date) -> tuple[list[dict], list[m.Post]]:
    posts = [p for p in C.own_posts(db, client_id)
             if p.published_at and start <= p.published_at.date() <= end]
    out = []
    for p in posts:
        item = db.get(m.ContentItem, p.content_item_id) if p.content_item_id else None
        out.append({"id": p.id, "formato": p.format, "data": p.published_at.date().isoformat(),
                    "legenda": (p.caption or "")[:200],
                    "metricas": {k: v["value"] for k, v in (p.metrics or {}).items()},
                    "planejado": _item_dict(item) if item else None,
                    "analise": {k: (p.analysis or {}).get(k) for k in ("tema", "gancho_inicial", "tipo_abordagem")}})
    return out, posts


def learn(run: Run, client_id: int, days: int = 30) -> dict:
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        end = date.today()
        start = end - timedelta(days=days)
        published, posts = _published_payload(db, client_id, start, end)
        if not published:
            return {"aviso": "Nenhuma publicação com data no período."}
        run.step("Comparando resultados com o histórico", "analista_resultados")
        stats = mt.compute(posts, C.followers(db, client_id))
        res = A.learn(get_llm(), C.build(db, c), stats, published)
        for l in res.aprendizados:
            db.add(m.StrategicMemory(client_id=client_id, kind=l.tipo, text=l.texto, evidence=l.evidencia, source="ia"))
        for adj in res.ajustes_para_proximo_planejamento:
            db.add(m.StrategicMemory(client_id=client_id, kind="decisao", text=f"Ajuste para o próximo plano: {adj}",
                                     evidence=res.comparacao_com_historico[:500], source="ia"))
        log(db, f"Aprendizado: {len(res.aprendizados)} novos registros na memória", client_id, "ia")
        db.commit()
    return {"aprendizados": len(res.aprendizados)}


def report(run: Run, client_id: int, start: str, end: str) -> dict:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    with SessionLocal() as db:
        c = db.get(m.Client, client_id)
        published, posts = _published_payload(db, client_id, s, e)
        stats = mt.compute(posts, C.followers(db, client_id))
        prev_s = s - (e - s) - timedelta(days=1)
        _, prev_posts = _published_payload(db, client_id, prev_s, s - timedelta(days=1))
        stats["periodo_anterior"] = {k: v for k, v in mt.compute(prev_posts).items()
                                     if k in ("total_posts", "average", "basis", "by_format", "posts_per_week")}
        run.step("Escrevendo relatório mensal", "analista_resultados")
        rep = A.monthly_report(get_llm(), C.build(db, c, include=("diagnosis", "memory", "performance")), (s, e), stats, published)
        r = m.Report(client_id=client_id, period_start=s, period_end=e, data=rep.model_dump(), stats=stats)
        db.add(r)
        log(db, f"Relatório {s:%d/%m}–{e:%d/%m/%Y} gerado", client_id, "ia")
        db.commit()
        return {"report_id": r.id}


def process_asset(run: Run, client_id: int, asset_id: int) -> dict:
    """Vídeos: frames + transcrição. Relatórios (PDF/imagem): extração de métricas com IA."""
    from ..services import ingest
    with SessionLocal() as db:
        a = db.scalar(select(m.Asset).where(m.Asset.id == asset_id, m.Asset.client_id == client_id))
        run.step(f"Processando {a.filename}")
        result = ingest.process_asset(db, a)
        db.commit()
    if result.get("analyze_post_id"):
        analyze_posts(run, client_id, post_ids=[result["analyze_post_id"]], only_new=False)
    return result
