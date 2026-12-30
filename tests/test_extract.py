import gzip
import hashlib
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from pihps.client import PihpsBlocked, PihpsClient, PihpsError, describe_body, rejection
from pihps.extract import (
    EXPECTED_REGENCIES,
    PER_KOMODITAS,
    PER_WILAYAH,
    Extractor,
    LocalSink,
    RunParams,
    check_silent_failure,
    manifest_key,
    object_key,
    resolve_range,
    split_range,
)

FIXTURES = Path(__file__).parent / "fixtures"
GRID = (FIXTURES / "grid_daerah_nasional.json").read_bytes()
PROVINCES = (FIXTURES / "ref_province.json").read_bytes()
COMMODITIES = (FIXTURES / "ref_commodity.json").read_bytes()
RUN_ID = "20261101T180000"
INGEST = date(2026, 11, 1)


# ----------------------------------------------------------------- util murni
def test_split_range_short_is_single_chunk():
    assert split_range(date(2026, 10, 26), date(2026, 11, 1)) == [
        (date(2026, 10, 26), date(2026, 11, 1))
    ]


def test_split_range_long_is_monthly():
    chunks = split_range(date(2024, 1, 15), date(2024, 3, 10))
    assert chunks == [
        (date(2024, 1, 15), date(2024, 1, 31)),
        (date(2024, 2, 1), date(2024, 2, 29)),
        (date(2024, 3, 1), date(2024, 3, 10)),
    ]


def test_split_range_full_year_covers_every_day():
    chunks = split_range(date(2017, 6, 1), date(2018, 5, 31))
    assert len(chunks) == 12
    assert sum((e - s).days + 1 for s, e in chunks) == 365


def test_split_range_rejects_inverted():
    with pytest.raises(ValueError):
        split_range(date(2026, 1, 2), date(2026, 1, 1))


def test_resolve_range_default_is_last_7_days():
    assert resolve_range(None, None, 7, date(2026, 11, 1)) == (
        date(2026, 10, 26),
        date(2026, 11, 1),
    )


def test_object_key_layout():
    key = object_key(
        endpoint="grid_daerah",
        ingest_date=INGEST,
        run_id=RUN_ID,
        level="provinsi",
        level_id=13,
        jenis_pasar="pasar_tradisional",
    )
    assert key == (
        "raw/pihps/endpoint=grid_daerah/jenis_pasar=pasar_tradisional/"
        "ingest_date=2026-11-01/run_id=20261101T180000/provinsi=13.json.gz"
    )
    chunked = object_key(
        endpoint="grid_daerah",
        ingest_date=INGEST,
        run_id=RUN_ID,
        level="nasional",
        level_id="all",
        jenis_pasar="produsen",
        chunk=(date(2017, 6, 1), date(2017, 6, 30)),
    )
    assert chunked.endswith("/nasional=all_20170601-20170630.json.gz")


def test_check_silent_failure():
    assert check_silent_failure(json.loads(GRID)) is None
    assert check_silent_failure({"data": [{}]}) == "respons tanpa record"
    assert check_silent_failure({"data": []}) == "respons tanpa record"
    assert "kolom tanggal" in check_silent_failure({"data": [{"name": "Beras", "level": 1}]})
    all_null = {"data": [{"name": "Beras", "level": 1, "26/10/2026": "-", "27/10/2026": ""}]}
    assert "kosong" in check_silent_failure(all_null)


# ------------------------------------------------------------ fake server
REGENCIES = {
    # (price_type_id, prov_id) -> regencies; cakupan beda per jenis pasar
    (1, "13"): [{"id": 34, "name": "Kota Jakarta Pusat"}],
    (1, "12"): [{"id": 60, "name": "Kota Bandung"}, {"id": 61, "name": "Kota Bogor"}],
    (2, "12"): [{"id": 60, "name": "Kota Bandung"}],
}


def make_server(
    *,
    fail: set[tuple[str, str]] | None = None,
    empty: set[str] | None = None,
    empty_national: bool = False,
):
    """`fail`: set (endpoint, province_id|regency_id) yang dibalas HTTP 404.
    `empty`: province_id|regency_id yang dibalas HTTP 200 `{"data":[{}]}`."""
    fail = fail or set()
    empty = empty or set()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        ep = request.url.path.rsplit("/", 1)[-1]
        q = request.url.params
        if ep == "GetRefPriceType":
            return httpx.Response(200, content=b'{"data":[{"id":1,"name":"Pasar Tradisional"}]}')
        if ep == "GetRefCommodityAndCategory":
            return httpx.Response(200, content=COMMODITIES)
        if ep == "GetRefProvince":
            return httpx.Response(200, content=PROVINCES)
        if ep == "GetRefRegency":
            regs = REGENCIES.get((int(q["price_type_id"]), q["ref_prov_id"]), [{}])
            return httpx.Response(200, json={"data": regs})
        if ep == "GetGridDataDaerah":
            if (ep, q["regency_id"] or q["province_id"]) in fail:
                return httpx.Response(404, content=b"not found")
            if (q["regency_id"] or q["province_id"]) in empty:
                return httpx.Response(200, content=b'{"data":[{}]}')
            national = not q["province_id"]
            if national and empty_national and q["price_type_id"] == "1":
                return httpx.Response(200, content=b'{"data":[{}]}')
            return httpx.Response(200, content=GRID)
        return httpx.Response(404)

    return handler, calls


