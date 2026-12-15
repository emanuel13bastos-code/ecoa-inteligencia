"""Importação de relatórios de desempenho (CSV/XLSX) — sem IA, leitura direta das colunas."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path

from ..services.metrics import normalize_name

ID_COLS = {"link", "permalink", "url", "link permanente", "post", "publicação", "publicacao", "id", "identificador"}
DATE_COLS = {"data", "date", "data de publicação", "data de publicacao", "horário de publicação", "publish time", "timestamp"}
FORMAT_COLS = {"formato", "tipo", "tipo de post", "post type", "media_type", "format"}
CAPTION_COLS = {"legenda", "descrição", "descricao", "caption", "description"}


def _rows(path: Path) -> list[dict]:
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        header = [str(h or "").strip() for h in next(it)]
        return [dict(zip(header, r)) for r in it if any(c not in (None, "") for c in r)]
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t") if text else csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def _parse_date(v) -> datetime | None:
    if isinstance(v, datetime):
        return v
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%m/%d/%Y %H:%M"):
        try:
            return datetime.strptime(s[:len(fmt) + 2].strip(), fmt)
        except ValueError:
            continue
    return None


def parse_tabular(path: Path) -> dict:
    rows = _rows(path)
    posts, unknown = [], set()
    for r in rows:
        item = {"id": "", "date": None, "format": None, "caption": "", "metrics": {}}
        for k, v in r.items():
            key = str(k or "").strip().lower()
            if key in ID_COLS:
                item["id"] = str(v or "").strip()
            elif key in DATE_COLS:
                item["date"] = _parse_date(v)
            elif key in FORMAT_COLS:
                item["format"] = str(v or "").strip().lower()
            elif key in CAPTION_COLS:
                item["caption"] = str(v or "")
            else:
                n = normalize_name(key)
                if n and v not in (None, ""):
                    item["metrics"][n] = v
                elif key:
                    unknown.add(k)
        if item["id"] or item["metrics"]:
            posts.append(item)
    return {"posts": posts, "ignored_columns": sorted(unknown)}
