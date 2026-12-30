"""Freshness check (F3): apakah data di R2 dan di situs masih segar?

    uv run python -m pihps.freshness [--notify failure|always|never] [--site-url URL] [--state]

Membaca `marts/_build.json` (ditulis pihps.transform saat publish) dan memeriksa:

1. **Data basi**: tanggal harga terbaru nasional pasar tradisional tertinggal lebih dari
   `--max-business-days` (default 8) hari kerja dari hari ini (WIB). Hari kerja = Senin-Jumat
   di luar libur nasional & cuti bersama (seed transform/seeds/hari_libur.csv), jadi libur
   panjang seperti Lebaran tidak memicu peringatan palsu.
2. **Build basi**: build terakhir lebih tua dari `--max-build-age-hours` (default 192 = 8 hari),
   artinya workflow transform tidak berjalan.
3. **Cakupan menyusut**, per jenis pasar: tanggal terakhir yang provinsinya cukup (>= 80% dari
   biasanya, lihat srv_cakupan_nasional) tertinggal lebih dari `--max-coverage-days` (default 10)
   hari kerja.
4. **Situs tertahan** (`--site-url`): `meta.json` yang tayang bukan build yang ada di R2 padahal
   build itu sudah lebih dari 3 jam, atau situs tidak bisa dibuka.

Ambang 1-3 mengikuti extract mingguan (Minggu): tepat sebelum run berikutnya data wajar berumur
5-7 hari kerja, jadi alarm berbunyi beberapa hari setelah satu run terlewat. Transform
punya jadwal sendiri, jadi VPS yang mati terlihat dari umur data, bukan umur build. Run extract
yang gagal sudah mengirim Telegram sendiri saat itu juga.

Dengan `--state`, masalah yang sama tidak dikirim setiap hari: Telegram berbunyi saat ada masalah
baru, saat ada yang pulih, dan sebagai pengingat tiap 7 hari. Run tetap merah selama bermasalah.
Bila env HEALTHCHECK_URL di-set (healthchecks.io), setiap pemeriksaan yang selesai mengirim ping;
layanan itu yang memberi tahu bila ping berhenti, mis. semua cron GitHub mati.

Kode keluar: 0 segar, 1 basi, 3 error (mis. _build.json tidak terbaca).
"""

from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import time
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from pihps.config import TZ_WIB
from pihps.pesan import pesan_freshness, pesan_freshness_error

log = logging.getLogger("freshness")

BUILD_INFO_KEY = "marts/_build.json"
MAX_BUSINESS_DAYS = 8
MAX_BUILD_AGE_HOURS = 8 * 24
MAX_COVERAGE_DAYS = 10
SITE_GRACE_HOURS = 3  # web menyusul transform +-10 menit; antrean runner bisa lebih lama
REMIND_DAYS = 7
SERVING_META_KEY = "serving/meta.json"
STATE_KEY = "monitoring/freshness.json"
EXIT_OK, EXIT_STALE, EXIT_ERROR = 0, 1, 3
HOLIDAYS_CSV = Path(__file__).resolve().parents[2] / "transform/seeds/hari_libur.csv"


def load_holidays(path: Path = HOLIDAYS_CSV) -> set[date]:
    """Tanggal libur nasional + cuti bersama dari seed dbt (kosong bila file tidak ada)."""
    if not path.exists():
        log.warning("seed hari libur %s tidak ada; hanya akhir pekan yang dikecualikan", path)
        return set()
    with path.open() as fh:
        return {date.fromisoformat(r["tanggal"]) for r in csv.DictReader(fh)}


def business_days_between(start: date, end: date, holidays: Collection[date] = ()) -> int:
    """Jumlah hari kerja (Senin-Jumat, bukan libur) di (start, end]. 0 bila end <= start."""
    days = 0
    cur = start
    while cur < end:
        cur += timedelta(days=1)
        if cur.isoweekday() <= 5 and cur not in holidays:
            days += 1
    return days


@dataclass
class Freshness:
    ok: bool
    problems: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)  # identitas masalah, stabil antar hari
    latest_date: date | None = None
    lag_business_days: int | None = None
    build_age_hours: float | None = None

    def add(self, key: str, text: str) -> None:
        self.ok = False
        self.keys.append(key)
        self.problems.append(text)


