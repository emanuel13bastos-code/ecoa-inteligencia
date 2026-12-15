from __future__ import annotations

from sqlalchemy.orm import Session

from .. import models as m


def log(db: Session, action: str, client_id: int | None = None, actor: str = "social_media", **detail) -> None:
    db.add(m.Activity(client_id=client_id, action=action, actor=actor, detail=detail))
