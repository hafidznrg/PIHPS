"""Parser respons PIHPS: format lebar (kolom per tanggal) -> baris panjang."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

_DATE_KEY = re.compile(r"^\d{2}/\d{2}/\d{4}$")
# Ribuan boleh dipisah koma atau titik (3 digit per kelompok); 1-2 digit di belakang pemisah
# yang lain = desimal. '16,450' = 16450; '16,450.50' dan '16450.5' = desimal, bukan 1.645.050.
_THOUSANDS = re.compile(r"\d+|\d{1,3}(,\d{3})+|\d{1,3}(\.\d{3})+")
_DECIMAL_DOT = re.compile(r"(\d+|\d{1,3}(,\d{3})+)\.\d{1,2}")
_DECIMAL_COMMA = re.compile(r"(\d+|\d{1,3}(\.\d{3})+),\d{1,2}")
_MISSING = {"", "-", "0", None}


@dataclass(frozen=True)
class PriceRow:
    tanggal: date
    nama_komoditas: str
    level: int  # 1 = kategori (agregat), 2 = komoditas
    harga: int | None


def parse_price(value: Any) -> int | None:
    """'16,450' -> 16450; '16,450.50' -> 16451; '-' / '' / None -> None."""
    if value in _MISSING:
        return None
    if isinstance(value, int | float):
        return _round(str(value)) or None
    text = str(value).strip()
    if text in _MISSING:
        return None
    if _THOUSANDS.fullmatch(text):
        return int(text.replace(",", "").replace(".", "")) or None
    if _DECIMAL_DOT.fullmatch(text):
        return _round(text.replace(",", "")) or None
    if _DECIMAL_COMMA.fullmatch(text):
        return _round(text.replace(".", "").replace(",", ".")) or None
    raise ValueError(f"Format harga tak dikenal: {value!r}")


def is_missing(value: Any) -> bool:
    """True untuk penanda kosong PIHPS ('-', '', '0', None)."""
    return value in _MISSING or str(value).strip() in _MISSING


def _round(text: str) -> int:
    return int(Decimal(text).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def date_columns(record: dict[str, Any]) -> list[str]:
    return [k for k in record if _DATE_KEY.match(k)]


def grid_to_rows(payload: dict[str, Any]) -> list[PriceRow]:
    rows: list[PriceRow] = []
    for rec in payload.get("data", []):
        if not rec:  # respons kosong berbentuk [{}]
            continue
        name = str(rec["name"]).strip()
        level = int(rec.get("level", 2))
        for key in date_columns(rec):
            tanggal = datetime.strptime(key, "%d/%m/%Y").date()
            rows.append(PriceRow(tanggal, name, level, parse_price(rec[key])))
    return rows
