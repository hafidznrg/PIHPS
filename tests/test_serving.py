import json
from datetime import date

import duckdb
import pytest
from raw_factory import build_demo_raw

from pihps.serving import (
    SIZE_BUDGET,
    ContractError,
    columnar,
    encode,
    export,
    file_name,
    load_schemas,
    validate,
)
from pihps.transform import dbt_build

END = date(2026, 10, 30)


@pytest.fixture(scope="module")
def serving(tmp_path_factory):
    """Raw demo sintetis (Jan 2025 - Okt 2026, 6 provinsi, 4 jenis pasar) -> dbt -> serving."""
    root = tmp_path_factory.mktemp("demo")
    build_demo_raw(root / "raw", start=date(2025, 1, 1), end=END)
    res = dbt_build(root / "raw", root / "out", root / "pihps.duckdb")
    assert res.success, res.errors
    manifest = export(root / "pihps.duckdb", root / "out", generated_at="2026-10-30T10:00:00+00:00")
    return root / "out/serving", manifest


def load(root, path):
    return json.loads((root / path).read_text())


# ---------------------------------------------------------------- util murni
def test_columnar_aligns_series_on_shared_axis():
    rows = [
        {"tanggal": "2026-10-02", "komoditas_id": "com_1", "harga": 2},
        {"tanggal": "2026-10-01", "komoditas_id": "com_1", "harga": 1},
        {"tanggal": "2026-10-02", "komoditas_id": "com_2", "harga": 5},
    ]
    assert columnar(rows, time_key="tanggal", series_key="komoditas_id") == {
        "tanggal": ["2026-10-01", "2026-10-02"],
        "harga": {"com_1": [1, 2], "com_2": [None, 5]},
    }


@pytest.mark.parametrize("bad", ["", "../meta", "prov 1", "a/b"])
def test_file_name_rejects_unsafe(bad):
    with pytest.raises(ValueError):
        file_name(bad)


# ------------------------------------------------------------------- kontrak
def test_export_writes_every_file_and_manifest(serving):
    root, manifest = serving
    paths = {f["path"] for f in manifest["files"]}
    meta = load(root, "meta.json")
    assert {f"wilayah/{w['kode']}.json" for w in meta["wilayah"]} <= paths
    assert {f"peta/{p['slug']}.json" for p in meta["jenis_pasar"]} <= paths
    assert {f"tren/{k['id']}.json" for k in meta["komoditas"]} <= paths
    assert (root / "_manifest.json").exists()
    for f in manifest["files"]:
        assert f["bytes"] <= SIZE_BUDGET[f["schema"]]


def test_meta_content(serving):
    root, _ = serving
    meta = load(root, "meta.json")
    assert meta["tanggal_acuan"] == "2026-10-30"
    assert meta["sumber"]["nama"] == "PIHPS Nasional – Bank Indonesia"
    assert [p["slug"] for p in meta["jenis_pasar"]] == [
        "pasar_tradisional",
        "pasar_modern",
        "pedagang_besar",
        "produsen",
    ]
    assert len(meta["kategori"]) == 10 and len(meta["komoditas"]) == 31
    beras = next(k for k in meta["kategori"] if k["id"] == "cat_1")
    assert beras["komoditas"] == [f"com_{i}" for i in range(1, 7)]
    assert meta["wilayah"][0]["kode"] == "nasional"
    bandung = next(w for w in meta["wilayah"] if w["kode"] == "kab-27")
    assert bandung["kode_bps"] == "3273" and bandung["nama_provinsi"] == "Jawa Barat"
    assert meta["statistik"]["sel_outlier"] == 1  # salah digit yang disisipkan demo


