"""Inteligência de métricas — cálculo determinístico (sem IA, sem estimativas).

Os agentes recebem estas estatísticas prontas; eles interpretam, mas nunca
inventam números. Toda métrica guarda origem (pública/privada) e fonte.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from statistics import mean, median
from typing import Iterable

METRICS = {
    # nome: (rótulo, origem natural)
    "views": ("Visualizações", "public"),
    "likes": ("Curtidas", "public"),
    "comments": ("Comentários", "public"),
    "reach": ("Alcance", "private"),
    "impressions": ("Impressões", "private"),
    "shares": ("Compartilhamentos", "private"),
    "saves": ("Salvamentos", "private"),
    "retention": ("Retenção (%)", "private"),
    "avg_watch_time": ("Tempo médio de visualização (s)", "private"),
    "profile_visits": ("Visitas ao perfil", "private"),
    "follows": ("Seguidores ganhos", "private"),
    "clicks": ("Cliques", "private"),
    "conversions": ("Conversões", "private"),
}

ALIASES = {
    "visualizacoes": "views", "visualizações": "views", "plays": "views", "reproducoes": "views", "reproduções": "views",
    "curtidas": "likes", "like_count": "likes", "comentarios": "comments", "comentários": "comments", "comments_count": "comments",
    "alcance": "reach", "contas alcançadas": "reach", "impressoes": "impressions", "impressões": "impressions",
    "compartilhamentos": "shares", "salvamentos": "saves", "salvos": "saves", "retencao": "retention", "retenção": "retention",
    "tempo medio": "avg_watch_time", "tempo médio": "avg_watch_time", "visitas ao perfil": "profile_visits",
    "seguidores": "follows", "novos seguidores": "follows", "cliques": "clicks", "cliques no link": "clicks",
    "conversoes": "conversions", "conversões": "conversions", "vendas": "conversions",
}


def normalize_name(name: str) -> str | None:
    k = (name or "").strip().lower()
    if k in METRICS:
        return k
    return ALIASES.get(k)


def parse_number(value) -> float:
    """Aceita 1.234 | 1.234,5 | 12,5 | 12.5 | 1,2 mil | 3k | 45%."""
    if isinstance(value, (int, float)):
        return float(value)
    t = str(value).strip().lower().replace("%", "").replace(" ", "")
    mult = 1
    for suf, mu in (("mil", 1e3), ("k", 1e3), ("mi", 1e6), ("m", 1e6)):
        if t.endswith(suf):
            t, mult = t[: -len(suf)], mu
            break
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif t.count(".") > 1 or ("." in t and len(t.split(".")[-1]) == 3 and mult == 1):
        t = t.replace(".", "")
    return float(t) * mult


def set_metric(metrics: dict, name: str, value, source: str, origin: str | None = None) -> dict:
    key = normalize_name(name)
    if key is None or value in (None, ""):
        return metrics
    try:
        v = parse_number(value)
    except ValueError:
        return metrics
    new = dict(metrics or {})
    new[key] = {"value": v, "origin": origin or METRICS[key][1], "source": source,
                "at": datetime.utcnow().isoformat(timespec="seconds")}
    return new


def val(post, name: str) -> float | None:
    d = (post.metrics or {}).get(name)
    return d.get("value") if isinstance(d, dict) else None


def interactions(post) -> float | None:
    parts = [val(post, k) for k in ("likes", "comments", "shares", "saves")]
    parts = [p for p in parts if p is not None]
    return sum(parts) if parts else None


def _weighted(post) -> float | None:
    """Índice de interação ponderado — evita concluir só por curtidas."""
    w = {"likes": 1, "comments": 3, "shares": 4, "saves": 4}
    got = [(val(post, k), wt) for k, wt in w.items()]
    got = [(v, wt) for v, wt in got if v is not None]
    return sum(v * wt for v, wt in got) if got else None


def choose_basis(posts: list) -> str:
    n = len(posts) or 1
    if sum(1 for p in posts if val(p, "views") is not None) / n >= 0.6:
        return "views"
    if sum(1 for p in posts if val(p, "reach") is not None) / n >= 0.6:
        return "reach"
    return "weighted_interactions"


BASIS_LABEL = {
    "views": "visualizações",
    "reach": "alcance",
    "weighted_interactions": "índice de interação ponderado (curtidas×1, comentários×3, compartilhamentos×4, salvamentos×4)",
}


def score(post, basis: str) -> float | None:
    if basis == "weighted_interactions":
        return _weighted(post)
    return val(post, basis)


def _post_brief(p, basis) -> dict:
    a = p.analysis or {}
    return {
        "id": p.id, "format": p.format, "permalink": p.permalink,
        "published_at": p.published_at.isoformat() if p.published_at else None,
        "caption": (p.caption or "")[:160], "score": score(p, basis),
        "theme": a.get("tema"), "hook": a.get("gancho_inicial"),
        "metrics": {k: v.get("value") for k, v in (p.metrics or {}).items()},
    }


def compute(posts: Iterable, followers: float | None = None) -> dict:
    posts = [p for p in posts if p.competitor_id is None]
    total = len(posts)
    out: dict = {"total_posts": total, "followers": followers}
    if not total:
        out.update(partial=True, coverage={}, note="Nenhuma publicação cadastrada ainda.")
        return out

    coverage = {k: sum(1 for p in posts if val(p, k) is not None) for k in METRICS}
    has_private = any(coverage[k] for k, (_, o) in METRICS.items() if o == "private")
    out["coverage"] = {k: c for k, c in coverage.items() if c}
    out["partial"] = not has_private
    out["partial_reason"] = (
        "Sem acesso a Insights (métricas privadas). Análise baseada apenas em dados públicos." if not has_private
        else ("Métricas privadas disponíveis só para parte das publicações." if any(
            coverage[k] < total for k, (_, o) in METRICS.items() if o == "private" and coverage[k]) else "")
    )

    basis = choose_basis(posts)
    out["basis"] = basis
    out["basis_label"] = BASIS_LABEL[basis]
    scored = [(p, score(p, basis)) for p in posts]
    scored = [(p, s) for p, s in scored if s is not None]
    out["scored_posts"] = len(scored)
    if not scored:
        out["note"] = "Há publicações, mas nenhuma possui métricas informadas."
        return out

    vals = [s for _, s in scored]
    avg, med = mean(vals), median(vals)
    out["average"], out["median"] = round(avg, 2), round(med, 2)
    ranked = sorted(scored, key=lambda t: t[1], reverse=True)
    out["top5"] = [_post_brief(p, basis) for p, _ in ranked[:5]]
    out["below_average"] = [_post_brief(p, basis) for p, s in ranked if s < avg * 0.8]

    # por formato (com quantidade de amostras para não tirar conclusão de 1 post)
    by_fmt: dict = defaultdict(list)
    for p, s in scored:
        by_fmt[p.format].append(s)
    out["by_format"] = {f: {"n": len(v), "avg": round(mean(v), 2),
                            "index_vs_avg": round(mean(v) / avg, 2) if avg else None}
                        for f, v in sorted(by_fmt.items(), key=lambda kv: -mean(kv[1]))}

    # por tema / gancho / objetivo (quando a análise de conteúdo já classificou)
    for key, field in (("by_theme", "tema"), ("by_objective", "objetivo_aparente"), ("by_approach", "tipo_abordagem")):
        groups: dict = defaultdict(list)
        for p, s in scored:
            t = (p.analysis or {}).get(field)
            if t:
                groups[str(t)[:80]].append(s)
        out[key] = {t: {"n": len(v), "avg": round(mean(v), 2)} for t, v in
                    sorted(groups.items(), key=lambda kv: -mean(kv[1]))[:12]}

    hooks = [(p.analysis or {}).get("gancho_inicial") for p, _ in ranked[:5]]
    out["top_hooks"] = [h for h in hooks if h]

    # relacionamento: proporção de comentários sobre interações
    rel = []
    for p in posts:
        c, i = val(p, "comments"), interactions(p)
        if c is not None and i:
            rel.append((p, c / i))
    out["relationship_posts"] = [dict(_post_brief(p, basis), comment_ratio=round(r, 3))
                                 for p, r in sorted(rel, key=lambda t: -t[1])[:5]]

    # oportunidades comerciais: somente se houver dados de clique/conversão/visitas
    com = []
    for p in posts:
        parts = [val(p, k) for k in ("conversions", "clicks", "profile_visits")]
        if any(x is not None for x in parts):
            com.append((p, (parts[0] or 0) * 10 + (parts[1] or 0) * 3 + (parts[2] or 0)))
    out["commercial_posts"] = [_post_brief(p, basis) for p, _ in sorted(com, key=lambda t: -t[1])[:5] if _ > 0]
    out["commercial_note"] = "" if com else "Sem dados de cliques, conversões ou visitas ao perfil — não é possível identificar conteúdos comerciais com evidência."

    if followers:
        ers = [i / followers for p in posts if (i := interactions(p)) is not None]
        if ers:
            out["engagement_rate_followers_avg"] = round(mean(ers) * 100, 2)
    reach_er = [i / r for p in posts if (i := interactions(p)) is not None and (r := val(p, "reach"))]
    if reach_er:
        out["engagement_rate_reach_avg"] = round(mean(reach_er) * 100, 2)

    # frequência
    dates = sorted(p.published_at for p in posts if p.published_at)
    if len(dates) >= 2:
        span = max((dates[-1] - dates[0]).days, 1)
        out["posts_per_week"] = round(len(dates) / span * 7, 2)
        out["period"] = [dates[0].date().isoformat(), dates[-1].date().isoformat()]
    fmt_count: dict = defaultdict(int)
    for p in posts:
        fmt_count[p.format] += 1
    out["format_mix"] = dict(fmt_count)
    return out
