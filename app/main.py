"""Aplicação web — Ecoa Inteligência."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import models as m
from .ai import pipelines as P
from .ai.agents import AGENT_NAMES
from .ai.context import data_inventory, followers, latest_snapshot, own_posts
from .collectors.instagram_graph import normalize_handle, profile_url
from .collectors.media import ffmpeg_available
from .config import BASE_DIR, settings
from .db import get_db, init_db
from .services import auth, metrics as mt, pdf_report
from .services.activity import log
from .services.scope import for_client, get_client, owned
from .services.storage import resolve, save_upload

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    init_db()
    yield


app = FastAPI(title="Ecoa Inteligência", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")
T = Jinja2Templates(directory=BASE_DIR / "app" / "templates")

MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _br(d, fmt="short"):
    if not d:
        return "—"
    if isinstance(d, str):
        try:
            d = datetime.fromisoformat(d)
        except ValueError:
            return d
    if fmt == "long":
        return f"{DIAS[d.weekday()]}, {d.day:02d} {MESES[d.month - 1]}"
    if fmt == "full":
        return d.strftime("%d/%m/%Y %H:%M") if isinstance(d, datetime) else d.strftime("%d/%m/%Y")
    return d.strftime("%d/%m/%Y")


def _num(v):
    if v is None:
        return "—"
    return f"{v:,.0f}".replace(",", ".") if abs(v) >= 100 or float(v).is_integer() else f"{v:.2f}".replace(".", ",")


T.env.filters["br"] = _br
T.env.filters["num"] = _num
T.env.filters["acc"] = lambda v: {"media": "média", "medio": "médio", "hipotese": "hipótese", "decisao": "decisão", "preferencia": "preferência", "referencia": "referência"}.get(v, v)
def _mval(post, k):
    if not post or k not in (post.metrics or {}):
        return ""
    v = post.metrics[k]["value"]
    return int(v) if float(v).is_integer() else v


T.env.globals["mval"] = _mval
T.env.filters["pretty"] = lambda v: json.dumps(v, ensure_ascii=False, indent=2, default=str)
T.env.globals.update(STATUSES=m.PRODUCTION_STATUSES, STATUS_LABEL=dict(m.PRODUCTION_STATUSES), PILLARS=m.PILLARS,
                     FORMATS=m.FORMATS, METRICS=mt.METRICS, settings=settings, AGENT_NAMES=AGENT_NAMES,
                     PIPELINES=P.PIPELINES, today=date.today)

PUBLIC = ("/login", "/setup", "/static", "/healthz")


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if not path.startswith(PUBLIC) and not request.session.get("uid"):
        return RedirectResponse("/login", 303)
    return await call_next(request)


# adicionado depois para envolver o middleware de login (o último adicionado executa primeiro)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, max_age=60 * 60 * 24 * 14, same_site="lax",
                   https_only=False)


def render(request: Request, name: str, **ctx):
    return T.TemplateResponse(request, name, ctx)


def back(url: str):
    return RedirectResponse(url, status_code=303)


@app.get("/healthz")
def healthz():
    return {"ok": True}


# ------------------------------------------------------------------ autenticação

@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, db: Session = Depends(get_db)):
    if auth.has_users(db):
        return back("/login")
    return render(request, "auth.html", mode="setup")


@app.post("/setup")
def setup(request: Request, name: str = Form(...), email: str = Form(...), password: str = Form(...),
          db: Session = Depends(get_db)):
    if auth.has_users(db):
        raise HTTPException(403)
    if len(password) < 8:
        return render(request, "auth.html", mode="setup", error="A senha precisa ter pelo menos 8 caracteres.")
    u = m.User(name=name.strip(), email=email.strip().lower(), password_hash=auth.hash_password(password))
    db.add(u)
    db.commit()
    request.session["uid"] = u.id
    return back("/")


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    if not auth.has_users(db):
        return back("/setup")
    return render(request, "auth.html", mode="login")


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    u = db.scalar(select(m.User).where(m.User.email == email.strip().lower()))
    if not u or not auth.verify_password(password, u.password_hash):
        return render(request, "auth.html", mode="login", error="E-mail ou senha incorretos.")
    request.session["uid"] = u.id
    return back("/")


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return back("/login")


# ------------------------------------------------------------------ dashboard

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    today = date.today()
    clients = list(db.scalars(select(m.Client).order_by(m.Client.updated_at.desc())))
    running = list(db.scalars(select(m.AgentRun).where(m.AgentRun.status.in_(["na_fila", "executando"]))))
    running_clients = {r.client_id for r in running}
    plans = list(db.scalars(select(m.Plan)))
    items = list(db.scalars(select(m.ContentItem)))
    by_client = {c.id: c for c in clients}

    upcoming = sorted([i for i in items if today <= i.scheduled_date <= today + timedelta(days=7) and i.status != "publicado"],
                      key=lambda i: (i.scheduled_date, i.scheduled_time))
    overdue = [i for i in items if i.scheduled_date < today and i.status != "publicado"]
    awaiting = [i for i in items if i.status == "editado"]
    draft_plans = [p for p in plans if p.status == "rascunho"]

    alerts: list[dict] = []
    for c in clients:
        diag = db.scalar(select(m.Diagnosis).where(m.Diagnosis.client_id == c.id).order_by(m.Diagnosis.created_at.desc()).limit(1))
        if not diag and c.id not in running_clients:
            alerts.append({"client": c, "level": "info", "text": "Ainda sem diagnóstico estratégico."})
        elif diag and (datetime.utcnow() - diag.created_at).days > 35:
            alerts.append({"client": c, "level": "warn", "text": f"Diagnóstico com {(datetime.utcnow() - diag.created_at).days} dias — hora de atualizar."})
        cps = [p for p in plans if p.client_id == c.id and p.status in ("aprovado", "em_execucao")]
        if cps and max(p.end_date for p in cps) - today <= timedelta(days=5):
            alerts.append({"client": c, "level": "warn", "text": "Calendário atual termina em até 5 dias — gere o próximo mês."})
        if not cps and diag and not any(p.client_id == c.id and p.status == "rascunho" for p in plans):
            alerts.append({"client": c, "level": "info", "text": "Diagnóstico pronto, sem calendário ativo."})
        pub_no_metrics = [p for p in own_posts(db, c.id) if p.content_item_id and not p.metrics]
        if pub_no_metrics:
            alerts.append({"client": c, "level": "warn", "text": f"{len(pub_no_metrics)} publicação(ões) sem resultados registrados."})
    for i in overdue[:10]:
        alerts.append({"client": by_client.get(i.client_id), "level": "danger",
                       "text": f"Atrasado: “{i.theme}” ({_br(i.scheduled_date)}) está em {dict(m.PRODUCTION_STATUSES)[i.status]}."})
    errs = list(db.scalars(select(m.AgentRun).where(m.AgentRun.status == "erro",
                                                    m.AgentRun.started_at > datetime.utcnow() - timedelta(days=2))))
    for r in errs[:5]:
        alerts.append({"client": by_client.get(r.client_id), "level": "danger",
                       "text": f"Falha em “{P.PIPELINES.get(r.pipeline, r.pipeline)}”: {r.error.splitlines()[0][:140] if r.error else ''}"})

    trends = list(db.scalars(select(m.Trend).where(m.Trend.dismissed.is_(False), m.Trend.relevance >= 60)
                             .order_by(m.Trend.created_at.desc(), m.Trend.relevance.desc()).limit(8)))
    stats = {
        "clientes": len(clients),
        "em_analise": len({c.id for c in clients if c.status == "em_analise"} | (running_clients - {None})),
        "planejamentos": len([p for p in plans if p.status in ("gerando", "rascunho", "aprovado", "em_execucao")]),
        "pendentes": len([i for i in items if i.status != "publicado" and i.scheduled_date >= today]),
        "aguardando_aprovacao": len(awaiting) + len(draft_plans),
        "calendarios_ativos": len([p for p in plans if p.status in ("aprovado", "em_execucao") and p.end_date >= today]),
    }
    return render(request, "dashboard.html", stats=stats, clients=clients, alerts=alerts, trends=trends,
                  upcoming=upcoming[:12], by_client=by_client, running=running, draft_plans=draft_plans, awaiting=awaiting)


# ------------------------------------------------------------------ clientes

@app.get("/clients", response_class=HTMLResponse)
def clients_list(request: Request, db: Session = Depends(get_db)):
    clients = list(db.scalars(select(m.Client).order_by(m.Client.name)))
    info = {}
    for c in clients:
        diag = db.scalar(select(m.Diagnosis).where(m.Diagnosis.client_id == c.id).order_by(m.Diagnosis.created_at.desc()).limit(1))
        plan = db.scalar(select(m.Plan).where(m.Plan.client_id == c.id).order_by(m.Plan.start_date.desc()).limit(1))
        pend = db.scalar(select(func.count(m.ContentItem.id)).where(m.ContentItem.client_id == c.id,
                                                                     m.ContentItem.status != "publicado"))
        info[c.id] = {"diag": diag, "plan": plan, "pend": pend}
    return render(request, "clients/list.html", clients=clients, info=info)


@app.get("/clients/new", response_class=HTMLResponse)
def client_new(request: Request):
    return render(request, "clients/new.html")


@app.post("/clients")
def client_create(request: Request, name: str = Form(...), instagram: str = Form(""), brief: str = Form(""),
                  positioning: str = Form(""), segment: str = Form(""), goals: str = Form(""),
                  auto_start: str = Form("on"), db: Session = Depends(get_db)):
    h = normalize_handle(instagram)
    c = m.Client(name=name.strip(), brand=name.strip(), instagram_handle=h, instagram_url=profile_url(h),
                 business_description=brief.strip(), positioning=positioning.strip(), segment=segment.strip(),
                 marketing_goals=goals.strip(), status="em_analise" if auto_start else "novo", ai_inferred={})
    db.add(c)
    db.flush()
    log(db, "Cliente cadastrado", c.id)
    db.commit()
    if auto_start and settings.ai_enabled:
        P.start("onboarding", c.id, P.onboarding)
    elif auto_start:
        c.status = "novo"
        db.commit()
    return back(f"/clients/{c.id}")


@app.post("/clients/demo")
def client_demo(db: Session = Depends(get_db)):
    from .demo import create_demo_client
    c = create_demo_client(db)
    return back(f"/clients/{c.id}")


TABS = [("visao", "Visão geral"), ("perfil", "Perfil"), ("dados", "Dados & fontes"), ("conteudos", "Conteúdos"),
        ("metricas", "Métricas"), ("concorrentes", "Concorrência"), ("tendencias", "Tendências"),
        ("planejamento", "Planejamento"), ("producao", "Produção"), ("memoria", "Memória"),
        ("relatorios", "Relatórios"), ("atividade", "Atividade")]


@app.get("/clients/{cid}", response_class=HTMLResponse)
@app.get("/clients/{cid}/t/{tab}", response_class=HTMLResponse)
def client_page(request: Request, cid: int, tab: str = "visao", db: Session = Depends(get_db)):
    c = get_client(db, cid)
    ctx: dict[str, Any] = {"c": c, "tab": tab, "tabs": TABS}
    runs = list(db.scalars(for_client(m.AgentRun, cid).order_by(m.AgentRun.started_at.desc()).limit(8)))
    ctx["runs"] = runs
    ctx["active_runs"] = [r for r in runs if r.status in ("na_fila", "executando")]
    posts = own_posts(db, cid)
    if tab == "visao":
        ctx["diag"] = db.scalar(for_client(m.Diagnosis, cid).order_by(m.Diagnosis.created_at.desc()).limit(1))
        ctx["diags"] = list(db.scalars(for_client(m.Diagnosis, cid).order_by(m.Diagnosis.created_at.desc())))
        ctx["inventory"] = data_inventory(db, c)
        ctx["graph"] = latest_snapshot(db, cid, "instagram_graph")
        ctx["research"] = latest_snapshot(db, cid, "web_research")
        ctx["plan"] = db.scalar(for_client(m.Plan, cid).order_by(m.Plan.start_date.desc()).limit(1))
        ctx["pending"] = list(db.scalars(for_client(m.ContentItem, cid).where(m.ContentItem.status != "publicado")
                                         .order_by(m.ContentItem.scheduled_date).limit(6)))
    elif tab == "perfil":
        ctx["research"] = latest_snapshot(db, cid, "web_research")
    elif tab == "dados":
        ctx["assets"] = list(db.scalars(for_client(m.Asset, cid).where(m.Asset.content_item_id.is_(None))
                                        .order_by(m.Asset.created_at.desc())))
        ctx["graph"] = latest_snapshot(db, cid, "instagram_graph")
        ctx["research"] = latest_snapshot(db, cid, "web_research")
        ctx["account"] = latest_snapshot(db, cid, "manual_account")
        ctx["inventory"] = data_inventory(db, c)
        ctx["posts"] = posts
        ctx["ffmpeg"] = ffmpeg_available()
    elif tab == "conteudos":
        ctx["posts"] = posts
        ctx["assets_by_post"] = {}
        for a in db.scalars(for_client(m.Asset, cid).where(m.Asset.post_id.is_not(None))):
            ctx["assets_by_post"].setdefault(a.post_id, []).append(a)
    elif tab == "metricas":
        ctx["stats"] = mt.compute(posts, followers(db, cid))
        ctx["perf"] = latest_snapshot(db, cid, "performance_insights")
        ctx["posts"] = posts
        ctx["account_reports"] = list(db.scalars(for_client(m.ProfileSnapshot, cid).where(
            m.ProfileSnapshot.source.in_(["report_account", "manual_account"])).order_by(m.ProfileSnapshot.created_at.desc())))
    elif tab == "concorrentes":
        ctx["competitors"] = list(db.scalars(for_client(m.Competitor, cid).order_by(m.Competitor.created_at)))
        ctx["comp"] = latest_snapshot(db, cid, "competitive_analysis")
    elif tab == "tendencias":
        ctx["trends"] = list(db.scalars(for_client(m.Trend, cid).where(m.Trend.dismissed.is_(False))
                                        .order_by(m.Trend.identified_at.desc(), m.Trend.relevance.desc())))
    elif tab == "planejamento":
        ctx["plans"] = list(db.scalars(for_client(m.Plan, cid).order_by(m.Plan.start_date.desc())))
        ctx["default_start"] = (date.today() + timedelta(days=1)).isoformat()
        last = ctx["plans"][0] if ctx["plans"] else None
        if last and last.end_date >= date.today():
            ctx["default_start"] = (last.end_date + timedelta(days=1)).isoformat()
    elif tab == "producao":
        plan_id = request.query_params.get("plan")
        plans = list(db.scalars(for_client(m.Plan, cid).order_by(m.Plan.start_date.desc())))
        plan = next((p for p in plans if str(p.id) == plan_id), plans[0] if plans else None)
        ctx["plans"], ctx["plan"] = plans, plan
        ctx["view"] = request.query_params.get("view", "quadro")
        if plan:
            ctx["weeks"] = _weeks(plan)
    elif tab == "memoria":
        ctx["memory"] = list(db.scalars(for_client(m.StrategicMemory, cid).order_by(m.StrategicMemory.created_at.desc())))
    elif tab == "relatorios":
        ctx["reports"] = list(db.scalars(for_client(m.Report, cid).order_by(m.Report.created_at.desc())))
        t = date.today()
        first = t.replace(day=1)
        prev_end = first - timedelta(days=1)
        ctx["default_period"] = (prev_end.replace(day=1).isoformat(), prev_end.isoformat())
        ctx["current_period"] = (first.isoformat(), t.isoformat())
    elif tab == "atividade":
        ctx["activities"] = list(db.scalars(for_client(m.Activity, cid).order_by(m.Activity.created_at.desc()).limit(200)))
        ctx["all_runs"] = list(db.scalars(for_client(m.AgentRun, cid).order_by(m.AgentRun.started_at.desc()).limit(100)))
    else:
        raise HTTPException(404)
    return render(request, "clients/detail.html", **ctx)


def _weeks(plan: m.Plan) -> list[list[dict]]:
    start = plan.start_date - timedelta(days=plan.start_date.weekday())
    by_day: dict = {}
    for it in plan.items:
        by_day.setdefault(it.scheduled_date, []).append(it)
    weeks, d = [], start
    while d <= plan.end_date:
        weeks.append([{"date": d + timedelta(days=i), "in": plan.start_date <= d + timedelta(days=i) <= plan.end_date,
                       "items": by_day.get(d + timedelta(days=i), [])} for i in range(7)])
        d += timedelta(days=7)
    return weeks


@app.post("/clients/{cid}/edit")
async def client_edit(request: Request, cid: int, db: Session = Depends(get_db)):
    c = get_client(db, cid)
    form = await request.form()
    fields = ["name", "brand", "segment", "business_description", "marketing_goals", "target_audience", "tone_of_voice",
              "positioning", "products", "differentials", "strategic_notes", "production_capacity", "status"]
    for f in fields:
        if f in form:
            setattr(c, f, str(form[f]).strip())
    if "instagram_handle" in form:
        c.instagram_handle = normalize_handle(str(form["instagram_handle"]))
        c.instagram_url = profile_url(c.instagram_handle)
    log(db, "Dados do cliente editados", cid)
    db.commit()
    return back(f"/clients/{cid}/t/perfil")


@app.post("/clients/{cid}/inferred/{field}")
def accept_inferred(cid: int, field: str, action: str = Form("accept"), db: Session = Depends(get_db)):
    c = get_client(db, cid)
    inf = dict(c.ai_inferred or {})
    if field in inf:
        if action == "accept" and hasattr(c, field):
            setattr(c, field, inf[field]["valor"])
            log(db, f"Sugestão da IA aceita: {field}", cid)
        inf.pop(field)
        c.ai_inferred = inf
        db.commit()
    return back(f"/clients/{cid}/t/perfil")


@app.post("/clients/{cid}/delete")
def client_delete(cid: int, confirm: str = Form(""), db: Session = Depends(get_db)):
    c = get_client(db, cid)
    if confirm.strip().lower() != (c.name or "").strip().lower():
        raise HTTPException(400, "Digite o nome do cliente para confirmar.")
    db.delete(c)
    db.commit()
    return back("/clients")


RUNNABLE = {"onboarding": P.onboarding, "collect": P.collect, "analyze_posts": P.analyze_posts,
            "performance": P.performance, "trends": P.trends, "competitive": P.competitive,
            "diagnosis": P.diagnosis, "learn": P.learn}


@app.post("/clients/{cid}/run/{pipeline}")
def run_pipeline(request: Request, cid: int, pipeline: str, next: str = Form(""), db: Session = Depends(get_db)):
    c = get_client(db, cid)
    if pipeline not in RUNNABLE:
        raise HTTPException(404)
    if not settings.ai_enabled:
        return back(f"/settings?need=ai")
    if pipeline == "onboarding":
        c.status = "em_analise"
        db.commit()
    kwargs = {"only_new": False} if pipeline == "analyze_posts" and request.query_params.get("all") else {}
    P.start(pipeline, cid, RUNNABLE[pipeline], **kwargs)
    return back(next or f"/clients/{cid}")


@app.get("/clients/{cid}/runs.json")
def runs_json(cid: int, db: Session = Depends(get_db)):
    get_client(db, cid)
    runs = list(db.scalars(for_client(m.AgentRun, cid).order_by(m.AgentRun.started_at.desc()).limit(5)))
    return [{"id": r.id, "pipeline": P.PIPELINES.get(r.pipeline, r.pipeline), "status": r.status, "step": r.step,
             "agent": r.agent, "error": (r.error or "").splitlines()[0][:300] if r.error else ""} for r in runs]


# ------------------------------------------------------------------ dados & fontes

@app.post("/clients/{cid}/posts")
async def post_add(request: Request, cid: int, db: Session = Depends(get_db)):
    get_client(db, cid)
    f = await request.form()
    url = str(f.get("permalink", "")).strip()
    when = str(f.get("published_at", "")).strip()
    p = m.Post(client_id=cid, permalink=url, format=str(f.get("format", "desconhecido")),
               caption=str(f.get("caption", "")), source="link" if url else "manual",
               published_at=datetime.fromisoformat(when) if when else None)
    mets = {}
    for k in mt.METRICS:
        v = str(f.get(f"m_{k}", "")).strip()
        if v:
            mets = mt.set_metric(mets, k, v, "inserção manual", str(f.get(f"o_{k}", "")) or None)
    p.metrics = mets
    item_id = str(f.get("content_item_id", "")).strip()
    if item_id:
        it = owned(db, m.ContentItem, int(item_id), cid)
        p.content_item_id = it.id
        it.status = "publicado"
    db.add(p)
    log(db, "Publicação cadastrada manualmente" + (f" ({url})" if url else ""), cid)
    db.commit()
    return back(str(f.get("next") or f"/clients/{cid}/t/conteudos"))


@app.post("/clients/{cid}/posts/{pid}/metrics")
async def post_metrics(request: Request, cid: int, pid: int, db: Session = Depends(get_db)):
    p = owned(db, m.Post, pid, cid)
    f = await request.form()
    mets = dict(p.metrics or {})
    for k in mt.METRICS:
        v = str(f.get(f"m_{k}", "")).strip()
        if v:
            mets = mt.set_metric(mets, k, v, "inserção manual")
        elif f.get(f"clear_{k}"):
            mets.pop(k, None)
    p.metrics = mets
    for fld in ("caption", "format"):
        if fld in f:
            setattr(p, fld, str(f[fld]))
    if f.get("published_at"):
        p.published_at = datetime.fromisoformat(str(f["published_at"]))
    log(db, "Métricas atualizadas manualmente", cid, post=pid)
    db.commit()
    return back(str(f.get("next") or f"/clients/{cid}/t/conteudos#post-{pid}"))


@app.post("/clients/{cid}/posts/{pid}/delete")
def post_delete(cid: int, pid: int, db: Session = Depends(get_db)):
    db.delete(owned(db, m.Post, pid, cid))
    db.commit()
    return back(f"/clients/{cid}/t/conteudos")


@app.post("/clients/{cid}/posts/{pid}/analyze")
def post_analyze(cid: int, pid: int, db: Session = Depends(get_db)):
    owned(db, m.Post, pid, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    P.start("analyze_posts", cid, P.analyze_posts, post_ids=[pid], only_new=False)
    return back(f"/clients/{cid}/t/conteudos#post-{pid}")


@app.post("/clients/{cid}/uploads")
async def upload(cid: int, kind: str = Form(...), files: list[UploadFile] = File(...), description: str = Form(""),
                 post_id: str = Form(""), new_post: str = Form(""), manual_transcript: str = Form(""),
                 item_id: str = Form(""), next: str = Form(""), db: Session = Depends(get_db)):
    get_client(db, cid)
    created = []
    for up in files:
        if not up.filename:
            continue
        path, size, mime = await save_upload(cid, up, kind)
        pid = int(post_id) if post_id else None
        if pid:
            owned(db, m.Post, pid, cid)
        if not pid and new_post and kind in ("video", "screenshot"):
            p = m.Post(client_id=cid, source="upload", format="reels" if kind == "video" else "imagem",
                       caption=description)
            db.add(p)
            db.flush()
            pid = p.id
        a = m.Asset(client_id=cid, kind=kind, filename=up.filename, path=str(path), mime=mime, size=size,
                    description=description, post_id=pid,
                    content_item_id=owned(db, m.ContentItem, int(item_id), cid).id if item_id else None,
                    extracted={"manual_transcript": manual_transcript} if manual_transcript else {})
        db.add(a)
        db.flush()
        created.append(a.id)
    log(db, f"{len(created)} arquivo(s) enviado(s) ({kind})", cid)
    db.commit()
    for aid in created:
        a = db.get(m.Asset, aid)
        tabular = Path(a.path).suffix.lower() in (".csv", ".xlsx", ".xlsm", ".tsv")
        if kind == "report" and tabular or (kind == "video" and not settings.ai_enabled):
            # leitura direta de planilha / extração de frames: não depende de IA
            P.start("process_asset", cid, lambda run, c, aid=aid: _process_no_ai(c, aid))
        elif kind in ("video", "report") or (kind == "screenshot" and a.post_id):
            if settings.ai_enabled:
                P.start("process_asset", cid, P.process_asset, aid)
    return back(next or f"/clients/{cid}/t/dados")


def _process_no_ai(cid: int, aid: int) -> dict:
    from .db import SessionLocal
    from .services import ingest
    with SessionLocal() as db:
        a = db.get(m.Asset, aid)
        out = ingest.process_asset(db, a)
        db.commit()
    out.pop("analyze_post_id", None)
    return out


@app.get("/clients/{cid}/files/{aid}")
def file_get(cid: int, aid: int, frame: int | None = None, db: Session = Depends(get_db)):
    a = owned(db, m.Asset, aid, cid)
    if frame is not None:
        frames = (a.extracted or {}).get("frames", [])
        if frame >= len(frames):
            raise HTTPException(404)
        return FileResponse(resolve(cid, frames[frame]["path"]))
    return FileResponse(resolve(cid, a.path), filename=a.filename, media_type=a.mime or None)


@app.post("/clients/{cid}/files/{aid}/delete")
def file_delete(cid: int, aid: int, next: str = Form(""), db: Session = Depends(get_db)):
    a = owned(db, m.Asset, aid, cid)
    try:
        resolve(cid, a.path).unlink(missing_ok=True)
    except HTTPException:
        pass
    db.delete(a)
    db.commit()
    return back(next or f"/clients/{cid}/t/dados")


@app.post("/clients/{cid}/account")
def account_data(cid: int, followers_count: str = Form(""), following: str = Form(""), media_count: str = Form(""),
                 bio: str = Form(""), db: Session = Depends(get_db)):
    get_client(db, cid)
    data = {k: v for k, v in {"followers": followers_count.replace(".", ""), "following": following.replace(".", ""),
                              "media_count": media_count.replace(".", ""), "bio": bio}.items() if v}
    db.add(m.ProfileSnapshot(client_id=cid, source="manual_account", data={**data, "origem": "inserção manual"}))
    log(db, "Dados da conta informados manualmente", cid)
    db.commit()
    return back(f"/clients/{cid}/t/dados")


# ------------------------------------------------------------------ concorrentes / tendências / memória

@app.post("/clients/{cid}/competitors")
def competitor_add(cid: int, handle: str = Form(...), kind: str = Form("concorrente"), notes: str = Form(""),
                   db: Session = Depends(get_db)):
    get_client(db, cid)
    h = normalize_handle(handle)
    db.add(m.Competitor(client_id=cid, handle=h, url=profile_url(h), kind=kind, notes=notes))
    log(db, f"Referência cadastrada: @{h}", cid)
    db.commit()
    return back(f"/clients/{cid}/t/concorrentes")


@app.post("/clients/{cid}/competitors/{coid}/delete")
def competitor_delete(cid: int, coid: int, db: Session = Depends(get_db)):
    db.delete(owned(db, m.Competitor, coid, cid))
    db.commit()
    return back(f"/clients/{cid}/t/concorrentes")


@app.post("/clients/{cid}/trends/{tid}/dismiss")
def trend_dismiss(cid: int, tid: int, db: Session = Depends(get_db)):
    owned(db, m.Trend, tid, cid).dismissed = True
    db.commit()
    return back(f"/clients/{cid}/t/tendencias")


@app.post("/clients/{cid}/memory")
def memory_add(cid: int, kind: str = Form("decisao"), text: str = Form(...), evidence: str = Form(""),
               db: Session = Depends(get_db)):
    get_client(db, cid)
    db.add(m.StrategicMemory(client_id=cid, kind=kind, text=text.strip(), evidence=evidence.strip(), source="social_media"))
    log(db, "Registro adicionado à memória estratégica", cid)
    db.commit()
    return back(f"/clients/{cid}/t/memoria")


@app.post("/clients/{cid}/memory/{mid}/toggle")
def memory_toggle(cid: int, mid: int, db: Session = Depends(get_db)):
    r = owned(db, m.StrategicMemory, mid, cid)
    r.active = not r.active
    db.commit()
    return back(f"/clients/{cid}/t/memoria")


# ------------------------------------------------------------------ planejamento

@app.post("/clients/{cid}/plans")
def plan_create(cid: int, start_date: str = Form(...), db: Session = Depends(get_db)):
    get_client(db, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    P.start("plan", cid, P.plan, start_date)
    return back(f"/clients/{cid}/t/planejamento")


@app.get("/clients/{cid}/plans/{plan_id}", response_class=HTMLResponse)
def plan_view(request: Request, cid: int, plan_id: int, db: Session = Depends(get_db)):
    c = get_client(db, cid)
    plan = owned(db, m.Plan, plan_id, cid)
    counts: dict = {}
    pillars: dict = {}
    for it in plan.items:
        counts[it.format] = counts.get(it.format, 0) + 1
        pillars[it.pillar] = pillars.get(it.pillar, 0) + 1
    runs = list(db.scalars(for_client(m.AgentRun, cid).where(m.AgentRun.status.in_(["na_fila", "executando"]))))
    return render(request, "plan.html", c=c, plan=plan, weeks=_weeks(plan), counts=counts, pillars=pillars,
                  active_runs=runs)


@app.post("/clients/{cid}/plans/{plan_id}/approve")
def plan_approve(cid: int, plan_id: int, db: Session = Depends(get_db)):
    plan = owned(db, m.Plan, plan_id, cid)
    plan.status = "aprovado"
    plan.approved_at = datetime.utcnow()
    db.add(m.StrategicMemory(client_id=cid, kind="decisao", source="social_media",
                             text=f"Planejamento {plan.title} aprovado. Cadência: {plan.strategy.get('cadencia', {}).get('publicacoes_por_semana')} posts/semana.",
                             evidence=plan.strategy.get("objetivo_do_mes", "")))
    log(db, f"Planejamento aprovado: {plan.title}", cid)
    db.commit()
    return back(f"/clients/{cid}/plans/{plan_id}")


@app.post("/clients/{cid}/plans/{plan_id}/notes")
def plan_notes(cid: int, plan_id: int, notes: str = Form(""), db: Session = Depends(get_db)):
    owned(db, m.Plan, plan_id, cid).notes = notes
    db.commit()
    return back(f"/clients/{cid}/plans/{plan_id}")


@app.post("/clients/{cid}/plans/{plan_id}/write")
def plan_write(cid: int, plan_id: int, db: Session = Depends(get_db)):
    owned(db, m.Plan, plan_id, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    P.start("write_contents", cid, P.write_contents, plan_id)
    return back(f"/clients/{cid}/plans/{plan_id}")


@app.post("/clients/{cid}/plans/{plan_id}/delete")
def plan_delete(cid: int, plan_id: int, db: Session = Depends(get_db)):
    plan = owned(db, m.Plan, plan_id, cid)
    db.delete(plan)
    log(db, f"Planejamento excluído: {plan.title}", cid)
    db.commit()
    return back(f"/clients/{cid}/t/planejamento")


@app.post("/clients/{cid}/plans/{plan_id}/items")
def item_add(cid: int, plan_id: int, scheduled_date: str = Form(...), format: str = Form(...), theme: str = Form(...),
             pillar: str = Form(...), objective: str = Form(""), db: Session = Depends(get_db)):
    owned(db, m.Plan, plan_id, cid)
    it = m.ContentItem(client_id=cid, plan_id=plan_id, scheduled_date=date.fromisoformat(scheduled_date),
                       format=format, theme=theme, pillar=pillar, objective=objective,
                       justification="Adicionado manualmente pelo social media.", locked=True)
    db.add(it)
    db.commit()
    return back(f"/clients/{cid}/items/{it.id}")


# ------------------------------------------------------------------ peças de conteúdo

@app.get("/clients/{cid}/items/{iid}", response_class=HTMLResponse)
def item_view(request: Request, cid: int, iid: int, db: Session = Depends(get_db)):
    c = get_client(db, cid)
    it = owned(db, m.ContentItem, iid, cid)
    atts = list(db.scalars(for_client(m.Asset, cid).where(m.Asset.content_item_id == iid)))
    post = db.scalar(for_client(m.Post, cid).where(m.Post.content_item_id == iid))
    runs = list(db.scalars(for_client(m.AgentRun, cid).where(m.AgentRun.status.in_(["na_fila", "executando"]))))
    trend = db.get(m.Trend, it.trend_id) if it.trend_id else None
    return render(request, "item.html", c=c, it=it, atts=atts, post=post, active_runs=runs, trend=trend,
                  fields=_flatten(it.content))


def _flatten(d: Any, prefix: str = "") -> list[tuple[str, str, Any]]:
    """Transforma o conteúdo estruturado em campos editáveis (caminho, rótulo, valor)."""
    out: list = []
    if isinstance(d, dict):
        for k, v in d.items():
            out += _flatten(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(d, list) and d and all(isinstance(x, str) for x in d):
        out.append((prefix, prefix, "\n".join(d)))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            out += _flatten(v, f"{prefix}.{i}")
    else:
        out.append((prefix, prefix, "" if d is None else d))
    return out


def _set_path(d: Any, path: str, value: str):
    keys = path.split(".")
    cur = d
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    last = keys[-1]
    old = cur[int(last)] if isinstance(cur, list) else cur.get(last)
    if isinstance(old, list):
        value = [x.strip() for x in value.splitlines() if x.strip()]
    elif isinstance(old, int) and not isinstance(old, bool):
        try:
            value = int(value)
        except ValueError:
            value = old
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


@app.post("/clients/{cid}/items/{iid}/edit")
async def item_edit(request: Request, cid: int, iid: int, db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    f = await request.form()
    before = P._snapshot(it)
    changed = []
    for fld in ("theme", "pillar", "format", "objective", "justification", "reference", "scheduled_time", "recording_notes"):
        if fld in f and str(f[fld]) != str(getattr(it, fld) or ""):
            setattr(it, fld, str(f[fld]))
            changed.append(fld)
    if f.get("scheduled_date") and f["scheduled_date"] != it.scheduled_date.isoformat():
        it.scheduled_date = date.fromisoformat(str(f["scheduled_date"]))
        changed.append("data")
    content = json.loads(json.dumps(it.content or {}))
    for k, v in f.items():
        if k.startswith("c:"):
            path = k[2:]
            try:
                _set_path(content, path, str(v))
            except (KeyError, IndexError, ValueError):
                continue
    if content != (it.content or {}):
        it.content = content
        changed.append("conteúdo")
    if changed:
        db.add(m.ContentVersion(client_id=cid, item_id=it.id, version=it.version, snapshot=before,
                                reason="Edição manual: " + ", ".join(changed), author="social_media"))
        it.version += 1
        it.locked = True if f.get("lock") else it.locked
        log(db, f"Conteúdo editado: {it.theme}", cid, campos=changed)
    db.commit()
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/status")
async def item_status(request: Request, cid: int, iid: int, db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    if request.headers.get("content-type", "").startswith("application/json"):
        body = await request.json()
        status = body.get("status")
    else:
        status = (await request.form()).get("status")
    if status not in dict(m.PRODUCTION_STATUSES):
        raise HTTPException(400)
    old = it.status
    it.status = status
    log(db, f"Status: “{it.theme}” {old} → {status}", cid)
    db.commit()
    if request.headers.get("content-type", "").startswith("application/json"):
        return {"ok": True}
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/regenerate")
def item_regenerate(cid: int, iid: int, instruction: str = Form(""), db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    if it.content:
        P.start("regenerate_item", cid, P.regenerate_item, iid, instruction.strip())
    else:
        P.start("write_contents", cid, P.write_contents, it.plan_id, [iid])
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/replace")
def item_replace(cid: int, iid: int, instruction: str = Form(""), db: Session = Depends(get_db)):
    owned(db, m.ContentItem, iid, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    P.start("replace_item", cid, P.replace_item, iid, instruction.strip())
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/lock")
def item_lock(cid: int, iid: int, db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    it.locked = not it.locked
    db.commit()
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/note")
def item_note(cid: int, iid: int, text: str = Form(...), remember: str = Form(""), db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    db.add(m.Note(client_id=cid, item_id=iid, text=text.strip()))
    if remember:
        db.add(m.StrategicMemory(client_id=cid, kind="preferencia", text=text.strip(), evidence=f"Observação em “{it.theme}”",
                                 source="social_media"))
    db.commit()
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/restore/{vid}")
def item_restore(cid: int, iid: int, vid: int, db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    v = owned(db, m.ContentVersion, vid, cid)
    if v.item_id != it.id:
        raise HTTPException(404)
    db.add(m.ContentVersion(client_id=cid, item_id=it.id, version=it.version, snapshot=P._snapshot(it),
                            reason=f"Antes de restaurar a v{v.version}", author="social_media"))
    s = v.snapshot
    it.content, it.creative_concept = s.get("conteudo", {}), s.get("conceito", {})
    it.theme, it.pillar, it.format = s.get("tema", it.theme), s.get("pilar", it.pillar), s.get("formato", it.format)
    it.objective, it.justification = s.get("objetivo", it.objective), s.get("justificativa", it.justification)
    it.version += 1
    db.commit()
    return back(f"/clients/{cid}/items/{iid}")


@app.post("/clients/{cid}/items/{iid}/delete")
def item_delete(cid: int, iid: int, db: Session = Depends(get_db)):
    it = owned(db, m.ContentItem, iid, cid)
    pid = it.plan_id
    db.delete(it)
    log(db, f"Publicação removida do plano: {it.theme}", cid)
    db.commit()
    return back(f"/clients/{cid}/plans/{pid}")


# ------------------------------------------------------------------ relatórios

@app.post("/clients/{cid}/reports")
def report_create(cid: int, start: str = Form(...), end: str = Form(...), db: Session = Depends(get_db)):
    get_client(db, cid)
    if not settings.ai_enabled:
        return back("/settings?need=ai")
    P.start("report", cid, P.report, start, end)
    return back(f"/clients/{cid}/t/relatorios")


@app.get("/clients/{cid}/reports/{rid}", response_class=HTMLResponse)
def report_view(request: Request, cid: int, rid: int, db: Session = Depends(get_db)):
    c = get_client(db, cid)
    r = owned(db, m.Report, rid, cid)
    return render(request, "report.html", c=c, r=r)


@app.get("/clients/{cid}/reports/{rid}/pdf")
def report_pdf(cid: int, rid: int, db: Session = Depends(get_db)):
    c = get_client(db, cid)
    r = owned(db, m.Report, rid, cid)
    pdf = pdf_report.build(c, r)
    name = f"relatorio_{normalize_handle(c.instagram_handle or c.name) or 'cliente'}_{r.period_start:%Y-%m}.pdf"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ configurações

@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request):
    return render(request, "settings.html", ffmpeg=ffmpeg_available(), need=request.query_params.get("need"))