def run_extractor(tmp_path, handler, *, expected_regencies=None, **params):
    defaults = dict(
        start=date(2026, 10, 26),
        end=date(2026, 11, 1),
        price_types=[1, 2],
        levels=["nasional", "provinsi", "kabkota"],
        per=PER_WILAYAH,
    )
    defaults.update(params)
    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    ext = Extractor(
        client,
        LocalSink(tmp_path),
        RunParams(**defaults),
        RUN_ID,
        INGEST,
        expected_regencies=expected_regencies or {1: 3, 2: 1},  # lihat REGENCIES
    )
    return ext.run()


def test_full_run_writes_raw_bytes_and_manifest(tmp_path):
    handler, calls = make_server()
    m = run_extractor(tmp_path, handler)

    assert m["status"] == "success"
    assert m["run_id"] == RUN_ID
    assert m["params"]["start_date"] == "2026-10-26"
    s = m["summary"]
    # refs: price_type + commodity + province + 2 jenis pasar x 34 provinsi regency
    # grid: 2 x (1 nasional + 34 provinsi) + kab/kota (3 untuk pt1, 1 untuk pt2)
    assert s["requests_total"] == 3 + 2 * 34 + 2 * 35 + 3 + 1
    assert s["failed"] == 0
    assert s["requests_total"] == len(calls)

    # Respons tersimpan byte-per-byte apa adanya
    nat = (
        tmp_path / "raw/pihps/endpoint=grid_daerah/jenis_pasar=pasar_tradisional/"
        "ingest_date=2026-11-01/run_id=20261101T180000/nasional=all.json.gz"
    )
    assert gzip.decompress(nat.read_bytes()) == GRID
    entry = next(f for f in m["files"] if f["path"] == str(nat.relative_to(tmp_path)))
    assert entry["sha256"] == hashlib.sha256(GRID).hexdigest()
    assert entry["bytes"] == len(GRID)
    assert entry["records"] == 31
    assert entry["http_status"] == 200
    assert entry["params"]["province_id"] == ""
    assert entry["url"].startswith("https://www.bi.go.id/hargapangan/WebSite/TabelHarga/")
    assert entry["fetched_at"]

    # Satu request per wilayah: tidak pernah ada ID dipisah koma
    for req in calls:
        for k in ("province_id", "regency_id"):
            assert "," not in req.url.params.get(k, "")

    # Kab/kota sesuai cakupan per jenis pasar
    kab = {(f["jenis_pasar"], f["level_id"]) for f in m["files"] if f["level"] == "kabkota"}
    assert kab == {
        ("pasar_tradisional", 34),
        ("pasar_tradisional", 60),
        ("pasar_tradisional", 61),
        ("pasar_modern", 60),
    }
    bandung = next(
        r
        for r in calls
        if r.url.params.get("regency_id") == "60" and r.url.params["price_type_id"] == "1"
    )
    assert bandung.url.params["province_id"] == "12"

    # Snapshot referensi
    for p in [
        "raw/pihps/endpoint=ref_province/ingest_date=2026-11-01/run_id=20261101T180000/"
        "nasional=all.json.gz",
        "raw/pihps/endpoint=ref_commodity/ingest_date=2026-11-01/run_id=20261101T180000/"
        "nasional=all.json.gz",
        "raw/pihps/endpoint=ref_regency/jenis_pasar=pasar_modern/ingest_date=2026-11-01/"
        "run_id=20261101T180000/provinsi=12.json.gz",
    ]:
        assert (tmp_path / p).exists(), p


def test_failure_in_one_region_does_not_stop_run(tmp_path):
    handler, calls = make_server(fail={("GetGridDataDaerah", "13")})
    m = run_extractor(tmp_path, handler, price_types=[1], levels=["nasional", "provinsi"])

    assert m["status"] == "failed"
    assert m["summary"]["failed"] == 1
    failed = m["failed_files"][0]
    assert (failed["level"], failed["level_id"]) == ("provinsi", 13)
    bad = next(f for f in m["files"] if not f["ok"])
    assert bad["http_status"] == 404
    assert bad["url"] and "province_id=13" in bad["url"]
    # provinsi setelah DKI tetap diambil
    assert m["summary"]["succeeded"] == m["summary"]["requests_total"] - 1
    assert m["summary"]["requests_total"] == 3 + 1 + 34


