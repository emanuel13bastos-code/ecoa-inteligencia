"""Modelo de dados.

Regra de isolamento: toda entidade de negócio carrega `client_id` e é sempre
consultada através de `services.scope` (nunca por id solto), para que dados,
estratégias e memória de um cliente jamais se misturem com os de outro.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.utcnow()


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))  # nome do cliente (pessoa/contato)
    brand: Mapped[str] = mapped_column(String(200), default="")
    instagram_handle: Mapped[str] = mapped_column(String(120), default="")
    instagram_url: Mapped[str] = mapped_column(String(400), default="")
    segment: Mapped[str] = mapped_column(String(200), default="")
    business_description: Mapped[str] = mapped_column(Text, default="")
    marketing_goals: Mapped[str] = mapped_column(Text, default="")
    target_audience: Mapped[str] = mapped_column(Text, default="")
    tone_of_voice: Mapped[str] = mapped_column(Text, default="")
    positioning: Mapped[str] = mapped_column(Text, default="")
    products: Mapped[str] = mapped_column(Text, default="")
    differentials: Mapped[str] = mapped_column(Text, default="")
    strategic_notes: Mapped[str] = mapped_column(Text, default="")
    production_capacity: Mapped[str] = mapped_column(Text, default="")
    # Campos que a IA inferiu (nome do campo -> {valor, fonte, confiança}); nunca sobrescreve o que eu digitei.
    ai_inferred: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(40), default="novo")  # novo | em_analise | ativo | pausado
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    profile_snapshots: Mapped[list["ProfileSnapshot"]] = relationship(back_populates="client", cascade="all, delete-orphan")


class ProfileSnapshot(Base):
    """Fotografia dos dados públicos do perfil num momento, com origem declarada."""
    __tablename__ = "profile_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(60))  # instagram_graph | web_research | manual
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    client: Mapped[Client] = relationship(back_populates="profile_snapshots")


class Asset(Base):
    """Qualquer material enviado: print, vídeo, relatório, referência, anexo de produção."""
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))  # screenshot | video | report | reference | image | document
    filename: Mapped[str] = mapped_column(String(300))
    path: Mapped[str] = mapped_column(String(600))
    mime: Mapped[str] = mapped_column(String(120), default="")
    size: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text, default="")
    post_id: Mapped[Optional[int]] = mapped_column(ForeignKey("posts.id", ondelete="SET NULL"), nullable=True)
    content_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("content_items.id", ondelete="SET NULL"), nullable=True)
    extracted: Mapped[dict] = mapped_column(JSON, default=dict)  # transcrição, frames, texto extraído, análise
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Post(Base):
    """Publicação existente do perfil (do cliente ou de concorrente)."""
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    competitor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("competitors.id", ondelete="CASCADE"), nullable=True)
    external_id: Mapped[str] = mapped_column(String(120), default="")
    permalink: Mapped[str] = mapped_column(String(500), default="")
    media_url: Mapped[str] = mapped_column(String(1000), default="")
    format: Mapped[str] = mapped_column(String(40), default="desconhecido")  # reels | carrossel | imagem | video | story
    caption: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    duration_s: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(60), default="manual")  # instagram_graph | link | upload | manual | report
    # métricas: {nome: {"value": n, "origin": "public|private", "source": "...", "at": iso}}
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis_inputs: Mapped[list] = mapped_column(JSON, default=list)  # o que foi efetivamente analisado
    content_item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("content_items.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Competitor(Base):
    __tablename__ = "competitors"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    handle: Mapped[str] = mapped_column(String(120), default="")
    url: Mapped[str] = mapped_column(String(400), default="")
    kind: Mapped[str] = mapped_column(String(40), default="concorrente")  # concorrente | referência
    notes: Mapped[str] = mapped_column(Text, default="")
    suggested_by_ai: Mapped[bool] = mapped_column(Boolean, default=False)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Trend(Base):
    __tablename__ = "trends"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    identified_at: Mapped[date] = mapped_column(Date, default=date.today)
    sources: Mapped[list] = mapped_column(JSON, default=list)  # [{"url","title","verified"}]
    segment: Mapped[str] = mapped_column(String(200), default="")
    why_now: Mapped[str] = mapped_column(Text, default="")
    potential: Mapped[str] = mapped_column(Text, default="")
    adaptation_idea: Mapped[str] = mapped_column(Text, default="")
    recommended_format: Mapped[str] = mapped_column(String(80), default="")
    script_suggestion: Mapped[str] = mapped_column(Text, default="")
    relevance: Mapped[int] = mapped_column(Integer, default=0)  # 0-100 para este cliente
    certainty: Mapped[str] = mapped_column(String(30), default="hipotese")  # confirmada | emergente | hipotese
    kind: Mapped[str] = mapped_column(String(40), default="assunto")  # assunto | trend_video | formato | data | sazonal | comportamento
    event_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Diagnosis(Base):
    __tablename__ = "diagnoses"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    data_inventory: Mapped[dict] = mapped_column(JSON, default=dict)  # o que foi analisado, origem, confiança
    confidence: Mapped[str] = mapped_column(String(20), default="baixa")
    validated_by_strategist: Mapped[bool] = mapped_column(Boolean, default=False)
    validation_notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Plan(Base):
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    strategy: Mapped[dict] = mapped_column(JSON, default=dict)  # cadência decidida pela IA + justificativas
    status: Mapped[str] = mapped_column(String(30), default="rascunho")  # gerando | rascunho | aprovado | em_execucao | concluido
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    items: Mapped[list["ContentItem"]] = relationship(back_populates="plan", cascade="all, delete-orphan",
                                                      order_by="ContentItem.scheduled_date")


PRODUCTION_STATUSES = [
    ("planejado", "Planejado"),
    ("roteirizado", "Roteirizado"),
    ("aguardando_gravacao", "Aguardando gravação"),
    ("editado", "Editado"),
    ("aprovado", "Aprovado"),
    ("publicado", "Publicado"),
]

PILLARS = ["Autoridade", "Educação", "Entretenimento", "Relacionamento", "Conversão",
           "Prova social", "Posicionamento", "Tendências"]

FORMATS = ["reels", "carrossel", "card", "stories"]


class ContentItem(Base):
    __tablename__ = "content_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    scheduled_date: Mapped[date] = mapped_column(Date)
    scheduled_time: Mapped[str] = mapped_column(String(10), default="")
    format: Mapped[str] = mapped_column(String(30))
    theme: Mapped[str] = mapped_column(String(300))
    pillar: Mapped[str] = mapped_column(String(60))
    objective: Mapped[str] = mapped_column(Text, default="")
    justification: Mapped[str] = mapped_column(Text, default="")
    reference: Mapped[str] = mapped_column(Text, default="")
    trend_id: Mapped[Optional[int]] = mapped_column(ForeignKey("trends.id", ondelete="SET NULL"), nullable=True)
    creative_concept: Mapped[dict] = mapped_column(JSON, default=dict)
    content: Mapped[dict] = mapped_column(JSON, default=dict)  # roteiro / card / carrossel atual
    status: Mapped[str] = mapped_column(String(40), default="planejado")
    locked: Mapped[bool] = mapped_column(Boolean, default=False)  # decisão minha: IA não altera
    recording_notes: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    plan: Mapped[Plan] = relationship(back_populates="items")
    versions: Mapped[list["ContentVersion"]] = relationship(back_populates="item", cascade="all, delete-orphan",
                                                           order_by="ContentVersion.version.desc()")
    notes: Mapped[list["Note"]] = relationship(cascade="all, delete-orphan", order_by="Note.created_at.desc()")


class ContentVersion(Base):
    __tablename__ = "content_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("content_items.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(60), default="ia")  # ia | social_media
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    item: Mapped[ContentItem] = relationship(back_populates="versions")


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("content_items.id", ondelete="CASCADE"), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class StrategicMemory(Base):
    """Memória estratégica individual do cliente: testes, resultados, decisões e aprendizados."""
    __tablename__ = "strategic_memory"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # teste | resultado | decisao | aprendizado | preferencia
    text: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(60), default="ia")  # ia | social_media
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AgentRun(Base):
    """Histórico de execuções dos agentes (auditoria + status para a interface)."""
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=True)
    pipeline: Mapped[str] = mapped_column(String(60))
    agent: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(20), default="na_fila")  # na_fila | executando | concluido | erro
    step: Mapped[str] = mapped_column(String(300), default="")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Activity(Base):
    __tablename__ = "activities"
    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[Optional[int]] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=True)
    actor: Mapped[str] = mapped_column(String(60), default="social_media")
    action: Mapped[str] = mapped_column(String(300))
    detail: Mapped[Any] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
