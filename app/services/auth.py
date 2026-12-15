from __future__ import annotations

import hashlib
import hmac
import os

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models as m


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 310_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, dk = stored.split("$")
    except ValueError:
        return False
    test = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 310_000)
    return hmac.compare_digest(test.hex(), dk)


def current_user(request: Request, db: Session) -> m.User | None:
    uid = request.session.get("uid")
    return db.get(m.User, uid) if uid else None


def has_users(db: Session) -> bool:
    return db.scalar(select(m.User.id).limit(1)) is not None
