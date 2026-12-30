import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest
from raw_factory import build_raw, write_run

from pihps import transform
from pihps.serving import InconsistentPublish, download, export
from pihps.transform import (
    BUILD_INFO_KEY,
    MANIFEST_PREFIX,
    PUBLISH_INDEX_KEY,
    BuildResult,
    dbt_build,
    format_report,
    profile_outputs,
    publish,
    sync_raw,
    wanted_files,
)


# --------------------------------------------------------------- store tiruan
class DirStore:
    """RemoteStore tiruan di atas direktori lokal (key = path relatif)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.downloads: list[str] = []
        self.uploads: list[str] = []
        self.deleted: list[str] = []

    def list_objects(self, prefix: str) -> list[dict[str, Any]]:
        return [
            {"Key": p.relative_to(self.root).as_posix(), "Size": p.stat().st_size}
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and p.relative_to(self.root).as_posix().startswith(prefix)
        ]

    def download_file(self, key: str, path: str) -> None:
        self.downloads.append(key)
        shutil.copyfile(self.root / key, path)

    def upload_file(self, key: str, path: str, *, content_type: str) -> None:
        self.uploads.append(key)
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)

    def delete_keys(self, keys: list[str]) -> None:
        self.deleted.extend(keys)
        for k in keys:
            (self.root / k).unlink()


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Raw tiruan -> dbt build penuh, sekali untuk semua tes di modul ini."""
    root = tmp_path_factory.mktemp("lake")
    build_raw(root)
    res = dbt_build(root, root / "out", root / "pihps.duckdb")
    if res.success:
        export(root / "pihps.duckdb", root / "out")
    return root, res


def query(root: Path, sql: str) -> list[tuple]:
    con = duckdb.connect()
    try:
        return con.execute(sql.replace("$OUT", str(root / "out"))).fetchall()
    finally:
        con.close()


STG = "read_parquet('$OUT/staging/stg_pihps__harga/**/*.parquet', hive_partitioning = true)"
FCT = "read_parquet('$OUT/marts/fct_harga_harian/**/*.parquet', hive_partitioning = true)"


# --------------------------------------------------------------------- unit
def test_wanted_files_skips_failed_and_empty_grid():
    manifest = {
        "files": [
            {"path": "a", "endpoint": "GetGridDataDaerah", "ok": True, "records": 31},
            {"path": "b", "endpoint": "GetGridDataDaerah", "ok": True, "records": 0},
            {"path": None, "endpoint": "GetGridDataDaerah", "ok": False, "records": None},
            {"path": "d", "endpoint": "GetGridDataKomoditas", "ok": True, "records": 0},
            {"path": "c", "endpoint": "GetRefRegency", "ok": True, "records": 0},
            {"path": "d", "endpoint": "GetRefProvince", "ok": False, "records": 34},
        ]
    }
    assert [f["path"] for f in wanted_files(manifest)] == ["a", "c"]


# ---------------------------------------------------------------- dbt build
def test_dbt_build_succeeds_and_writes_parquet(built):
    root, res = built
    assert res.success, res.errors
    assert not res.errors
    assert res.counts.get("pass", 0) > 30
    out = root / "out"
    assert (out / "staging/stg_pihps__harga/tahun=2026/bulan=10").is_dir()
    assert (out / "marts/fct_harga_harian/tahun=2026").is_dir()
    for dim in ("dim_wilayah", "dim_komoditas", "dim_pasar", "dim_tanggal"):
        assert (out / f"marts/{dim}.parquet").is_file()
    # Idul Fitri 2026 (Sabtu 21 Mar) libur; cuti bersama Senin 23 Mar bukan hari kerja
    assert query(
        root,
        f"""select tanggal, is_hari_libur, jenis_libur, is_hari_kerja
            from '{out}/marts/dim_tanggal.parquet'
            where tanggal in ('2026-03-23', '2026-03-25') order by 1""",
    ) == [
        (date(2026, 3, 23), True, "cuti_bersama", False),
        (date(2026, 3, 25), False, None, True),
    ]