def test_short_province_list_fails_run(tmp_path):
    """GetRefProvince = [{}] (HTTP 200) dulu menghasilkan run sukses yang hanya berisi nasional."""
    server, _ = make_server()

    def handler(request):
        if request.url.path.endswith("GetRefProvince"):
            return httpx.Response(200, content=b'{"data":[{}]}')
        return server(request)

    m = run_extractor(tmp_path, handler, price_types=[1], levels=["nasional", "provinsi"])
    assert m["status"] == "failed"
    assert m["summary"]["grid_requests"] == 1  # yang bisa diambil tetap disimpan
    [sf] = m["silent_failures"]
    assert "0 provinsi, seharusnya 34" in sf["reason"]


def test_short_regency_list_fails_run(tmp_path):
    handler, _ = make_server()
    m = run_extractor(tmp_path, handler, expected_regencies={1: 100, 2: 1})
    assert m["status"] == "failed"
    [sf] = m["silent_failures"]
    assert sf["jenis_pasar"] == "pasar_tradisional"
    assert "3 kab/kota, biasanya 100" in sf["reason"]
    assert m["summary"]["failed"] == 0
    # tanpa level kab/kota (run pagi) daftar kab/kota tidak diambil dan tidak diperiksa
    m = run_extractor(
        tmp_path / "pagi",
        handler,
        expected_regencies={1: 100},
        price_types=[1],
        levels=["nasional", "provinsi"],
    )
    assert m["status"] == "success"


def test_silent_failure_marks_run_failed(tmp_path):
    handler, _ = make_server(empty_national=True)
    m = run_extractor(tmp_path, handler, price_types=[1, 2], levels=["nasional"])

    assert m["summary"]["failed"] == 0  # semua HTTP 200...
    assert m["status"] == "failed"  # ...tapi tetap gagal
    assert m["silent_failures"][0]["reason"] == "respons tanpa record"
    # respons kosong tetap disimpan apa adanya untuk audit
    nat = next(
        f
        for f in m["files"]
        if f["level"] == "nasional" and f["jenis_pasar"] == "pasar_tradisional"
    )
    assert nat["ok"] and nat["records"] == 0


def test_backfill_range_split_per_month(tmp_path):
    handler, calls = make_server()
    m = run_extractor(
        tmp_path,
        handler,
        start=date(2024, 1, 1),
        end=date(2024, 3, 31),
        price_types=[1],
        levels=["nasional"],
    )
    grids = [r for r in calls if r.url.path.endswith("GetGridDataDaerah")]
    assert [(r.url.params["start_date"], r.url.params["end_date"]) for r in grids] == [
        ("2024-01-01", "2024-01-31"),
        ("2024-02-01", "2024-02-29"),
        ("2024-03-01", "2024-03-31"),
    ]
    paths = sorted(f["path"] for f in m["files"] if f["endpoint"] == "GetGridDataDaerah")
    assert paths[0].endswith("nasional=all_20240101-20240131.json.gz")
    assert len(set(paths)) == 3


def test_manifest_key():
    assert manifest_key(INGEST, RUN_ID) == (
        "raw/pihps/_manifests/ingest_date=2026-11-01/run_id=20261101T180000/_manifest.json"
    )


def test_client_retries_5xx_then_succeeds(monkeypatch):
    monkeypatch.setattr("pihps.client.time.sleep", lambda s: None)
    responses = iter([httpx.Response(503), httpx.Response(200, content=GRID)])
    client = PihpsClient(min_interval=0, transport=httpx.MockTransport(lambda r: next(responses)))
    raw = client.fetch("GetGridDataDaerah", {"price_type_id": 1})
    assert raw.body == GRID
    assert client.n_requests == 2


def test_client_does_not_retry_4xx(monkeypatch):
    monkeypatch.setattr("pihps.client.time.sleep", lambda s: None)
    client = PihpsClient(
        min_interval=0, transport=httpx.MockTransport(lambda r: httpx.Response(404))
    )
    with pytest.raises(PihpsError) as ei:
        client.fetch("GetRefProvince")
    assert ei.value.status_code == 404
    assert client.n_requests == 1


