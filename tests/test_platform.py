import io
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import models as m
from app.ai import llm as llm_mod
from app.ai import pipelines as P
from app.db import SessionLocal, init_db
from app.main import app
from app.services import metrics as mt
from tests.fake_llm import FakeLLM

P.SYNC_MODE = True


@pytest.fixture(scope="module")
def fake():
    f = FakeLLM()
    llm_mod.set_llm(f)
    return f


@pytest.fixture(scope="module")
def client(fake):
    init_db()
    with TestClient(app) as c:
        r = c.post("/setup", data={"name": "Admin", "email": "a@a.com", "password": "senha-segura"}, follow_redirects=False)
        assert r.status_code == 303
        yield c


def _client_id(name):
    with SessionLocal() as db:
        return db.scalar(select(m.Client.id).where(m.Client.name == name))


def test_login_required():
    with TestClient(app) as c:
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_create_client_runs_onboarding(client, fake):
    r = client.post("/clients", data={"name": "Loja A", "instagram": "https://instagram.com/lojaa/", "brief": "Moda",
                                      "auto_start": "on"})
    assert r.status_code == 200
    cid = _client_id("Loja A")
    with SessionLocal() as db:
        c = db.get(m.Client, cid)
        assert c.instagram_handle == "lojaa"
        assert c.ai_inferred, "campos inferidos pela IA devem ser guardados à parte"
        assert c.business_description == "Moda", "o que eu digitei não é sobrescrito"
        diag = db.scalar(select(m.Diagnosis).where(m.Diagnosis.client_id == cid))
        assert diag and diag.validated_by_strategist
        trends = list(db.scalars(select(m.Trend).where(m.Trend.client_id == cid)))
        verified = [t for t in trends if t.certainty == "confirmada"]
        # tendência "confirmada" com fonte não pesquisada é rebaixada
        assert all(any(s["verified"] for s in t.sources) for t in verified)
        assert any(t.event_date == date.today() for t in trends)
        run = db.scalar(select(m.AgentRun).where(m.AgentRun.client_id == cid, m.AgentRun.pipeline == "onboarding"))
        assert run.status == "concluido", run.error
    for tab in ["visao", "perfil", "dados", "conteudos", "metricas", "concorrentes", "tendencias", "planejamento",
                "producao", "memoria", "relatorios", "atividade"]:
        r = client.get(f"/clients/{cid}/t/{tab}")
        assert r.status_code == 200, (tab, r.text[:2000])


def test_manual_post_metrics_and_stats(client):
    cid = _client_id("Loja A")
    for i, (fmt, reach) in enumerate([("reels", 5000), ("carrossel", 2000), ("imagem", 900), ("reels", 7000)]):
        client.post(f"/clients/{cid}/posts", data={"permalink": f"https://www.instagram.com/p/abc{i}/", "format": fmt,
                                                   "caption": f"post {i}", "published_at": f"2026-11-0{i+1}T10:00",
                                                   "m_reach": str(reach), "m_likes": "1.200", "m_saves": "40"})
    with SessionLocal() as db:
        posts = [p for p in db.scalars(select(m.Post).where(m.Post.client_id == cid))]
        assert posts[0].metrics["likes"]["value"] == 1200
        assert posts[0].metrics["reach"]["origin"] == "private"
        st = mt.compute(posts)
        assert st["basis"] == "reach" and not st["partial"]
        assert st["top5"][0]["score"] == 7000
        assert st["by_format"]["reels"]["n"] == 2


def test_public_only_is_partial():
    class P_:
        def __init__(s, i, likes):
            s.id, s.format, s.permalink, s.published_at, s.caption, s.analysis, s.competitor_id = i, "reels", "", None, "", {}, None
            s.metrics = mt.set_metric({}, "likes", likes, "api", "public")
    st = mt.compute([P_(1, 10), P_(2, 30)])
    assert st["partial"] and st["basis"] == "weighted_interactions"


def test_csv_report_import(client):
    cid = _client_id("Loja A")
    csv = "Link permanente;Data;Tipo;Alcance;Salvamentos;Compartilhamentos\nhttps://www.instagram.com/p/abc0/;01/11/2026;Reels;9.999;77;12\n"
    r = client.post(f"/clients/{cid}/uploads", data={"kind": "report"},
                    files={"files": ("insights.csv", io.BytesIO(csv.encode()), "text/csv")})
    assert r.status_code == 200
    with SessionLocal() as db:
        p = db.scalar(select(m.Post).where(m.Post.client_id == cid, m.Post.permalink.contains("abc0")))
        assert p.metrics["reach"]["value"] == 9999 and p.metrics["saves"]["value"] == 77