def test_staging_dedup_latest_wins(built):
    root, _ = built
    rows = query(
        root,
        f"""select tanggal, harga, harga_raw, _run_id from {STG}
            where kode_wilayah = 'nasional' and jenis_pasar_id = 1 and komoditas_id = 'cat_1'
            order by tanggal""",
    )
    by_date = {r[0]: r for r in rows}
    assert len(rows) == 5  # 26-30 Okt, tanpa duplikat
    # 30 Okt: run lama '-' (NULL), run baru 16,600 -> versi terbaru menang
    assert by_date[date(2026, 10, 30)][1:] == (16600, "16,600", "20261101T150000")
    # 26 Okt hanya ada di run lama
    assert by_date[date(2026, 10, 26)][3] == "20261030T150000"


def test_staging_keeps_null_and_ignores_orphan_files(built):
    root, _ = built
    # pasar modern hanya di run lama -> '-' tetap ada sebagai NULL di staging
    assert query(
        root,
        f"""select harga, harga_raw from {STG} where kode_wilayah = 'nasional'
            and jenis_pasar_id = 2 and komoditas_id = 'cat_1' and tanggal = '2026-10-30'""",
    ) == [(None, "-")]
    # file yatim (tanpa manifest) berisi 99,999 tidak boleh terbaca
    assert query(root, f"select count(*) from {STG} where harga = 99999") == [(0,)]
    # kab/kota kosong ([{}]) tidak menghasilkan baris
    assert query(root, f"select count(*) from {STG} where kode_wilayah = 'kab-34'") == [(0,)]


def test_staging_unique_key_and_mappings(built):
    root, _ = built
    dup = query(
        root,
        f"""select count(*) from (select tanggal, jenis_pasar_id, kode_wilayah, komoditas_id
            from {STG} group by all having count(*) > 1)""",
    )
    assert dup == [(0,)]
    # DKI Jakarta: id PIHPS 13 -> BPS 31; Kota Bandung ikut kode provinsi Jawa Barat (32)
    assert query(
        root,
        f"""select distinct kode_wilayah, kode_bps_provinsi from {STG}
            where kode_wilayah in ('prov-13', 'kab-27') order by 1""",
    ) == [("kab-27", "32"), ("prov-13", "31")]
    assert query(
        root, f"select distinct kode_bps_kabkota from {STG} where kode_wilayah = 'kab-27'"
    ) == [("3273",)]
    # nama ber-spasi berlebih tetap terpetakan
    assert query(
        root, f"select distinct komoditas_id from {STG} where nama_komoditas like 'Cabai Merah K%'"
    ) == [("com_14",)]


def test_marts_dimensions(built):
    root, _ = built
    out = root / "out/marts"
    assert query(root, f"select count(*) from '{out}/dim_komoditas.parquet'") == [(31,)]
    assert query(
        root, f"select jenis_pasar_id, jenis_pasar from '{out}/dim_pasar.parquet' order by 1"
    ) == [(1, "pasar_tradisional"), (2, "pasar_modern"), (3, "pedagang_besar"), (4, "produsen")]
    wil = query(
        root,
        f"""select kode_wilayah, nama, nama_provinsi, kode_bps, valid_from, is_current
            from '{out}/dim_wilayah.parquet' where kode_wilayah in ('kab-27', 'prov-12')
            order by 1""",
    )
    assert wil == [
        ("kab-27", "Kota Bandung", "Jawa Barat", "3273", date(2017, 6, 1), True),
        ("prov-12", "Jawa Barat", "Jawa Barat", "32", date(2017, 6, 1), True),
    ]
    # setiap fakta tergabung ke versi dimensi wilayah
    assert query(root, f"select count(*) from {FCT} where wilayah_sk is null") == [(0,)]
    assert query(root, f"select count(*) from {FCT} where harga is null") == [(0,)]