@pytest.mark.parametrize(
    "bad",
    [
        httpx.Response(302, headers={"location": "/error"}),
        httpx.Response(200, content=b"<html>gangguan</html>"),
    ],
)
def test_client_retries_error_page(monkeypatch, bad):
    monkeypatch.setattr("pihps.client.time.sleep", lambda s: None)
    responses = iter([bad, httpx.Response(200, content=GRID)])
    client = PihpsClient(min_interval=0, transport=httpx.MockTransport(lambda r: next(responses)))
    assert client.fetch("GetGridDataDaerah").body == GRID
    assert client.n_requests == 2


def test_error_page_title_and_text_are_reported(monkeypatch):
    monkeypatch.setattr("pihps.client.time.sleep", lambda s: None)
    page = (
        b"<!-- saved from url=(0014)about:internet -->\r\n<!DOCTYPE HTML PUBLIC "
        b'"-//W3C//DTD HTML 4.01 Transitional//EN">\r\n<html><head><title>Akses\r\n Ditolak</title>'
        b"<style>p{color:red}</style><script>var x = '<p>rahasia</p>';</script></head>"
        b"<body><p>Permintaan &amp; alamat Anda <b>diblokir</b>.</p>\r\n<p>ID: 42</p></body></html>"
    )
    client = PihpsClient(
        min_interval=0,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=page)),
    )
    with pytest.raises(PihpsError) as ei:
        client.fetch("GetGridDataDaerah")
    msg = str(ei.value)
    assert "judul='Akses Ditolak'" in msg
    assert "teks='Permintaan & alamat Anda diblokir . ID: 42'" in msg
    assert "rahasia" not in msg and "color" not in msg and "\n" not in msg
    assert client.n_requests == 4  # retry tidak berubah


def test_describe_body_fallback_and_limit():
    assert describe_body(b"") == "b''"
    assert describe_body(b"Service Unavailable") == "b'Service Unavailable'"
    # halaman tanpa teks: awal byte-nya tetap terlihat
    assert "iframe" in describe_body(b'<html><iframe src="/blok"></iframe></html>')
    assert "script" in describe_body(b"<script>tidak ditutup")
    assert describe_body(b"<![" + b"\xff" * 5)
    panjang = describe_body(b"<p>" + b"a" * 5000 + b"</p>")
    assert "a" * 500 + "…" in panjang and len(panjang) < 600


# ------------------------------------------- silent failure: rasio gagal + kosong
PROV_IDS = [str(p["id"]) for p in json.loads(PROVINCES)["data"]]


def run_provinsi(tmp_path, **server):
    handler, _ = make_server(**server)
    # 1 nasional + 34 provinsi = 35 request harga
    return run_extractor(tmp_path, handler, price_types=[1], levels=["nasional", "provinsi"])


def test_empty_below_threshold_is_success(tmp_path):
    m = run_provinsi(tmp_path, empty=set(PROV_IDS[:3]))  # 3/35 = 8,6%
    s = m["summary"]
    assert m["status"] == "success"
    assert s["grid_requests"] == 35
    assert s["grid_empty_by_level"] == {"nasional": 0, "provinsi": 3, "kabkota": 0}
    assert s["empty_or_failed_ratio"] == round(3 / 35, 4)
    assert m["silent_failures"] == []


def test_empty_above_threshold_is_failed(tmp_path):
    m = run_provinsi(tmp_path, empty=set(PROV_IDS[:4]))  # 4/35 = 11,4%
    assert m["summary"]["failed"] == 0
    assert m["status"] == "failed"
    [sf] = m["silent_failures"]
    assert sf["reason"].startswith("pasar_tradisional: 0 gagal + 4 kosong dari 35 request")


def test_failed_and_empty_are_summed(tmp_path):
    m = run_provinsi(
        tmp_path,
        empty=set(PROV_IDS[:2]),
        fail={("GetGridDataDaerah", PROV_IDS[2]), ("GetGridDataDaerah", PROV_IDS[3])},
    )
    s = m["summary"]
    assert (s["grid_failed"], s["grid_empty_by_level"]["provinsi"]) == (2, 2)
    assert any("2 gagal + 2 kosong" in sf["reason"] for sf in m["silent_failures"])


@pytest.mark.parametrize("price_type", [2, 4])
def test_empty_modern_and_produsen_only_warn(tmp_path, price_type):
    handler, _ = make_server(empty=set(PROV_IDS[:15]))  # 15/35 = 42,9%
    m = run_extractor(tmp_path, handler, price_types=[price_type], levels=["nasional", "provinsi"])
    assert m["status"] == "success"
    assert m["silent_failures"] == []
    [w] = m["empty_warnings"]
    assert "0 gagal + 15 kosong dari 35 request" in w["reason"]
    assert any(w["reason"] in x for x in m["warnings"])  # ikut ke ringkasan Telegram