def test_plan_generation_validation_and_scripts(client, fake):
    cid = _client_id("Loja A")
    start = (date.today() + timedelta(days=1)).isoformat()
    client.post(f"/clients/{cid}/plans", data={"start_date": start})
    with SessionLocal() as db:
        plan = db.scalar(select(m.Plan).where(m.Plan.client_id == cid))
        assert plan.status == "rascunho"
        assert plan.validation["revisado"] is True  # estrategista pediu correções → planejador refez
        assert len(plan.items) == 8  # item fora do período foi descartado
        assert all(it.content for it in plan.items)
        assert all(it.status == "roteirizado" for it in plan.items)
        reels = next(it for it in plan.items if it.format == "reels")
        assert "sequencia_de_cenas" in reels.content
        car = next(it for it in plan.items if it.format == "carrossel")
        assert "slides" in car.content
        plan_id, item_id, other_id = plan.id, reels.id, car.id
        other_before = dict(car.content)
    assert client.get(f"/clients/{cid}/plans/{plan_id}").status_code == 200
    assert client.get(f"/clients/{cid}/items/{item_id}").status_code == 200
    assert client.get(f"/clients/{cid}/t/producao?plan={plan_id}&view=calendario").status_code == 200

    # nova versão de UMA peça preserva o restante
    client.post(f"/clients/{cid}/items/{item_id}/regenerate", data={"instruction": "mais descontraído"})
    client.post(f"/clients/{cid}/items/{item_id}/replace", data={"instruction": "bastidores"})
    with SessionLocal() as db:
        it = db.get(m.ContentItem, item_id)
        assert it.version == 3 and len(it.versions) == 2
        assert db.get(m.ContentItem, other_id).content == other_before

    # edição manual gera versão e trava
    r = client.post(f"/clients/{cid}/items/{item_id}/edit", data={"theme": "Meu tema", "lock": "1"})
    with SessionLocal() as db:
        it = db.get(m.ContentItem, item_id)
        assert it.theme == "Meu tema" and it.locked and it.version == 4
    # kanban
    r = client.post(f"/clients/{cid}/items/{item_id}/status", json={"status": "aguardando_gravacao"})
    assert r.json() == {"ok": True}
    client.post(f"/clients/{cid}/plans/{plan_id}/approve")
    with SessionLocal() as db:
        assert db.get(m.Plan, plan_id).status == "aprovado"
        assert db.scalar(select(m.StrategicMemory).where(m.StrategicMemory.client_id == cid, m.StrategicMemory.kind == "decisao"))


def test_mark_published_learn_and_report_pdf(client):
    cid = _client_id("Loja A")
    with SessionLocal() as db:
        it = db.scalar(select(m.ContentItem).where(m.ContentItem.client_id == cid))
    client.post(f"/clients/{cid}/posts", data={"content_item_id": str(it.id), "format": "reels",
                                               "published_at": date.today().isoformat() + "T10:00", "m_views": "3000"})
    with SessionLocal() as db:
        assert db.get(m.ContentItem, it.id).status == "publicado"
    client.post(f"/clients/{cid}/run/learn")
    with SessionLocal() as db:
        assert db.scalar(select(m.StrategicMemory).where(m.StrategicMemory.client_id == cid, m.StrategicMemory.source == "ia"))
    s, e = (date.today() - timedelta(days=60)).isoformat(), date.today().isoformat()
    client.post(f"/clients/{cid}/reports", data={"start": s, "end": e})
    with SessionLocal() as db:
        rep = db.scalar(select(m.Report).where(m.Report.client_id == cid))
    assert client.get(f"/clients/{cid}/reports/{rep.id}").status_code == 200
    pdf = client.get(f"/clients/{cid}/reports/{rep.id}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_client_isolation(client):
    client.post("/clients", data={"name": "Loja B", "brief": "x"})
    a, b = _client_id("Loja A"), _client_id("Loja B")
    with SessionLocal() as db:
        item = db.scalar(select(m.ContentItem).where(m.ContentItem.client_id == a))
        post = db.scalar(select(m.Post).where(m.Post.client_id == a))
        plan = db.scalar(select(m.Plan).where(m.Plan.client_id == a))
    assert client.get(f"/clients/{b}/items/{item.id}").status_code == 404
    assert client.get(f"/clients/{b}/plans/{plan.id}").status_code == 404
    assert client.post(f"/clients/{b}/posts/{post.id}/delete").status_code == 404
    from app.ai.context import build
    with SessionLocal() as db:
        ctx = build(db, db.get(m.Client, b))
    assert "Loja A" not in ctx and "abc0" not in ctx


def test_video_upload_extracts_frames(client, tmp_path):
    import shutil, subprocess
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg ausente")
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    cid = _client_id("Loja B")
    client.post(f"/clients/{cid}/uploads", data={"kind": "video", "new_post": "1", "description": "teste"},
                files={"files": ("v.mp4", v.read_bytes(), "video/mp4")})
    with SessionLocal() as db:
        a = db.scalar(select(m.Asset).where(m.Asset.client_id == cid, m.Asset.kind == "video"))
        assert a.processed and len(a.extracted["frames"]) >= 4
        assert abs(a.extracted["duration_s"] - 6) < 0.5
        p = db.get(m.Post, a.post_id)
        assert p.analysis and any("frames" in i for i in p.analysis_inputs)
    assert client.get(f"/clients/{cid}/files/{a.id}?frame=0").status_code == 200


def test_demo_and_dashboard(client):
    r = client.post("/clients/demo")
    assert r.status_code == 200 and "DEMONSTRAÇÃO" in r.text
    r = client.get("/")
    assert r.status_code == 200 and "Alertas estratégicos" in r.text
    assert client.get("/settings").status_code == 200
    assert client.get("/clients").status_code == 200
