from datetime import UTC, date, datetime

import httpx
import pytest

from pihps import config, freshness, notify, storage
from pihps.freshness import (
    BUILD_INFO_KEY,
    SERVING_META_KEY,
    STATE_KEY,
    Freshness,
    business_days_between,
    check_coverage,
    check_site,
    evaluate,
    format_report,
    load_holidays,
    should_notify,
)

# Senin 2 Nov 2026, 17.00 WIB
NOW = datetime(2026, 11, 2, 10, 0, tzinfo=UTC)


def info(latest: str | None, built_at: str | None = "2026-11-02T08:30:00+00:00"):
    return {"built_at": built_at, "profile": {"terbaru_nasional_tradisional": latest}}


def test_business_days_skip_weekend():
    # Jumat 30 Okt -> Senin 2 Nov = 1 hari kerja
    assert business_days_between(date(2026, 10, 30), date(2026, 11, 2)) == 1
    assert business_days_between(date(2026, 11, 2), date(2026, 11, 2)) == 0
    assert business_days_between(date(2026, 10, 26), date(2026, 11, 2)) == 5


def test_fresh_after_weekend():
    res = evaluate(info("2026-10-30"), NOW)
    assert res.ok and res.lag_business_days == 1
    assert format_report(res).startswith("✅")


def test_stale_data_beyond_limit():
    # Senin 26 Okt -> Senin 2 Nov = 5 hari kerja
    res = evaluate(info("2026-10-26"), NOW, max_business_days=3)
    assert not res.ok
    assert "data basi" in res.problems[0]
    assert format_report(res).startswith("⚠️")


def test_threshold_is_inclusive():
    # Rabu 28 Okt -> Senin 2 Nov = 3 hari kerja: masih segar
    assert evaluate(info("2026-10-28"), NOW).ok
    assert not evaluate(info("2026-10-28"), NOW, max_business_days=2).ok


def test_stale_build_detected():
    res = evaluate(
        info("2026-10-30", built_at="2026-10-31T08:30:00+00:00"), NOW, max_build_age_hours=30
    )
    assert not res.ok
    assert any("build basi" in p for p in res.problems)


def test_missing_fields_are_problems():
    res = evaluate({"built_at": None, "profile": None}, NOW)
    assert not res.ok and len(res.problems) == 2


def test_weekly_schedule_defaults():
    """Extract tiap Minggu: diam sampai run berikutnya selesai, berbunyi bila run itu terlewat."""
    sunday_run = info("2026-11-06", built_at="2026-11-08T09:00:00+00:00")  # harga s.d. Jumat
    cov = meta(modern_ok="2026-11-05", dibuat="2026-11-08T09:00:00+00:00")
    cov["cakupan_nasional"][0]["tanggal"] = "2026-11-05"

    def problems(now: datetime) -> list[str]:
        res = evaluate(sunday_run, now)
        check_coverage(res, cov, now.astimezone(config.TZ_WIB).date())
        return res.keys

    # Minggu 15 Nov, dan Senin 16 Nov dini hari bila cron terlambat ±10 jam
    assert problems(datetime(2026, 11, 15, 10, 47, tzinfo=UTC)) == []
    assert problems(datetime(2026, 11, 15, 20, 0, tzinfo=UTC)) == []
    # run 15 Nov terlewat: build lebih dari 8 hari, lalu datanya sendiri
    assert problems(datetime(2026, 11, 16, 10, 47, tzinfo=UTC)) == ["build"]
    assert problems(datetime(2026, 11, 19, 10, 47, tzinfo=UTC)) == ["data", "build"]
    assert problems(datetime(2026, 11, 20, 10, 47, tzinfo=UTC)) == [
        "data",
        "build",
        "cakupan:1",
        "cakupan:2",
    ]
    # transform tetap jalan sesuai jadwal walau VPS mati: ketahuan dari umur data
    sunday_run["built_at"] = "2026-11-15T12:00:00+00:00"
    assert problems(datetime(2026, 11, 19, 10, 47, tzinfo=UTC)) == ["data"]


def test_holidays_are_not_business_days():
    # Lebaran 2026: Jumat 20 Mar - Selasa 24 Mar libur/cuti bersama
    hol = load_holidays()
    assert date(2026, 3, 21) in hol and date(2026, 3, 24) in hol
    # Kamis 19 Mar (Nyepi) juga libur; Rabu 18 Mar cuti bersama
    assert business_days_between(date(2026, 3, 17), date(2026, 3, 25), hol) == 1
    assert business_days_between(date(2026, 3, 17), date(2026, 3, 25)) == 6


def test_lebaran_does_not_trigger_stale_alert():
    after_lebaran = datetime(2026, 3, 26, 10, 0, tzinfo=UTC)  # Kamis 26 Mar
    built = "2026-03-26T08:30:00+00:00"
    data = info("2026-03-17", built_at=built)
    res = evaluate(data, after_lebaran, max_business_days=3, holidays=load_holidays())
    assert res.ok, res.problems
    assert res.lag_business_days == 2
    assert not evaluate(data, after_lebaran, max_business_days=3).ok