def test_failed_request_in_modern_still_fails(tmp_path):
    handler, _ = make_server(fail={("GetGridDataDaerah", PROV_IDS[0])})
    m = run_extractor(tmp_path, handler, price_types=[2], levels=["nasional", "provinsi"])
    assert m["status"] == "failed"


def test_ratio_is_per_price_type(tmp_path):
    # 4/35 di tiap jenis pasar: tradisional menggagalkan run, modern hanya peringatan
    handler, _ = make_server(empty=set(PROV_IDS[:4]))
    m = run_extractor(tmp_path, handler, price_types=[1, 2], levels=["nasional", "provinsi"])
    assert m["status"] == "failed"
    assert [x["jenis_pasar"] for x in m["silent_failures"]] == ["pasar_tradisional"]
    assert [x["jenis_pasar"] for x in m["empty_warnings"]] == ["pasar_modern"]
    assert m["summary"]["grid_empty_by_price_type"] == {"pasar_tradisional": 4, "pasar_modern": 4}


def test_empty_kabkota_counted_and_regencies_reported(tmp_path):
    handler, _ = make_server(empty={"60"})
    m = run_extractor(tmp_path, handler)
    s = m["summary"]
    # Kota Bandung kosong di pasar tradisional dan modern
    assert s["grid_empty_by_level"]["kabkota"] == 2
    assert s["regencies_by_price_type"] == {"pasar_tradisional": 3, "pasar_modern": 1}
    # 2 / (2 x 35 + 4) < 10%
    assert m["status"] == "success"


def test_telegram_html_is_escaped():
    from pihps.extract import to_telegram_html

    out = to_telegram_html("❌ judul <x>\nerror: <html> & lain")
    assert out == "<b>❌ judul &lt;x&gt;</b>\nerror: &lt;html&gt; &amp; lain"


# ------------------------------------------------------ circuit breaker & ambang
def test_circuit_breaker_aborts_after_consecutive_failures(tmp_path):
    handler, calls = make_server(
        fail={("GetGridDataDaerah", "")} | {("GetGridDataDaerah", p) for p in PROV_IDS}
    )
    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    params = RunParams(
        date(2026, 10, 26), date(2026, 11, 1), [1], ["nasional", "provinsi"], PER_WILAYAH
    )
    m = Extractor(
        client, LocalSink(tmp_path), params, RUN_ID, INGEST, max_consecutive_failures=5
    ).run()

    assert m["status"] == "failed"
    assert m["summary"]["aborted"] is True
    # 3 ref OK, lalu nasional + 4 provinsi gagal -> berhenti, tidak lanjut ke 30 provinsi lain
    assert m["summary"]["requests_total"] == 3 + 5
    assert len(calls) == 3 + 5
    assert any("kegagalan beruntun" in w for w in m["warnings"])
    assert m["params"]["max_consecutive_failures"] == 5


def test_circuit_breaker_resets_on_success(tmp_path):
    handler, _ = make_server(fail={("GetGridDataDaerah", p) for p in PROV_IDS[:2]})
    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    params = RunParams(
        date(2026, 10, 26), date(2026, 11, 1), [1], ["nasional", "provinsi"], PER_WILAYAH
    )
    m = Extractor(
        client, LocalSink(tmp_path), params, RUN_ID, INGEST, max_consecutive_failures=3
    ).run()
    assert m["summary"]["aborted"] is False
    assert m["summary"]["requests_total"] == 3 + 35


def test_max_empty_ratio_is_configurable(tmp_path):
    handler, _ = make_server(empty=set(PROV_IDS[:4]))  # 4/35 = 11,4%
    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    params = RunParams(
        date(2026, 10, 26), date(2026, 11, 1), [1], ["nasional", "provinsi"], PER_WILAYAH
    )
    m = Extractor(client, LocalSink(tmp_path), params, RUN_ID, INGEST, max_empty_ratio=0.5).run()
    assert m["status"] == "success"
    assert m["params"]["max_empty_ratio"] == 0.5
    assert m["summary"]["grid_empty_by_level"]["provinsi"] == 4


def test_cli_rejects_invalid_thresholds(tmp_path):
    from pihps.extract import EXIT_USAGE, main

    assert main(["--local-dir", str(tmp_path), "--max-empty-ratio", "1.5"]) == EXIT_USAGE
    assert main(["--local-dir", str(tmp_path), "--max-consecutive-failures", "0"]) == EXIT_USAGE


# --------------------------------------------- pulih sendiri & manifest berkala
def outage(handler, down):
    """Bungkus server palsu: request ke-n (mulai 1) dibalas 503 bila down(n, request)."""
    n = 0

    def wrapped(request):
        nonlocal n
        n += 1
        return httpx.Response(503) if down(n, request) else handler(request)

    return wrapped


