"""Isolamento entre clientes: todo acesso a objeto de cliente passa por aqui."""
from __future__ import annotations

from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m

T = TypeVar("T")


def get_client(db: Session, client_id: int) -> m.Client:
    c = db.get(m.Client, client_id)
    if not c:
        raise HTTPException(404, "Cliente não encontrado")
    return c


def owned(db: Session, model: type[T], obj_id: int, client_id: int) -> T:
    """Busca um objeto garantindo que pertence ao cliente informado."""
    obj = db.scalar(select(model).where(model.id == obj_id, model.client_id == client_id))  # type: ignore[attr-defined]
    if obj is None:
        raise HTTPException(404, "Item não encontrado para este cliente")
    return obj


def for_client(model, client_id: int):
    return select(model).where(model.client_id == client_id)
