"""Integração oficial e documentada: Instagram Graph API — Business Discovery.

Permite ler dados PÚBLICOS de contas Business/Creator usando o token da SUA
própria conta profissional. O cliente não precisa conectar nada.
Docs: https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/business_discovery

Limitações (informadas na interface): não funciona para contas pessoais;
não retorna alcance, salvamentos, retenção etc. (esses são Insights privados).
"""
from __future__ import annotations

import re
from datetime import datetime

import httpx

from ..config import settings

MEDIA_FIELDS = "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink,media_url,thumbnail_url"


class InstagramUnavailable(RuntimeError):
    pass


def normalize_handle(value: str) -> str:
    v = (value or "").strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", v)
    if m:
        v = m.group(1)
    return v.lstrip("@").strip("/").lower()


def profile_url(handle: str) -> str:
    return f"https://www.instagram.com/{normalize_handle(handle)}/" if handle else ""


def media_format(item: dict) -> str:
    t, p = item.get("media_type"), item.get("media_product_type")
    if p == "REELS" or (t == "VIDEO" and p != "FEED"):
        return "reels"
    if t == "CAROUSEL_ALBUM":
        return "carrossel"
    if t == "VIDEO":
        return "video"
    return "imagem"


def business_discovery(handle: str, limit: int = 50) -> dict:
    if not settings.instagram_enabled:
        raise InstagramUnavailable("Instagram Graph API não configurada (IG_GRAPH_TOKEN / IG_BUSINESS_ACCOUNT_ID).")
    h = normalize_handle(handle)
    fields = (f"business_discovery.username({h})"
              f"{{username,name,biography,website,followers_count,follows_count,media_count,profile_picture_url,"
              f"media.limit({min(limit, 100)}){{{MEDIA_FIELDS}}}}}")
    url = f"https://graph.facebook.com/{settings.ig_version}/{settings.ig_business_id}"
    r = httpx.get(url, params={"fields": fields, "access_token": settings.ig_token}, timeout=60)
    data = r.json()
    if r.status_code != 200 or "error" in data:
        msg = data.get("error", {}).get("message", r.text[:200])
        raise InstagramUnavailable(
            f"O Instagram não retornou dados públicos para @{h}: {msg}. "
            "Isso acontece com contas pessoais ou privadas — use upload de prints, links ou relatórios.")
    bd = data["business_discovery"]
    media = bd.pop("media", {}).get("data", [])
    for it in media:
        it["format"] = media_format(it)
        if it.get("timestamp"):
            it["published_at"] = datetime.strptime(it["timestamp"][:19], "%Y-%m-%dT%H:%M:%S").isoformat()
    bd["media"] = media
    return bd