def test_profile_and_report(built):
    root, res = built
    profile = profile_outputs(root / "pihps.duckdb")
    assert profile["staging"]["tanggal_akhir"] == date(2026, 10, 30)
    assert profile["revisi"]["sel_direvisi"] > 0
    assert profile["kalender_publikasi"] == [
        {
            "tahun": 2026,
            "hari_kerja": 5,
            "hari_kerja_tanpa_data": 0,
            "libur_ada_data": 0,
            "akhir_pekan_ada_data": 0,
        }
    ]
    report = format_report(None, res, profile, None)
    assert report.startswith("✅ PIHPS transform (sukses)")
    assert "fakta" in report


# ------------------------------------------------------------ tes kualitas
def _build_with(tmp_path: Path, overrides: dict[tuple[str, str], str]):
    write_run(
        tmp_path,
        "20261101T150000",
        date(2026, 11, 1),
        start=date(2026, 10, 26),
        end=date(2026, 10, 30),
        price_types=[1],
        levels=["nasional"],
        overrides=overrides,
    )
    return dbt_build(tmp_path, tmp_path / "out", tmp_path / "pihps.duckdb")


def test_long_running_typo_caught_by_absolute_max(tmp_path):
    # salah input berhari-hari (median jendela ikut tercemar) tetap tertangkap batas atas
    days = ["26/10/2026", "27/10/2026", "28/10/2026", "29/10/2026", "30/10/2026"]
    res = _build_with(tmp_path, {("Daging Sapi Kualitas 2", d): "12,000,000" for d in days})
    assert res.success, res.errors
    assert query(
        tmp_path, f"select count(*) from {FCT} where komoditas_id = 'com_9' and is_outlier"
    ) == [(5,)]


def test_unparseable_price_fails_build(tmp_path):
    res = _build_with(tmp_path, {("Beras", "27/10/2026"): "16.450,5 kg"})
    assert not res.success
    assert any("assert_harga_raw_terparse" in e["unique_id"] for e in res.errors)


def test_price_outlier_is_warning_only(tmp_path):
    res = _build_with(tmp_path, {("Beras", "28/10/2026"): "1,650,000"})
    assert res.success, res.errors
    # salah digit ditandai di fakta (tidak dibuang); sel lain di seri yang sama tidak
    flagged = query(
        tmp_path,
        f"""select tanggal, harga, harga_median_sekitar from {FCT}
            where is_outlier order by tanggal""",
    )
    assert flagged == [(date(2026, 10, 28), 1650000, 16450)]
    warned = {w["unique_id"].split(".")[0] for w in res.warnings}
    assert any("dalam_rentang_stg_pihps__harga_harga" in w for w in warned)
    assert any("assert_lonjakan_harga_harian" in w for w in warned)


def test_sql_and_python_parse_prices_alike(tmp_path):
    from test_parse import DECIMALS

    days = [date(2026, 10, d) for d in range(26, 31)]
    cases = [(raw, want) for raw, want in DECIMALS if isinstance(raw, str)]
    names = ["Beras Kualitas Bawah I", "Beras Kualitas Bawah II"]
    cells = [(n, d) for n in names for d in days][: len(cases)]
    overrides = {(n, f"{d:%d/%m/%Y}"): raw for (n, d), (raw, _) in zip(cells, cases, strict=True)}
    res = _build_with(tmp_path, overrides)
    assert not [e for e in res.errors if "terparse" in e["unique_id"]]
    con = duckdb.connect(str(tmp_path / "pihps.duckdb"))
    got = {
        (n, d): h
        for n, d, h in con.execute(
            "select nama_komoditas, tanggal, harga from stg_pihps__harga_raw"
        ).fetchall()
    }
    assert [got[c] for c in cells] == [want for _, want in cases]


NASIONAL = 60_000