def check_coverage(
    res: Freshness,
    meta: dict[str, Any],
    today: date,
    *,
    max_days: int = MAX_COVERAGE_DAYS,
    holidays: Collection[date] = (),
) -> None:
    """Jenis pasar yang sudah beberapa hari kerja tidak punya cakupan provinsi yang cukup."""
    nama = {p["id"]: p["nama"] for p in meta["jenis_pasar"]}
    rows = {c["jenis_pasar_id"]: c for c in meta["cakupan_nasional"]}
    for jp, label in nama.items():
        c = rows.get(jp)
        if c is None:
            res.add(f"cakupan:{jp}", f"cakupan {label}: tidak ada tanggal yang cukup")
            continue
        lag = business_days_between(date.fromisoformat(c["tanggal"]), today, holidays)
        if lag > max_days:
            res.add(
                f"cakupan:{jp}",
                f"cakupan {label} menyusut: terakhir cukup {c['tanggal']} "
                f"({c['n_provinsi']} provinsi, {lag} hari kerja lalu, batas {max_days}); "
                f"terbaru {c['tanggal_terbaru']} hanya {c['n_provinsi_terbaru']} provinsi",
            )


def fetch_site_meta(site_url: str, *, attempts: int = 3, wait_s: float = 10.0) -> dict[str, Any]:
    """meta.json yang benar-benar tayang (parameter t melewati cache CDN)."""
    url = f"{site_url.rstrip('/')}/data/{SERVING_META_KEY}"
    for attempt in range(1, attempts + 1):
        try:
            resp = httpx.get(url, params={"t": int(time.time())}, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("situs percobaan %d/%d: %s", attempt, attempts, exc)
            if attempt == attempts:
                raise
            time.sleep(wait_s)
    raise AssertionError("tidak tercapai")


def check_site(
    res: Freshness,
    meta: dict[str, Any],
    site_meta: dict[str, Any] | Exception,
    now: datetime,
    *,
    grace_hours: float = SITE_GRACE_HOURS,
) -> None:
    if isinstance(site_meta, Exception):
        res.add("situs", f"situs tidak bisa diperiksa: {type(site_meta).__name__}: {site_meta}")
        return
    r2, tayang = meta["dibuat_pada"], site_meta.get("dibuat_pada")
    age = (now - datetime.fromisoformat(r2)).total_seconds() / 3600
    if tayang != r2 and age > grace_hours:
        res.add(
            "situs",
            f"situs tertahan: menayangkan build {tayang}, padahal R2 sudah punya build {r2} "
            f"({age:.0f} jam lalu) — cek workflow web",
        )


def should_notify(
    keys: Collection[str], state: dict[str, Any] | None, now: datetime
) -> tuple[bool, list[str]]:
    """(perlu kirim?, masalah yang pulih) dibanding pesan terakhir."""
    prev = set((state or {}).get("keys") or [])
    recovered = sorted(prev - set(keys))
    if recovered or set(keys) - prev:
        return True, recovered
    if not keys:
        return False, []
    last = datetime.fromisoformat(state["notified_at"])  # keys == prev, jadi state pasti ada
    return now - last >= timedelta(days=REMIND_DAYS) - timedelta(hours=12), []


def ping_healthcheck(code: int) -> None:
    """Detak ke pemantau di luar GitHub. URL-nya rahasia: jangan pernah masuk log."""
    url = os.environ.get("HEALTHCHECK_URL")
    if not url:
        log.info("HEALTHCHECK_URL tidak di-set, detak dilewati")
        return
    try:
        resp = httpx.get(url.rstrip("/") + ("/fail" if code == EXIT_ERROR else ""), timeout=20)
        log.info("detak pemantau luar: HTTP %s", resp.status_code)
    except httpx.HTTPError as exc:
        log.error("detak pemantau luar gagal: %s", type(exc).__name__)


def evaluate(
    build_info: dict[str, Any],
    now: datetime,
    *,
    max_business_days: int = MAX_BUSINESS_DAYS,
    max_build_age_hours: float = MAX_BUILD_AGE_HOURS,
    holidays: Collection[date] = (),
) -> Freshness:
    res = Freshness(ok=True)
    today = now.astimezone(TZ_WIB).date()

    latest = (build_info.get("profile") or {}).get("terbaru_nasional_tradisional")
    if latest:
        res.latest_date = date.fromisoformat(str(latest)[:10])
        res.lag_business_days = business_days_between(res.latest_date, today, holidays)
        if res.lag_business_days > max_business_days:
            res.add(
                "data",
                f"data basi: harga nasional pasar tradisional terbaru {res.latest_date} "
                f"({res.lag_business_days} hari kerja lalu, batas {max_business_days})",
            )
    else:
        res.add("data", "tanggal data terbaru tidak tercatat di _build.json")

    built_at = build_info.get("built_at")
    if built_at:
        age = now - datetime.fromisoformat(built_at)
        res.build_age_hours = round(age.total_seconds() / 3600, 1)
        if res.build_age_hours > max_build_age_hours:
            res.add(
                "build",
                f"build basi: transform terakhir {res.build_age_hours} jam lalu "
                f"(batas {max_build_age_hours} jam) — cek workflow transform",
            )
    else:
        res.add("build", "waktu build tidak tercatat di _build.json")

    return res


def format_report(res: Freshness) -> str:
    head = "✅ PIHPS freshness: data segar" if res.ok else "⚠️ PIHPS freshness: perlu dicek"

    def show(v: object) -> str:
        return "-" if v is None else str(v)

    lines = [
        head,
        f"Harga terbaru (nasional, tradisional): {show(res.latest_date)} "
        f"({show(res.lag_business_days)} hari kerja lalu)",
        f"Build terakhir: {show(res.build_age_hours)} jam lalu",
    ]
    lines += [f"• {p}" for p in res.problems]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(
        prog="python -m pihps.freshness", description=__doc__.split("\n")[0]
    )
    ap.add_argument("--max-business-days", type=int, default=MAX_BUSINESS_DAYS)
    ap.add_argument("--max-build-age-hours", type=float, default=MAX_BUILD_AGE_HOURS)
    ap.add_argument("--notify", choices=["failure", "always", "never"], default="failure")
    ap.add_argument("--max-coverage-days", type=int, default=MAX_COVERAGE_DAYS)
    ap.add_argument("--site-url", help="periksa juga situs yang tayang")
    ap.add_argument(
        "--state",
        action="store_true",
        help=f"simpan masalah terakhir di R2 ({STATE_KEY}) supaya tidak dikirim berulang",
    )
    args = ap.parse_args(argv)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # URL Telegram & pemantau berisi token

    from pihps.notify import send_telegram

    now = datetime.now(UTC)
    store = None
    res = None
    state: dict[str, Any] | None = None
    try:
        from pihps.config import R2Config
        from pihps.storage import R2Storage

        store = R2Storage(R2Config.from_env())
        holidays = load_holidays()
        res = evaluate(
            store.get_json(BUILD_INFO_KEY),
            now,
            max_business_days=args.max_business_days,
            max_build_age_hours=args.max_build_age_hours,
            holidays=holidays,
        )
        meta = store.get_json(SERVING_META_KEY)
        check_coverage(
            res,
            meta,
            now.astimezone(TZ_WIB).date(),
            max_days=args.max_coverage_days,
            holidays=holidays,
        )
        if args.site_url:
            try:
                site_meta: dict[str, Any] | Exception = fetch_site_meta(args.site_url)
            except (httpx.HTTPError, ValueError) as exc:
                site_meta = exc
            check_site(res, meta, site_meta, now)
    except Exception as exc:  # noqa: BLE001 - tidak bisa memeriksa = juga harus terdengar
        log.exception("freshness check gagal")
        galat = f"{type(exc).__name__}: {exc}"[:500]
        report = f"❌ PIHPS freshness: tidak bisa diperiksa\n{galat}"
        code = EXIT_ERROR
        res = None
    else:
        report = format_report(res)
        code = EXIT_OK if res.ok else EXIT_STALE

    changed = code != EXIT_OK
    recovered: list[str] = []
    if args.state and res is not None:
        try:
            if store.list_objects(STATE_KEY):
                state = store.get_json(STATE_KEY)
            changed, recovered = should_notify(res.keys, state, now)
            if recovered:
                report += f"\nPulih: {', '.join(recovered)}"
        except Exception:  # noqa: BLE001 - state rusak: lebih baik berulang daripada diam
            log.exception("state freshness tidak terbaca")
            state = None

    print(report)
    if args.notify == "always" or (args.notify == "failure" and changed):
        try:
            if res is None:
                pesan = pesan_freshness_error(galat)
            else:
                pesan = pesan_freshness(
                    res.keys,
                    res.problems,
                    harga_terakhir=res.latest_date,
                    lag=res.lag_business_days,
                    pulih=recovered,
                )
            sent = send_telegram(pesan.teks, tombol=pesan.tombol)
            if sent and args.state and res is not None:
                store.put_json(STATE_KEY, {"keys": res.keys, "notified_at": now.isoformat()})
        except Exception as exc:  # noqa: BLE001
            log.error("notifikasi Telegram gagal: %s", type(exc).__name__)
    elif code != EXIT_OK:
        log.info("masalah yang sama sudah dikirim %s", (state or {}).get("notified_at"))
    ping_healthcheck(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
