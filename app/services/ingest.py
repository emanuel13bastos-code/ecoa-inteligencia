"""Alimentação alternativa: uploads de vídeo, prints, relatórios e métricas manuais."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m
from ..collectors import media as media_proc
from ..collectors.report_import import parse_tabular
from . import metrics as mt
from .activity import log


def find_post(db: Session, client_id: int, ident: str = "", when: datetime | None = None, fmt: str | None = None) -> m.Post | None:
    ident = (ident or "").strip()
    if ident:
        key = ident.rstrip("/").split("/")[-1] if "instagram.com" in ident else ident
        for p in db.scalars(select(m.Post).where(m.Post.client_id == client_id, m.Post.competitor_id.is_(None))):
            if p.external_id == ident or (key and key in (p.permalink or "")):
                return p
    if when:
        cands = [p for p in db.scalars(select(m.Post).where(m.Post.client_id == client_id, m.Post.competitor_id.is_(None)))
                 if p.published_at and p.published_at.date() == when.date() and (not fmt or fmt in p.format)]
        if len(cands) == 1:
            return cands[0]
    return None


def _fmt(v: str | None) -> str:
    v = (v or "").lower()
    if "reel" in v or "vídeo" in v or "video" in v:
        return "reels"
    if "carros" in v or "carousel" in v or "álbum" in v or "album" in v:
        return "carrossel"
    if "stor" in v:
        return "story"
    if "imag" in v or "foto" in v or "image" in v or "card" in v:
        return "imagem"
    return "desconhecido"


def apply_metrics(db: Session, client_id: int, rows: list[dict], source: str) -> dict:
    updated = created = 0
    for r in rows:
        p = find_post(db, client_id, r.get("id", ""), r.get("date"), _fmt(r.get("format")) if r.get("format") else None)
        if p is None:
            p = m.Post(client_id=client_id, source="report", permalink=r.get("id", "") if "http" in str(r.get("id")) else "",
                       external_id="" if "http" in str(r.get("id")) else str(r.get("id", "")),
                       published_at=r.get("date"), format=_fmt(r.get("format")), caption=r.get("caption", ""))
            db.add(p)
            created += 1
        else:
            updated += 1
        mets = p.metrics or {}
        for k, v in r.get("metrics", {}).items():
            mets = mt.set_metric(mets, k, v, source)
        p.metrics = mets
    db.flush()
    return {"atualizadas": updated, "criadas": created}


def process_asset(db: Session, a: m.Asset) -> dict:
    path = Path(a.path)
    out: dict = {}
    if a.kind == "video":
        info = media_proc.process_video(path, path.parent / f"{path.stem}_frames")
        a.extracted = {**(a.extracted or {}), **info}
        if info.get("duration_s") and a.post_id:
            p = db.get(m.Post, a.post_id)
            p.duration_s = info["duration_s"]
        out = {"frames": len(info.get("frames", [])), "transcricao": bool(info.get("transcript"))}
        if a.post_id:
            out["analyze_post_id"] = a.post_id
    elif a.kind == "report":
        suffix = path.suffix.lower()
        if suffix in (".csv", ".xlsx", ".xlsm", ".tsv", ".txt"):
            parsed = parse_tabular(path)
            res = apply_metrics(db, a.client_id, parsed["posts"], f"relatório {a.filename}")
            a.extracted = {"tipo": "tabela", **res, "colunas_ignoradas": parsed["ignored_columns"]}
            out = res
        else:
            from ..ai import agents as A
            from ..ai.llm import get_llm, image_block, pdf_block
            block = pdf_block(path) if suffix == ".pdf" else image_block(path)
            ext = A.extract_report(get_llm(), [block])
            rows = [{"id": p.link_ou_identificador, "date": _date(p.data), "format": p.formato,
                     "caption": p.trecho_da_legenda, "metrics": {x.nome: x.valor for x in p.metricas}}
                    for p in ext.publicacoes]
            res = apply_metrics(db, a.client_id, rows, f"relatório {a.filename} (extraído por IA)")
            if ext.metricas_da_conta:
                db.add(m.ProfileSnapshot(client_id=a.client_id, source="report_account",
                                         data={"periodo": ext.periodo, "arquivo": a.filename,
                                               "metricas": {x.nome: x.valor for x in ext.metricas_da_conta}}))
            a.extracted = {"tipo": "extração IA", **res, "periodo": ext.periodo, "observacoes": ext.observacoes,
                           "metricas_conta": [x.model_dump() for x in ext.metricas_da_conta]}
            out = res
    elif a.kind == "screenshot" and a.post_id:
        out = {"analyze_post_id": a.post_id}
    a.processed = True
    log(db, f"Material processado: {a.filename}", a.client_id, "ia", **{k: v for k, v in out.items() if k != "analyze_post_id"})
    return out


def _date(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None