def _outlier_case(tmp_path: Path, series: dict[tuple[str, str], list[int]], tail: int):
    """Jalankan int_outlier atas seri sintetis. `series` {(wilayah, komoditas): harga 6 hari
    pertama}; sisanya (`tail` hari) kembali ke harga hari pertama."""
    import re

    import yaml

    root = Path(__file__).resolve().parents[1] / "transform"
    dbt_vars = yaml.safe_load((root / "dbt_project.yml").read_text(encoding="utf-8"))["vars"]

    def render(name: str) -> str:
        sql = (root / f"models/intermediate/{name}.sql").read_text(encoding="utf-8")
        sql = re.sub(r"\{\{ config.*?\}\}", "", sql)
        sql = re.sub(r"\{\{ ref\('(\w+)'\) \}\}", r"\1", sql)
        return re.sub(r"\{\{ var\('(\w+)'\) \}\}", lambda m: str(dbt_vars[m[1]]), sql)

    con = duckdb.connect()
    con.execute(
        "create table dim_komoditas as select * from (values ('com_13', 'cat_7'), "
        "('com_14', 'cat_7'), ('cat_7', 'cat_7')) t(komoditas_id, kategori_id)"
    )
    con.execute(
        "create table stg_pihps__harga (tanggal date, jenis_pasar_id int, kode_wilayah varchar, "
        "provinsi_id int, komoditas_id varchar, level_komoditas int, harga bigint, "
        "_ingested_at timestamptz, _run_id varchar, tahun int)"
    )
    for (wil, kom), first in series.items():
        for i, h in enumerate([*first, *[first[0]] * tail]):
            con.execute(
                "insert into stg_pihps__harga values (date '2026-10-01' + ?::int, 4, ?, ?, ?, 2, "
                "?, now(), 'r', 2026)",
                [i, wil, None if wil == "nasional" else 29, kom, h],
            )
    for name in ("int_harga_median", "int_outlier"):
        con.execute(f"create table {name} as {render(name)}")
    return {
        (w, k, d.day - 1): a
        for w, k, d, a in con.execute(
            "select kode_wilayah, komoditas_id, tanggal, alasan from int_outlier"
        ).fetchall()
    }


def test_new_spike_near_national_price_is_kept(tmp_path):
    """Kasus nyata prov-29 (26 Agu 2026): cabai produsen 9.650 -> 53.350, dekat harga nasional."""
    naik = [9_650] * 5 + [53_350]
    nas = {("nasional", "com_13"): [NASIONAL] * 6}
    assert _outlier_case(tmp_path, {("prov-29", "com_13"): naik, **nas}, tail=0) == {}
    # jauh dari harga nasional juga: salah ketik, langsung ditahan
    salah = [55_000] * 5 + [550_000]
    assert _outlier_case(tmp_path, {("prov-29", "com_13"): salah, **nas}, tail=0) == {
        ("prov-29", "com_13", 5): "menyimpang"
    }
    # setelah 5 hari kembali normal: terbukti sesaat, ditandai walau dekat harga nasional
    assert _outlier_case(tmp_path, {("prov-29", "com_13"): naik, **nas}, tail=5) == {
        ("prov-29", "com_13", 5): "menyimpang"
    }


def test_national_spike_is_held(tmp_path):
    got = _outlier_case(tmp_path, {("nasional", "com_13"): [60_000] * 5 + [600_000]}, tail=0)
    assert got == {("nasional", "com_13", 5): "menyimpang"}


def test_typo_marks_averages_that_contain_it(tmp_path):
    got = _outlier_case(
        tmp_path,
        {
            ("kab-75", "com_13"): [50_000] * 5 + [500_000],
            ("prov-29", "com_13"): [50_000] * 5 + [125_000],  # < 3x: dulu lolos
            ("kab-75", "cat_7"): [50_000] * 5 + [100_000],
            ("nasional", "com_13"): [50_000] * 5 + [52_000],  # +4%: bergeser tipis, tetap dipakai
            ("nasional", "cat_7"): [50_000] * 5 + [44_000],  # arah berlawanan: bukan karena itu
            ("kab-75", "com_14"): [50_000] * 5 + [100_000],  # varian lain, tidak memuat salah input
        },
        tail=5,
    )
    assert got == {
        ("kab-75", "com_13", 5): "menyimpang",
        ("prov-29", "com_13", 5): "terbawa",
        ("kab-75", "cat_7", 5): "terbawa",
    }


