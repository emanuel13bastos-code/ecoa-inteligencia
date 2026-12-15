"""Cliente de DEMONSTRAÇÃO — todos os dados são fictícios e identificados como exemplo."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from . import models as m
from .services import metrics as mt
from .services.activity import log

CAPTIONS = [
    ("reels", "3 erros que fazem seu café coado ficar amargo (o segundo quase todo mundo comete) ☕"),
    ("carrossel", "Guia rápido: qual moagem usar em cada método. Salva pra consultar depois!"),
    ("imagem", "Nosso novo blend chegou: notas de chocolate e caramelo. Já provou?"),
    ("reels", "Um dia na torra: do grão verde ao pacote em 30 segundos"),
    ("carrossel", "Café especial x café tradicional: o que muda de verdade?"),
    ("imagem", "Bom dia! Qual é o seu ritual de café de domingo?"),
    ("reels", "Respondendo: dá pra fazer café bom sem equipamento caro? Dá sim."),
    ("carrossel", "5 cafés para presentear no fim de ano (e quanto custa cada um)"),
    ("imagem", "Promoção relâmpago: frete grátis até domingo"),
    ("reels", "POV: você descobre que guardava o café do jeito errado"),
    ("carrossel", "Depoimentos de quem trocou o café de mercado pelo nosso"),
    ("imagem", "Conheça a fazenda parceira em Minas que produz nosso grão"),
]


def create_demo_client(db: Session) -> m.Client:
    rnd = random.Random(42)
    c = m.Client(
        name="[DEMONSTRAÇÃO] Café Aurora", brand="Café Aurora (exemplo fictício)", is_demo=True,
        instagram_handle="", segment="Cafés especiais — e-commerce e loja física",
        business_description="EXEMPLO FICTÍCIO para conhecer a plataforma. Torrefação artesanal que vende cafés especiais online e em uma loja de bairro.",
        marketing_goals="Aumentar vendas no e-commerce e ser referência local em café especial.",
        target_audience="Adultos 25–45 que estão começando a se interessar por café especial.",
        tone_of_voice="Próxima, didática, sem pedantismo.", positioning="O café especial descomplicado.",
        products="Cafés em grão e moídos, kits de presente, métodos de preparo.",
        differentials="Torra semanal, rastreabilidade da fazenda, atendimento consultivo.",
        production_capacity="Dona grava vídeos 2x por semana; designer freelancer para 3 artes/semana.",
        status="novo", ai_inferred={},
    )
    db.add(c)
    db.flush()
    base = datetime.utcnow() - timedelta(days=60)
    for i, (fmt, cap) in enumerate(CAPTIONS):
        p = m.Post(client_id=c.id, format=fmt, caption=f"[EXEMPLO] {cap}", source="demo",
                   published_at=base + timedelta(days=i * 5, hours=rnd.choice([9, 12, 18, 20])))
        mult = {"reels": 3.2, "carrossel": 1.6, "imagem": 1.0}[fmt]
        reach = int(rnd.uniform(800, 1800) * mult)
        mets = {}
        for k, v in {"reach": reach, "views": int(reach * rnd.uniform(1.1, 1.6)) if fmt == "reels" else None,
                     "likes": int(reach * rnd.uniform(.04, .09)), "comments": int(reach * rnd.uniform(.003, .015)),
                     "shares": int(reach * rnd.uniform(.002, .02)), "saves": int(reach * rnd.uniform(.004, .05) * (2 if fmt == "carrossel" else 1)),
                     "profile_visits": int(reach * rnd.uniform(.01, .03))}.items():
            if v is not None:
                mets = mt.set_metric(mets, k, v, "DEMONSTRAÇÃO (dados fictícios)")
        p.metrics = mets
        db.add(p)
    db.add(m.ProfileSnapshot(client_id=c.id, source="manual_account",
                             data={"followers": "4800", "origem": "DEMONSTRAÇÃO (dado fictício)"}))
    log(db, "Cliente de demonstração criado (dados fictícios)", c.id)
    db.commit()
    return c