def test_wilayah_terkini_and_series(serving):
    root, _ = serving
    doc = load(root, "wilayah/prov-12.json")
    assert doc["wilayah"]["kode_bps"] == "32"
    trad = next(p for p in doc["pasar"] if p["jenis_pasar_id"] == 1)
    beras = next(t for t in trad["terkini"] if t["komoditas_id"] == "com_3")
    assert beras["tanggal"] == "2026-10-30" and beras["is_aktif"]
    expected = round(100 * (beras["harga"] - beras["harga_7h"]) / beras["harga_7h"], 2)
    assert beras["perubahan_pct_7h"] == pytest.approx(expected)
    assert beras["arah_7h"] in {"naik", "turun", "tetap"}
    # seri harian: sumbu bersama, panjang semua seri sama, hanya hari kerja, <= 90 hari
    harian = trad["harian"]
    n = len(harian["tanggal"])
    assert 55 <= n <= 66
    assert all(len(v) == n for v in harian["harga"].values())
    assert all(date.fromisoformat(t).isoweekday() <= 5 for t in harian["tanggal"])
    # outlier (salah digit x10, ±40 hari sebelum acuan) tidak masuk seri serving
    seri = [v for v in harian["harga"]["com_3"] if v is not None]
    assert max(seri) < 3 * min(seri)
    assert trad["bulanan"]["bulan"][0] == "2025-01"


def test_lagging_region_compared_with_national_on_same_date(serving):
    """Wilayah yang tertinggal sehari tetap punya pembanding: nasional pada tanggal itu."""
    root, _ = serving

    def trad(kode):
        doc = load(root, f"wilayah/{kode}.json")
        return next(p for p in doc["pasar"] if p["jenis_pasar_id"] == 1)

    nas = trad("nasional")["harian"]
    i = nas["tanggal"].index("2026-10-29")
    rows = trad("prov-13")["terkini"]
    assert rows
    for t in rows:
        assert t["tanggal"] == "2026-10-29" and t["is_aktif"]
        n = nas["harga"][t["komoditas_id"]][i]
        assert t["selisih_pct_nasional"] == pytest.approx(100 * (t["harga"] - n) / n, abs=0.01)


@pytest.fixture(scope="module")
def serving_parsial(tmp_path_factory):
    """Pasar tradisional: 29-30 Okt baru 2 dari 6 provinsi melapor (seperti 24-25 Des 2026).
    Pasar modern: cakupan menetap 2 dari 6 provinsi sejak 14 Sep."""
    root = tmp_path_factory.mktemp("parsial")
    lagging = {(p, 1): date(2026, 10, 29) for p in ("12", "13", "14", "16")}
    lagging |= {(p, 2): date(2026, 9, 14) for p in ("12", "13", "14", "16")}
    build_demo_raw(root / "raw", start=date(2025, 9, 1), end=END, lagging=lagging)
    res = dbt_build(root / "raw", root / "out", root / "pihps.duckdb")
    assert res.success, res.errors
    export(root / "pihps.duckdb", root / "out")
    return root / "out/serving"


def _pasar(root, kode, jenis_pasar_id):
    doc = load(root, f"wilayah/{kode}.json")
    return next(p for p in doc["pasar"] if p["jenis_pasar_id"] == jenis_pasar_id)


def test_partial_national_dates_are_held_back(serving_parsial):
    root = serving_parsial
    meta = load(root, "meta.json")
    assert meta["tanggal_acuan"] == "2026-10-28"
    assert next(c for c in meta["cakupan_nasional"] if c["jenis_pasar_id"] == 1) == {
        "jenis_pasar_id": 1,
        "tanggal": "2026-10-28",
        "n_provinsi": 6,
        "tanggal_terbaru": "2026-10-30",
        "n_provinsi_terbaru": 2,
    }
    nas = _pasar(root, "nasional", 1)
    assert {t["tanggal"] for t in nas["terkini"]} == {"2026-10-28"}
    assert nas["harian"]["tanggal"][-1] == "2026-10-28"
    # provinsi yang sudah melapor tetap tampil terbaru, dibanding nasional terakhir yang layak
    for t in _pasar(root, "prov-33", 1)["terkini"]:
        assert t["tanggal"] == "2026-10-30"
        n = nas["harian"]["harga"][t["komoditas_id"]][-1]
        assert t["selisih_pct_nasional"] == pytest.approx(100 * (t["harga"] - n) / n, abs=0.01)