def test_renamed_commodity_keeps_one_row_per_id(tmp_path):
    """BI mengganti nama komoditas (id tetap): nama lama & baru di tanggal yang sama = satu sel."""
    common = dict(price_types=[1], levels=["nasional"])
    write_run(
        tmp_path,
        "20261030T150000",
        date(2026, 10, 30),
        start=date(2026, 10, 26),
        end=date(2026, 10, 30),
        **common,
    )
    write_run(
        tmp_path,
        "20261101T150000",
        date(2026, 11, 1),
        start=date(2026, 10, 28),
        end=date(2026, 10, 30),
        rename={"Telur Ayam Ras Segar": "Telur Ayam Ras"},
        **common,
    )
    res = dbt_build(tmp_path, tmp_path / "out", tmp_path / "pihps.duckdb")
    assert res.success, res.errors
    rows = query(
        tmp_path,
        f"""select tanggal, nama_komoditas from {STG}
            where nama_komoditas like 'Telur Ayam Ras%' and level_komoditas = 2 order by 1""",
    )
    assert [n for _, n in rows] == ["Telur Ayam Ras Segar"] * 2 + ["Telur Ayam Ras"] * 3


def test_both_response_shapes_give_identical_prices(tmp_path):
    """Data lama per wilayah + data baru per komoditas = isi yang sama, dan versi baru menang."""
    span = dict(start=date(2026, 10, 26), end=date(2026, 10, 30), price_types=[1, 2])
    levels = ["nasional", "provinsi", "kabkota"]
    old = dict(run_id="20261030T150000", ingest_date=date(2026, 10, 30), levels=levels, **span)
    revised = {("Beras", "30/10/2026"): "16,600", ("Beras", "29/10/2026"): "-"}
    m = write_run(tmp_path / "wilayah", **old)
    assert m["status"] == "success" or m["summary"]["failed"] == 0
    write_run(tmp_path / "wilayah", **{**old, "run_id": "20261101T150000"}, overrides=revised)
    write_run(tmp_path / "komoditas", **old)
    write_run(
        tmp_path / "komoditas",
        **{**old, "run_id": "20261101T150000"},
        overrides=revised,
        per="komoditas",
    )
    cols = """tanggal, jenis_pasar_id, level_wilayah, kode_wilayah, provinsi_id, kabkota_id,
              kode_bps_provinsi, kode_bps_kabkota, komoditas_id, nama_komoditas,
              level_komoditas, harga, harga_raw, _run_id"""
    result = {}
    for name in ("wilayah", "komoditas"):
        root = tmp_path / name
        res = dbt_build(root, root / "out", root / "pihps.duckdb")
        assert res.success, res.errors
        assert not any("wilayah_terpetakan" in w["unique_id"] for w in res.warnings)
        result[name] = query(root, f"select {cols} from {STG} order by all")
    assert len(result["komoditas"]) > 10_000
    assert result["komoditas"] == result["wilayah"]
    assert {r[-1] for r in result["komoditas"]} == {"20261101T150000"}


def test_unmapped_region_warns_and_keeps_building(tmp_path):
    """Nama wilayah tanpa snapshot referensi tidak boleh menahan data wilayah lain."""
    write_run(
        tmp_path,
        "20261101T150000",
        date(2026, 11, 1),
        start=date(2026, 10, 28),
        end=date(2026, 10, 30),
        price_types=[1],
        levels=["nasional", "provinsi", "kabkota"],
        per="komoditas",  # kab/kota dikenal seed, jadi GetRefRegency tidak diambil
    )
    res = dbt_build(tmp_path, tmp_path / "out", tmp_path / "pihps.duckdb")
    assert res.success, res.errors
    [w] = [w for w in res.warnings if "wilayah_terpetakan" in w["unique_id"]]
    assert w["failures"] == 2  # Kota Bandung & Kota Jakarta Pusat
    assert query(
        tmp_path,
        f"select level_wilayah, count(distinct kode_wilayah) from {STG} group by 1 order by 1",
    ) == [("nasional", 1), ("provinsi", 34)]


