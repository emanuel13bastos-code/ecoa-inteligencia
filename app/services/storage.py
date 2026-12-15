"""Armazenamento de arquivos separado por cliente (storage/files/clients/<id>/...)."""
from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from ..config import settings


def client_dir(client_id: int, sub: str = "") -> Path:
    d = settings.storage_dir / "clients" / str(int(client_id)) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "arquivo")[-120:]
    return name or "arquivo"


async def save_upload(client_id: int, up: UploadFile, sub: str) -> tuple[Path, int, str]:
    dest = client_dir(client_id, sub) / f"{uuid.uuid4().hex[:10]}_{_safe(up.filename or '')}"
    limit = settings.max_upload_mb * 1024 * 1024
    size = 0
    with dest.open("wb") as f:
        while chunk := await up.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                f.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"Arquivo maior que {settings.max_upload_mb} MB")
            f.write(chunk)
    mime = up.content_type or mimetypes.guess_type(dest.name)[0] or "application/octet-stream"
    return dest, size, mime


def resolve(client_id: int, path: str) -> Path:
    """Garante que o caminho pedido pertence à pasta do cliente."""
    p = Path(path).resolve()
    base = (settings.storage_dir / "clients" / str(int(client_id))).resolve()
    if base not in p.parents:
        raise HTTPException(403, "Arquivo fora do ambiente do cliente")
    return p