def make_extractor(tmp_path, handler, levels=("nasional", "provinsi"), **kw):
    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(handler))
    params = RunParams(date(2026, 10, 26), date(2026, 11, 1), [1], list(levels), PER_WILAYAH)
    kw.setdefault("expected_regencies", {1: 3})
    return Extractor(client, LocalSink(tmp_path), params, RUN_ID, INGEST, **kw)


@pytest.fixture
def sleeps(monkeypatch):
    out: list[float] = []
    monkeypatch.setattr("pihps.extract.time.sleep", out.append)
    return out


def test_outage_pauses_then_recovers(tmp_path, sleeps):
    handler, _ = make_server()
    # server mati untuk request 10-14 (5 beruntun), lalu normal
    ext = make_extractor(
        tmp_path,
        outage(handler, lambda n, r: 10 <= n <= 14),
        max_consecutive_failures=5,
        outage_pauses_s=(300.0, 900.0),
        retry_wait_s=60.0,
    )
    m = ext.run()
    assert m["status"] == "success"
    assert sleeps == [300.0, 60.0]  # menunggu server, lalu jeda sebelum putaran ulang
    assert m["summary"]["recovered"] == 5
    assert m["summary"]["requests_total"] == 3 + 35  # tidak ada entri ganda di manifest
    assert len({f["path"] for f in m["files"]}) == 38
    assert all((tmp_path / f["path"]).exists() for f in m["files"])


def test_outage_gives_up_after_all_pauses(tmp_path, sleeps):
    handler, _ = make_server()
    ext = make_extractor(
        tmp_path,
        outage(handler, lambda n, r: n > 3),
        max_consecutive_failures=5,
        outage_pauses_s=(300.0, 900.0),
    )
    m = ext.run()
    assert sleeps == [300.0, 900.0]
    assert m["summary"]["aborted"] is True and m["status"] == "failed"
    assert m["summary"]["requests_total"] == 3 + 15


def test_recovered_national_still_checked_for_silent_failure(tmp_path, sleeps):
    handler, _ = make_server(empty_national=True)
    m = make_extractor(tmp_path, outage(handler, lambda n, r: n == 4)).run()
    assert m["summary"]["recovered"] == 1
    assert m["status"] == "failed"
    assert m["silent_failures"][0]["reason"] == "respons tanpa record"


def test_region_list_retried_immediately_never_at_end(tmp_path, sleeps):
    handler, _ = make_server()

    def is_reg(r):
        return r.url.path.endswith("GetRefRegency") and r.url.params["ref_prov_id"] == "12"

    seen = []

    def once(n, r):
        seen.extend([n] if is_reg(r) else [])
        return is_reg(r) and len(seen) == 1

    levels = ("nasional", "provinsi", "kabkota")
    m = make_extractor(tmp_path / "a", outage(handler, once), levels).run()
    assert m["status"] == "success"
    assert m["summary"]["regencies_by_price_type"] == {"pasar_tradisional": 3}

    # gagal dua kali: kab/kotanya tidak pernah diminta, jadi run tidak boleh jadi sukses
    seen.clear()

    def twice(n, r):
        seen.extend([n] if is_reg(r) else [])
        return is_reg(r) and len(seen) <= 2

    m = make_extractor(tmp_path / "b", outage(handler, twice), levels).run()
    assert m["status"] == "failed"
    assert len(seen) == 2


def test_checkpoint_manifest_survives_killed_run(tmp_path):
    """Timeout mematikan proses: manifest sementara sudah berisi file yang tersimpan."""
    from pihps.transform import wanted_files

    handler, _ = make_server()

    def killed(n, r):
        if n == 10:
            raise KeyboardInterrupt
        return False

    ext = make_extractor(tmp_path, outage(handler, killed), checkpoint_every_s=0.0)
    with pytest.raises(KeyboardInterrupt):
        ext.run()
    m = json.loads((tmp_path / manifest_key(INGEST, RUN_ID)).read_text(encoding="utf-8"))
    assert m["status"] == "running" and m["run_id"] == RUN_ID
    files = wanted_files(m)
    assert len(files) == 9
    assert all((tmp_path / f["path"]).exists() for f in files)


def test_checkpoint_failure_does_not_stop_run(tmp_path):
    handler, _ = make_server()
    ext = make_extractor(tmp_path, handler, checkpoint_every_s=0.0)

    def broken(key, obj):
        raise OSError("R2 mati")

    ext.sink.put_json = broken
    assert ext.run()["status"] == "success"


# ------------------------------------------------------------------ penolakan BI
BLOCKED = (
    b"<html><head><title>Bank Indonesia</title></head><body>Akses Ditolak URL yang Anda minta "
    b"ditolak. Support ID Anda adalah: <b>9381093393572033964</b> The requested URL was rejected. "
    b"Your support ID is: 9381093393572033964</body></html>"
)


