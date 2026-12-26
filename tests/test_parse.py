import json
from datetime import date
from pathlib import Path

import pytest

from pihps.parse import grid_to_rows, parse_price

FIXTURES = Path(__file__).parent / "fixtures"


# desimal: dulu terbaca 100x lipat ('16,450.50' -> 1.645.050)
DECIMALS = [
    ("16,450.50", 16451),
    ("16,450.4", 16450),
    ("16450.5", 16451),
    ("16.450,50", 16451),
    ("1,250,000", 1250000),
    ("16.450", 16450),
    ("0", None),
    (" 16,450 ", 16450),
    (16450.5, 16451),
]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("16,450", 16450),
        ("149,600", 149600),
        ("-", None),
        ("", None),
        (None, None),
        (12500, 12500),
        *DECIMALS,
    ],
)
def test_parse_price(raw, expected):
    assert parse_price(raw) == expected


def test_parse_price_rejects_garbage():
    for bad in ("n/a", "16,45,0", "1,6450", "16.450,5 kg", "-16,450"):
        with pytest.raises(ValueError):
            parse_price(bad)


def test_grid_to_rows_nasional():
    payload = json.loads((FIXTURES / "grid_daerah_nasional.json").read_text())
    rows = grid_to_rows(payload)

    # 31 baris (10 kategori + 21 komoditas) x 5 hari kerja
    assert len(rows) == 31 * 5
    assert {r.tanggal for r in rows} == {date(2026, 10, d) for d in range(26, 31)}

    beras = [r for r in rows if r.nama_komoditas == "Beras Kualitas Medium I"]
    assert beras[0].level == 2
    assert beras[0].harga == 16700
    # nama dengan spasi berlebih di sumber dinormalisasi
    assert any(r.nama_komoditas == "Cabai Merah Keriting" for r in rows)


def test_grid_to_rows_empty():
    assert grid_to_rows({"data": [{}]}) == []
    assert grid_to_rows({"data": []}) == []