def test_report_marks_only_new_warnings():
    def report(failures: int, known: dict[str, int] | None) -> str:
        w = [{"unique_id": "lonjakan", "status": "warn", "failures": failures, "message": ""}]
        return format_report(None, BuildResult(True, {"warn": 1}, w, [], 1.0), None, None, known)

    assert report(10, None).startswith("⚠️")
    same = report(10, {"lonjakan": 10})
    assert same.startswith("✅") and "Peringatan lama tidak bertambah: 1 tes" in same
    more = report(12, {"lonjakan": 10})
    assert more.startswith("⚠️") and "12 baris (+2 sejak build terakhir)" in more
    assert report(9, {"lonjakan": 10}).startswith("✅")


# ----------------------------------------------------------- sync & publish
def test_sync_raw_reads_through_manifest_and_is_incremental(tmp_path):
    remote = tmp_path / "remote"
    build_raw(remote)
    store = DirStore(remote)
    local = tmp_path / "local"

    stats = sync_raw(store, local, workers=4)
    manifests = list(remote.glob("raw/pihps/_manifests/*/*/_manifest.json"))
    assert stats.manifests == len(manifests) == 2
    expected = set()
    for m in manifests:
        expected |= {f["path"] for f in wanted_files(json.loads(m.read_text()))}
    synced = {
        p.relative_to(local).as_posix()
        for p in local.rglob("*.json.gz")
        if not p.relative_to(local).as_posix().startswith(MANIFEST_PREFIX)
    }
    assert synced == expected
    assert not any("run_id=20261101T999999" in k for k in synced)  # file yatim
    assert not any("kabkota=34" in k for k in synced)  # respons harga kosong
    assert stats.files_downloaded == len(expected) and not stats.files_missing

    store.downloads.clear()
    again = sync_raw(store, local, workers=4)
    assert store.downloads == [] and again.files_cached == len(expected)


def test_sync_raw_records_missing_files(tmp_path):
    remote = tmp_path / "remote"
    build_raw(remote)
    victim = next(remote.glob("raw/pihps/endpoint=grid_daerah/**/provinsi=13.json.gz"))
    victim.unlink()
    stats = sync_raw(DirStore(remote), tmp_path / "local", workers=2)
    assert stats.files_missing == [victim.relative_to(remote).as_posix()]


def test_sync_raw_retries_and_rejects_truncated_download(tmp_path):
    remote = tmp_path / "remote"
    build_raw(remote)

    class Flaky(DirStore):
        def download_file(self, key: str, path: str) -> None:
            first = key not in self.downloads
            super().download_file(key, path)
            if first and key.endswith("provinsi=13.json.gz"):
                Path(path).write_bytes(b"terpotong")

    store = Flaky(remote)
    stats = sync_raw(store, tmp_path / "local", workers=2)
    assert stats.files_missing == []
    assert stats.files_downloaded == stats.files_wanted