def test_lasting_coverage_change_is_accepted_but_not_compared(serving_parsial):
    """Cakupan baru yang menetap dipakai lagi, tanpa pembanding dari cakupan lama."""
    for t in _pasar(serving_parsial, "nasional", 2)["terkini"]:
        assert t["tanggal"] == "2026-10-30"
        assert t["harga_7h"] is not None and t["harga_30h"] is not None  # sama-sama 2 provinsi
        assert t["harga_1th"] is None and t["perubahan_pct_1th"] is None  # dulu 6 provinsi


def test_national_price_containing_regional_typo_is_held_back(tmp_path):
    """Kasus nyata 30 Des 2026, beras super I: Kab. Nunukan 58.050 (biasanya 17.300) mengangkat
    provinsinya ke 31.750 dan nasional ke 18.700 (+2,5%, padahal +-0,4%)."""
    nama = "Beras Kualitas Super I"
    build_demo_raw(
        tmp_path / "raw",
        start=date(2026, 9, 1),
        end=END,
        tetap={
            ("kab-27", nama): (17_300, {END: 58_050}),
            ("prov-12", nama): (18_100, {END: 31_750}),
            ("nasional", nama): (18_250, {date(2026, 10, 29): 18_300, END: 18_700}),
        },
    )
    res = dbt_build(tmp_path / "raw", tmp_path / "out", tmp_path / "pihps.duckdb")
    assert res.success, res.errors
    export(tmp_path / "pihps.duckdb", tmp_path / "out")

    con = duckdb.connect(str(tmp_path / "pihps.duckdb"))
    fakta = con.execute(
        """select kode_wilayah, harga, alasan_outlier from fct_harga_harian
           where komoditas_id = 'com_5' and jenis_pasar_id = 1 and tanggal = ?
             and kode_wilayah in ('kab-27', 'prov-12', 'nasional') order by 1""",
        [END],
    ).fetchall()
    con.close()
    # angka BI di marts tetap apa adanya; nasional sendiri tidak ditandai
    assert fakta == [
        ("kab-27", 58_050, "menyimpang"),
        ("nasional", 18_700, None),
        ("prov-12", 31_750, "terbawa"),
    ]

    root = tmp_path / "out/serving"
    nas = _pasar(root, "nasional", 1)
    terkini = {t["komoditas_id"]: t for t in nas["terkini"]}
    beras = terkini["com_5"]
    assert (beras["tanggal"], beras["harga"], beras["harga_7h"]) == ("2026-10-29", 18_300, 18_250)
    assert beras["perubahan_pct_7h"] == pytest.approx(0.27)
    assert nas["harian"]["harga"]["com_5"][-1] is None
    # bahan lain tidak ikut mundur
    assert terkini["com_3"]["tanggal"] == load(root, "meta.json")["tanggal_acuan"] == "2026-10-30"


def test_peta_and_tren(serving):
    root, _ = serving
    peta = load(root, "peta/pasar_tradisional.json")
    rows = peta["komoditas"]["com_13"]
    # id PIHPS 12,13,14,16,26,33 = Jabar, DKI, Jateng, Jatim, Sulsel, Papua
    assert {r["kode_bps"] for r in rows} == {"32", "31", "33", "35", "73", "94"}
    tren = load(root, "tren/com_13.json")
    assert set(tren["mingguan"]["harga"]) == {"1", "2", "3", "4"}
    assert {r["jenis_pasar_id"] for r in tren["nasional_terkini"]} == {1, 2, 3, 4}
    hargas = [r["harga"] for r in tren["provinsi_terkini"]]
    assert hargas == sorted(hargas) and len(hargas) == 6


def test_validate_rejects_schema_violation_and_oversize(serving):
    root, _ = serving
    schemas = load_schemas()
    meta = load(root, "meta.json")
    meta["tanggal_acuan"] = "30/10/2026"
    big = load(root, "tren/com_1.json")
    big["provinsi_terkini"] = big["provinsi_terkini"] * 2000
    with pytest.raises(ContractError) as exc:
        validate({"meta.json": encode(meta), "tren/com_1.json": encode(big)}, schemas)
    msg = str(exc.value)
    assert "meta.json: tanggal_acuan" in msg
    assert "tren/com_1.json" in msg and "> batas" in msg