def test_rejection_page_is_not_retried():
    client = PihpsClient(
        min_interval=0,
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=BLOCKED)),
    )
    with pytest.raises(PihpsBlocked, match="Support ID 9381093393572033964"):
        client.fetch("GetRefPriceType")
    assert client.n_requests == 1
    assert rejection(b"<html>gangguan sementara</html>") is None


@pytest.mark.parametrize("per", [PER_KOMODITAS, PER_WILAYAH])
@pytest.mark.parametrize("after", [0, 6])
def test_block_stops_run_at_first_rejection(tmp_path, sleeps, per, after):
    from pihps.extract import format_report

    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) > after:
            return httpx.Response(200, content=BLOCKED)
        return komoditas_server()(request)

    client = PihpsClient(min_interval=0, transport=httpx.MockTransport(handler))
    params = RunParams(date(2026, 10, 26), date(2026, 11, 1), [1], ["nasional", "provinsi"], per)
    m = Extractor(
        client,
        LocalSink(tmp_path),
        params,
        RUN_ID,
        INGEST,
        outage_pauses_s=(300.0,),
        retry_wait_s=60.0,
    ).run()
    assert len(calls) == after + 1  # satu penolakan, lalu berhenti
    assert sleeps == []  # tidak menunggu lalu mencoba lagi
    s = m["summary"]
    assert (m["status"], s["aborted"], s["blocked"]) == ("failed", True, True)
    assert s["succeeded"] == after
    assert m["silent_failures"] == []  # penyebabnya jelas, jangan ditambah alarm turunan
    assert "Diblokir BI" in format_report(m, "x").splitlines()[1]


# ----------------------------------------------------------------- per komoditas
N_COMCATS = 31


def komoditas_server(*, missing=(), extra=(), fail=()):
    """Server per komoditas: 34 provinsi, 2 kab/kota di Jawa Barat dan 1 di DKI."""
    provinces = json.loads(PROVINCES)["data"]
    regs = {12: ["Kota Bandung", "Kota Bogor", *extra], 13: ["Kota Jakarta Pusat"]}
    refs, _ = make_server()
    failing = list(fail)

    def handler(request):
        q = request.url.params
        if not request.url.path.endswith("GetGridDataKomoditas"):
            return refs(request)
        if q["comcat_id"] in failing:
            failing.remove(q["comcat_id"])
            return httpx.Response(503)
        rows = [{"no": "I", "name": "Semua Provinsi", "level": 0}]
        for p in provinces:
            rows.append({"no": "I", "name": p["name"], "level": 1})
            if q["showKota"] == "true":
                rows += [{"no": 1, "name": n, "level": 2} for n in regs.get(p["id"], [])]
        for r in rows:
            r["26/10/2026"] = "-" if r["name"] in missing else "16,450"
        return httpx.Response(200, json={"data": rows})

    return handler


def run_komoditas(tmp_path, handler, **kw):
    calls = []

    def recorded(request):
        calls.append(request)
        return handler(request)

    client = PihpsClient(min_interval=0, max_retries=1, transport=httpx.MockTransport(recorded))
    levels = kw.pop("levels", ["nasional", "provinsi", "kabkota"])
    params = RunParams(
        kw.pop("start", date(2026, 10, 1)),
        kw.pop("end", date(2026, 10, 31)),
        kw.pop("price_types", [1]),
        levels,
    )
    kw.setdefault("expected_regencies", {1: 3, 2: 3})
    m = Extractor(client, LocalSink(tmp_path), params, RUN_ID, INGEST, **kw).run()
    return m, calls


def test_per_commodity_run(tmp_path):
    m, calls = run_komoditas(tmp_path, komoditas_server(), price_types=[1, 2])
    assert m["status"] == "success", m["silent_failures"]
    assert m["params"]["per"] == PER_KOMODITAS
    assert len(calls) == m["summary"]["requests_total"] == 3 + 2 * N_COMCATS
    grids = [f for f in m["files"] if f["endpoint"] == "GetGridDataKomoditas"]
    assert m["summary"]["grid_requests"] == len(grids) == 2 * N_COMCATS
    assert all("," not in f["params"]["comcat_id"] for f in grids)  # server menggabungkannya
    f = next(f for f in grids if f["level_id"] == "com_1" and f["jenis_pasar"] == "pasar_modern")
    assert f["path"] == (
        "raw/pihps/endpoint=grid_komoditas/jenis_pasar=pasar_modern/ingest_date=2026-11-01/"
        f"run_id={RUN_ID}/komoditas=com_1.json.gz"
    )
    assert (tmp_path / f["path"]).exists()
    assert m["summary"]["regencies_by_price_type"] == {"pasar_tradisional": 3, "pasar_modern": 3}
    assert m["summary"]["empty_or_failed_ratio"] == 0