def test_run_does_not_publish_when_raw_incomplete(tmp_path, monkeypatch):
    remote = tmp_path / "remote"
    build_raw(remote)
    next(remote.glob("raw/pihps/endpoint=grid_daerah/**/provinsi=13.json.gz")).unlink()
    store = DirStore(remote)
    sent = []
    monkeypatch.setattr(transform, "_store", lambda: store)
    monkeypatch.setattr(transform, "_notify", sent.append)
    report = tmp_path / "report.json"
    args = ["run", "--publish", "--notify", "failure", "--report-out", str(report)]
    args += ["--raw-dir", str(tmp_path / "l"), "--out-dir", str(tmp_path / "o")]
    args += ["--db", str(tmp_path / "x.duckdb")]
    monkeypatch.setattr(transform, "dbt_build", lambda *a, **k: pytest.fail("tidak boleh build"))
    assert transform.main(args) == transform.EXIT_FAILED
    assert store.uploads == [] and store.deleted == []
    assert (
        "pengunduhan data mentah (1 dari" in sent[0].teks and "provinsi=13.json.gz" in sent[0].teks
    )
    assert json.loads(report.read_text())["sync"]["files_missing"] == 1

    # izin eksplisit untuk file yang memang hilang permanen: lanjut ke build
    class Built(Exception):
        pass

    def build(*a, **k):
        raise Built

    monkeypatch.setattr(transform, "dbt_build", build)
    with pytest.raises(Built):
        transform.cmd_run(transform.build_arg_parser().parse_args([*args, "--allow-missing", "1"]))


def test_publish_uploads_and_removes_stale(tmp_path, built):
    root, _ = built
    remote = tmp_path / "remote"
    stale = remote / "staging/stg_pihps__harga/tahun=2017/bulan=6/data_0.parquet"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"lama")
    keep = remote / "raw/pihps/x.json.gz"
    keep.parent.mkdir(parents=True)
    keep.write_bytes(b"raw")
    store = DirStore(remote)

    result = publish(store, root / "out", workers=2)
    assert "marts/dim_wilayah.parquet" in store.uploads
    assert "serving/meta.json" in store.uploads
    assert store.deleted == ["staging/stg_pihps__harga/tahun=2017/bulan=6/data_0.parquet"]
    assert keep.exists()  # raw tidak pernah disentuh
    assert result["deleted"] == 1
    assert store.uploads[-1] == PUBLISH_INDEX_KEY
    assert result["uploaded"] == len(store.uploads)

    # publish berikutnya: indeks lama bukan objek basi, _build.json tepat sebelum indeks
    build_info = root / "out" / BUILD_INFO_KEY
    build_info.write_text("{}")
    try:
        publish(store, root / "out", workers=2)
    finally:
        build_info.unlink()
    assert store.uploads[-2:] == [BUILD_INFO_KEY, PUBLISH_INDEX_KEY]
    assert len(store.deleted) == 1


def test_download_verifies_publish_index(tmp_path, built):
    root, _ = built
    remote = tmp_path / "remote"
    store = DirStore(remote)
    site = tmp_path / "situs"
    leftover = site / "serving/wilayah/prov-999.json"
    leftover.parent.mkdir(parents=True)
    leftover.write_text("{}")

    # sebelum publish pertama: tidak ada indeks
    with pytest.raises(InconsistentPublish):
        download(site, store=store, attempts=1)

    publish(store, root / "out", workers=2)
    download(site, store=store, attempts=1)
    assert (site / "marts/dim_wilayah.parquet").exists()
    assert not leftover.exists()

    # publish putus di tengah: satu file sudah versi baru, indeks masih lama -> ditolak
    good = (remote / "serving/meta.json").read_bytes()
    (remote / "serving/meta.json").write_bytes(b'{"build":"lain"}')
    fresh = tmp_path / "situs2"
    with pytest.raises(InconsistentPublish, match="serving/meta.json: sha256 berbeda"):
        download(fresh, store=store, attempts=2, wait_s=0)

    # publish selesai selagi menunggu -> percobaan berikutnya berhasil
    class Settles(DirStore):
        def download_file(self, key: str, path: str) -> None:
            if key == PUBLISH_INDEX_KEY and self.downloads.count(key) == 1:
                (self.root / "serving/meta.json").write_bytes(good)
            super().download_file(key, path)

    download(fresh, store=Settles(remote), attempts=2, wait_s=0)
    assert (fresh / "serving/meta.json").read_bytes() == good


def test_publish_refuses_incomplete_output(tmp_path):
    (tmp_path / "out/marts").mkdir(parents=True)
    with pytest.raises(RuntimeError):
        publish(DirStore(tmp_path / "remote"), tmp_path / "out")