def meta(modern_ok: str = "2026-12-15", dibuat: str = "2026-12-18T12:00:00+00:00"):
    return {
        "dibuat_pada": dibuat,
        "jenis_pasar": [{"id": 1, "nama": "Pasar Tradisional"}, {"id": 2, "nama": "Pasar Modern"}],
        "cakupan_nasional": [
            {
                "jenis_pasar_id": jp,
                "tanggal": ok,
                "n_provinsi": 32,
                "tanggal_terbaru": "2026-12-17",
                "n_provinsi_terbaru": n,
            }
            for jp, ok, n in ((1, "2026-12-17", 34), (2, modern_ok, 19))
        ],
    }


def test_coverage_drop_detected_per_market():
    """Kejadian nyata: pasar modern 32 -> 19 provinsi sejak Rabu 16 Des 2026."""
    res = Freshness(ok=True)
    check_coverage(res, meta(), date(2026, 12, 17), max_days=2)
    assert res.ok  # 2 hari kerja: bisa jadi hanya terlambat
    check_coverage(res, meta(), date(2026, 12, 18), max_days=2)
    assert res.keys == ["cakupan:2"]
    assert "Pasar Modern menyusut" in res.problems[0] and "19 provinsi" in res.problems[0]


def test_coverage_missing_market_is_problem():
    m = meta()
    m["cakupan_nasional"].pop()
    res = Freshness(ok=True)
    check_coverage(res, m, date(2026, 12, 17))
    assert res.keys == ["cakupan:2"]


def test_site_behind_r2_detected():
    """23-26 Des 2026: situs tertahan 66 jam sementara R2 terus baru."""
    now = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    old = {"dibuat_pada": "2026-12-16T12:00:00+00:00"}
    for site, r2, ok in (
        (meta(), meta(), True),
        (old, meta(), False),
        (old, meta(dibuat="2026-12-18T18:30:00+00:00"), True),  # web belum sempat menyusul
        (httpx.ConnectError("x"), meta(), False),
    ):
        res = Freshness(ok=True)
        check_site(res, r2, site, now)
        assert res.ok is ok


def test_should_notify_only_on_change_or_weekly():
    now = datetime(2026, 12, 18, 11, 0, tzinfo=UTC)
    state = {"keys": ["situs"], "notified_at": "2026-12-17T11:00:00+00:00"}
    assert should_notify(["situs"], None, now) == (True, [])
    assert should_notify(["situs"], state, now) == (False, [])
    assert should_notify(["situs", "cakupan:2"], state, now) == (True, [])
    assert should_notify([], state, now) == (True, ["situs"])
    assert should_notify([], {**state, "keys": []}, now) == (False, [])
    state["notified_at"] = "2026-12-11T11:30:00+00:00"  # cron tidak pernah tepat waktu
    assert should_notify(["situs"], state, now) == (True, [])


@pytest.fixture
def wired(monkeypatch):
    """main() dengan R2, Telegram, dan pemantau luar tiruan."""
    now = datetime.now(UTC)
    today = now.date().isoformat()
    m = meta(modern_ok="2026-01-05", dibuat=now.isoformat())
    m["cakupan_nasional"][0]["tanggal"] = today
    objects = {BUILD_INFO_KEY: info(today, now.isoformat()), SERVING_META_KEY: m}
    sent, pings = [], []

    class Store:
        def __init__(self, cfg):
            pass

        def get_json(self, key):
            return objects[key]

        def list_objects(self, prefix):
            return [k for k in objects if k.startswith(prefix)]

        def put_json(self, key, obj):
            objects[key] = obj

    monkeypatch.setattr(config.R2Config, "from_env", classmethod(lambda cls: None))
    monkeypatch.setattr(storage, "R2Storage", Store)
    monkeypatch.setattr(notify, "send_telegram", lambda text, **kw: sent.append(text) or True)
    monkeypatch.setattr(freshness, "ping_healthcheck", pings.append)
    return objects, sent, pings


def test_main_sends_same_problem_once_then_recovery(wired):
    objects, sent, pings = wired
    assert freshness.main(["--state"]) == 1
    assert freshness.main(["--state"]) == 1  # tetap merah, tetapi tidak berulang di Telegram
    assert len(sent) == 1 and "Harga pasar modern belum lengkap" in sent[0]
    objects[SERVING_META_KEY]["cakupan_nasional"].pop()
    objects[SERVING_META_KEY]["jenis_pasar"].pop()
    assert freshness.main(["--state"]) == 0
    assert len(sent) == 2 and "sudah normal lagi" in sent[1] and "pasar modern" in sent[1]
    assert freshness.main(["--state"]) == 0
    assert len(sent) == 2
    assert pings == [1, 1, 0, 0]


def test_main_error_always_notifies(wired):
    objects, sent, pings = wired
    del objects[BUILD_INFO_KEY]
    assert freshness.main(["--state"]) == freshness.EXIT_ERROR
    assert freshness.main(["--state"]) == freshness.EXIT_ERROR
    assert len(sent) == 2 and STATE_KEY not in objects
    assert pings == [3, 3]


def test_healthcheck_url_never_logged(monkeypatch, caplog):
    monkeypatch.setenv("HEALTHCHECK_URL", "https://hc.test/rahasia")
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        raise httpx.ConnectError(f"gagal {url}")

    monkeypatch.setattr(httpx, "get", fake_get)
    freshness.ping_healthcheck(1)
    freshness.ping_healthcheck(3)
    assert calls == ["https://hc.test/rahasia", "https://hc.test/rahasia/fail"]
    assert "rahasia" not in caplog.text