def test_full_weekly_run_stays_small(tmp_path):
    """Janji ke BI: satu run penuh 4 jenis pasar, 31 hari = 127 request."""
    m, calls = run_komoditas(
        tmp_path, komoditas_server(), price_types=[1, 2, 3, 4], expected_regencies={}
    )
    assert m["status"] == "success"
    assert len(calls) == 3 + 4 * N_COMCATS == 127


@pytest.mark.parametrize(("price_type", "status"), [(1, "failed"), (2, "success")])
def test_missing_regions_counted_from_response(tmp_path, price_type, status):
    # 4 dari 37 wilayah (34 provinsi + 3 kab/kota) tanpa harga = 10,8%
    server = komoditas_server(missing=("Aceh", "Banten", "Bali", "Kota Bogor"))
    m, _ = run_komoditas(tmp_path, server, price_types=[price_type])
    assert m["status"] == status
    [item] = m["silent_failures"] if status == "failed" else m["empty_warnings"]
    assert "4 dari 37 wilayah tanpa harga" in item["reason"]
    assert m["summary"]["grid_empty_by_level"] == {"nasional": 0, "provinsi": 3, "kabkota": 1}


def test_few_missing_regions_is_success(tmp_path):
    m, _ = run_komoditas(tmp_path, komoditas_server(missing=("Aceh",)))
    assert m["status"] == "success"
    assert m["summary"]["grid_empty_by_level"]["provinsi"] == 1


def test_missing_national_price_is_silent_failure(tmp_path):
    m, _ = run_komoditas(tmp_path, komoditas_server(missing=("Semua Provinsi",)))
    assert m["status"] == "failed"
    assert "nasional" in m["silent_failures"][0]["check"]


def test_shrunken_regency_coverage_fails(tmp_path):
    m, _ = run_komoditas(tmp_path, komoditas_server(), expected_regencies=EXPECTED_REGENCIES)
    assert m["status"] == "failed"
    assert "107 dari 144 wilayah tanpa harga" in m["silent_failures"][0]["reason"]


def test_province_level_only_skips_regencies(tmp_path):
    m, calls = run_komoditas(tmp_path, komoditas_server(), levels=["nasional", "provinsi"])
    assert m["status"] == "success"
    grid = [r for r in calls if r.url.path.endswith("GetGridDataKomoditas")]
    assert {r.url.params["showKota"] for r in grid} == {"false"}


def test_unknown_regency_triggers_one_reference_request(tmp_path):
    m, calls = run_komoditas(
        tmp_path, komoditas_server(extra=("Kota Baru",)), expected_regencies={1: 4}
    )
    refs = [r for r in calls if r.url.path.endswith("GetRefRegency")]
    assert [(r.url.params["price_type_id"], r.url.params["ref_prov_id"]) for r in refs] == [
        ("1", "12")
    ]
    assert m["status"] == "success"
    assert any("kota baru" in w for w in m["warnings"])


def test_refresh_regencies_covers_all_provinces(tmp_path):
    m, calls = run_komoditas(tmp_path, komoditas_server(), refresh_regencies=True)
    assert sum(r.url.path.endswith("GetRefRegency") for r in calls) == 34
    assert m["status"] == "success"


def test_recovered_commodity_counts_toward_coverage(tmp_path, sleeps):
    m, _ = run_komoditas(tmp_path, komoditas_server(fail=("com_1", "cat_2")))
    assert m["status"] == "success"
    assert m["summary"]["recovered"] == 2


def test_short_commodity_list_fails_run(tmp_path):
    server = komoditas_server()

    def handler(request):
        if request.url.path.endswith("GetRefCommodityAndCategory"):
            data = json.loads(COMMODITIES)["data"][:5]
            return httpx.Response(200, json={"data": data})
        return server(request)

    m, _ = run_komoditas(tmp_path, handler)
    assert m["status"] == "failed"
    assert "5 komoditas & kategori, seharusnya 31" in m["silent_failures"][0]["reason"]


def test_per_commodity_long_range_split_per_month(tmp_path):
    m, calls = run_komoditas(
        tmp_path, komoditas_server(), start=date(2026, 9, 1), end=date(2026, 10, 31)
    )
    assert len(calls) == 3 + 2 * N_COMCATS
    paths = {f["path"] for f in m["files"]}
    assert len(paths) == len(m["files"])
    assert any(p.endswith("komoditas=com_1_20260901-20260930.json.gz") for p in paths)
