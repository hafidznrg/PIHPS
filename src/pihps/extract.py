"""Extractor harian PIHPS -> raw zone di Cloudflare R2.

Jalankan: `uv run python -m pihps.extract` (default: 31 hari terakhir s.d. hari ini, WIB)
          `uv run python -m pihps.extract --start 2017-06-01 --end 2017-12-31` (backfill)
          `uv run python -m pihps.extract --local-dir data/raw` (tanpa R2, untuk dev)

Bawaannya satu request per komoditas (`--per komoditas`): GetGridDataKomoditas memuat nasional,
semua provinsi, dan semua kab/kota sekaligus, jadi satu run ±127 request. `--per wilayah` memakai
GetGridDataDaerah, satu request per wilayah (±685), sebagai cadangan bila endpoint itu berubah.

Respons API disimpan APA ADANYA (byte persis dari server, di-gzip) dengan layout:

    raw/pihps/endpoint=<endpoint>/jenis_pasar=<slug>/ingest_date=YYYY-MM-DD/
        run_id=<YYYYMMDDTHHMMSS>/<level>=<id>.json.gz

Snapshot referensi ditulis di `raw/pihps/endpoint=ref_*/...` dan manifest run di
`raw/pihps/_manifests/ingest_date=YYYY-MM-DD/run_id=<id>/_manifest.json`.
Lihat docs/raw-layout.md.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from pihps import __version__
from pihps.client import (
    PihpsBlocked,
    PihpsClient,
    PihpsError,
    RawResponse,
    grid_daerah_params,
    grid_komoditas_params,
)
from pihps.config import PRICE_TYPES, TZ_WIB, R2Config
from pihps.parse import date_columns, grid_to_rows, is_missing

log = logging.getLogger("extract")

RAW_PREFIX = "raw/pihps"
LEVELS = ("nasional", "provinsi", "kabkota")
NATIONAL_ID = "all"
PER_KOMODITAS, PER_WILAYAH = "komoditas", "wilayah"
GRID_DAERAH, GRID_KOMODITAS = "GetGridDataDaerah", "GetGridDataKomoditas"
GRID_ENDPOINTS = (GRID_DAERAH, GRID_KOMODITAS)
# Kab/kota yang sudah dikenal (seed dbt). Nama di luar daftar ini memicu satu GetRefRegency
# untuk provinsinya, supaya staging tahu id wilayah baru.
REGENCIES_CSV = Path(__file__).resolve().parents[2] / "transform/seeds/wilayah_kabkota_bps.csv"
MIN_INTERVAL_S = 1.5
MAX_SINGLE_CHUNK_DAYS = 31
# Jenis pasar acuan untuk deteksi silent failure (lihat check_silent_failure).
SENTINEL_PRICE_TYPE = 1
# Ambang silent failure kedua (docs/PLAN.md): (gagal + kosong) / request harga, dihitung per
# jenis pasar supaya lonjakan di satu pasar tidak tersamarkan oleh pasar lain.
MAX_EMPTY_OR_FAILED_RATIO = 0.10
EMPTY_COUNTED_LEVELS = ("provinsi", "kabkota")
# Pasar modern & produsen memang jarang terisi di sumber: melewati ambang = peringatan saja.
WARN_ONLY_PRICE_TYPES = (2, 4)
# Nama cek silent failure rasio; dipakai pihps.backfill untuk membedakan "hanya kosong".
RATIO_CHECK = "rasio (gagal + kosong) / request harga"
# Circuit breaker: hentikan run setelah sekian kegagalan beruntun (server menolak/mati,
# atau R2 bermasalah) supaya tidak terus mengirim ratusan request x retry.
MAX_CONSECUTIVE_FAILURES = 10
# Sebelum benar-benar berhenti, run menunggu server pulih lalu melanjutkan (gangguan 9-11 Des
# 2026: HTTP 503 dan koneksi diputus, run lama menyerah dalam 1-3 menit).
OUTAGE_PAUSES_S = (300.0, 900.0, 1800.0)
# Jeda sebelum putaran ulang request yang gagal, dan sebelum mengulang daftar wilayah.
RETRY_WAIT_S = 60.0
# Manifest sementara (status "running") ditulis berkala: run yang mati karena timeout tetap
# menyumbang file yang sudah tersimpan.
CHECKPOINT_EVERY_S = 120.0
# Daftar ini menentukan wilayah yang diminta; kegagalannya tidak bisa ditambal di akhir run.
REGION_ENDPOINTS = ("GetRefProvince", "GetRefRegency")

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_ABORTED = 0, 1, 2, 3


class CircuitOpen(RuntimeError):
    """Terlalu banyak kegagalan beruntun; run dihentikan."""


EXPECTED_PROVINCES = 34
# Jumlah kab/kota per jenis pasar di GetRefRegency (tetap sejak 1 Nov 2026). Daftar yang
# terpotong berarti wilayah tidak pernah diminta, jadi tidak terlihat dari rasio gagal/kosong.
# Perbarui angka ini bila BI memang mengurangi cakupannya.
EXPECTED_REGENCIES = {1: 110, 2: 78, 3: 75, 4: 143}
MIN_REGENCY_RATIO = 0.95
EXPECTED_COMCATS = 31  # 10 kategori + 21 komoditas di GetRefCommodityAndCategory


# --------------------------------------------------------------------------- sink
class Sink(Protocol):
    def put_bytes(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str = ...,
        metadata: dict[str, str] | None = ...,
    ) -> int: ...

    def put_json(self, key: str, obj: Any) -> int: ...


class LocalSink:
    """Tulis ke direktori lokal dengan key yang sama seperti di R2 (untuk dev/test)."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def put_bytes(
        self,
        key: str,
        body: bytes,
        *,
        content_type: str = "application/octet-stream",
        metadata: dict[str, str] | None = None,
    ) -> int:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return len(body)

    def put_json(self, key: str, obj: Any) -> int:
        body = json.dumps(obj, ensure_ascii=False, indent=2, default=str).encode()
        return self.put_bytes(key, body, content_type="application/json")


# ------------------------------------------------------------------ util murni
def split_range(start: date, end: date) -> list[tuple[date, date]]:
    """Rentang <= 31 hari tetap satu potong; lebih dari itu dipecah per bulan kalender.

    Rentang 1 tahun timeout di server (lihat docs/api-notes.md), 1 bulan aman.
    """
    if end < start:
        raise ValueError(f"end ({end}) sebelum start ({start})")
    if (end - start).days + 1 <= MAX_SINGLE_CHUNK_DAYS:
        return [(start, end)]
    chunks: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        next_month = (cur.replace(day=1) + timedelta(days=32)).replace(day=1)
        chunk_end = min(next_month - timedelta(days=1), end)
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def object_key(
    *,
    endpoint: str,
    ingest_date: date,
    run_id: str,
    level: str,
    level_id: str | int,
    jenis_pasar: str | None = None,
    chunk: tuple[date, date] | None = None,
) -> str:
    """Key objek raw. `chunk` hanya diisi bila run dipecah ke beberapa rentang (backfill)."""
    parts = [RAW_PREFIX, f"endpoint={endpoint}"]
    if jenis_pasar:
        parts.append(f"jenis_pasar={jenis_pasar}")
    parts += [f"ingest_date={ingest_date.isoformat()}", f"run_id={run_id}"]
    suffix = f"_{chunk[0]:%Y%m%d}-{chunk[1]:%Y%m%d}" if chunk else ""
    parts.append(f"{level}={level_id}{suffix}.json.gz")
    return "/".join(parts)


def manifest_key(ingest_date: date, run_id: str) -> str:
    return (
        f"{RAW_PREFIX}/_manifests/ingest_date={ingest_date.isoformat()}"
        f"/run_id={run_id}/_manifest.json"
    )


def count_records(payload: dict[str, Any]) -> int:
    """Jumlah record bermakna di `data` (respons kosong PIHPS berbentuk `[{}]`)."""
    data = payload.get("data")
    if not isinstance(data, list):
        return 0
    return sum(1 for rec in data if rec)


def check_silent_failure(payload: dict[str, Any]) -> str | None:
    """Kembalikan alasan bila respons nasional terlihat 'sukses' tapi sebenarnya kosong.

    HTTP 200 dengan `{"data": [{}]}`, tanpa kolom tanggal, atau semua harga kosong
    dianggap gagal: harga nasional pasar tradisional seharusnya selalu ada untuk
    rentang yang memuat minimal satu hari kerja.
    """
    if count_records(payload) == 0:
        return "respons tanpa record"
    try:
        rows = grid_to_rows(payload)
    except (KeyError, ValueError, TypeError) as exc:
        return f"respons tidak bisa diparse: {exc}"
    if not rows:
        return "respons tanpa kolom tanggal"
    if all(r.harga is None for r in rows):
        return f"semua {len(rows)} nilai harga kosong"
    return None


def norm_name(name: Any) -> str:
    """Sama dengan macro dbt norm_name: trim, spasi tunggal, huruf kecil."""
    return " ".join(str(name).split()).lower()


def load_known_regencies(path: Path = REGENCIES_CSV) -> set[tuple[int, str]]:
    """{(provinsi_id, nama ternormalisasi)} dari seed; kosong bila file tidak ada."""
    if not path.exists():
        log.warning("seed kab/kota %s tidak ada; semua nama dianggap baru", path)
        return set()
    with path.open(encoding="utf-8") as fh:
        return {
            (int(r["pihps_provinsi_id"]), norm_name(r["nama_pihps"])) for r in csv.DictReader(fh)
        }


@dataclass
class Coverage:
    """Wilayah yang punya minimal satu harga, dari respons per komoditas."""

    nasional: bool = False
    provinsi: set[str] = field(default_factory=set)
    kabkota: set[tuple[str, str]] = field(default_factory=set)  # (provinsi, kab/kota)

    def add(self, payload: dict[str, Any]) -> list[tuple[str, str]]:
        """Catat wilayah di respons; kembalikan semua (provinsi, kab/kota) yang tertulis."""
        names: list[tuple[str, str]] = []
        prov = ""
        for rec in payload["data"]:
            if not rec:
                continue
            level, name = int(rec["level"]), norm_name(rec["name"])
            priced = any(not is_missing(rec[k]) for k in date_columns(rec))
            if level == 0:
                self.nasional |= priced
            elif level == 1:
                prov = name
                if priced:
                    self.provinsi.add(name)
            else:  # baris kab/kota mengikuti baris provinsinya
                names.append((prov, name))
                if priced:
                    self.kabkota.add((prov, name))
        return names


def git_sha() -> str | None:
    if sha := os.environ.get("GITHUB_SHA"):
        return sha
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=Path(__file__).resolve().parent,
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


# ------------------------------------------------------------------- extractor
@dataclass
class RunParams:
    start: date
    end: date
    price_types: list[int]
    levels: list[str]
    per: str = PER_KOMODITAS

    def as_dict(self) -> dict[str, Any]:
        return {
            "start_date": self.start.isoformat(),
            "end_date": self.end.isoformat(),
            "price_types": {pt: PRICE_TYPES[pt] for pt in self.price_types},
            "levels": self.levels,
            "per": self.per,
            "tipe_laporan": 1,
        }


@dataclass
class Extractor:
    client: PihpsClient
    sink: Sink
    params: RunParams
    run_id: str
    ingest_date: date
    files: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    silent_failures: list[dict[str, Any]] = field(default_factory=list)
    empty_warnings: list[dict[str, Any]] = field(default_factory=list)
    provinces: list[dict[str, Any]] = field(default_factory=list)
    max_empty_ratio: float = MAX_EMPTY_OR_FAILED_RATIO
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES
    expected_regencies: dict[int, int] = field(default_factory=EXPECTED_REGENCIES.copy)
    known_regencies: set[tuple[int, str]] = field(default_factory=load_known_regencies)
    refresh_regencies: bool = False  # ambil GetRefRegency untuk semua provinsi
    comcats: list[dict[str, Any]] = field(default_factory=list)
    blocked: bool = False
    # Default tanpa menunggu (tes); nilai produksi diisi main().
    outage_pauses_s: tuple[float, ...] = ()
    retry_wait_s: float = 0.0
    checkpoint_every_s: float | None = None
    recovered: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    _written: set[str] = field(default_factory=set)
    _consecutive_failures: int = 0
    # (price_type_id, start_date, end_date) -> wilayah berharga; hanya mode per komoditas.
    _coverage: dict[tuple[int, str, str], Coverage] = field(default_factory=dict)
    _regency_names: dict[int, set[tuple[str, str]]] = field(default_factory=dict)
    _last_checkpoint: float = field(default_factory=time.monotonic)

    @property
    def _list_endpoints(self) -> tuple[str, ...]:
        """Referensi yang menentukan request berikutnya (lihat REGION_ENDPOINTS)."""
        if self.params.per == PER_KOMODITAS:
            return ("GetRefCommodityAndCategory",)
        return REGION_ENDPOINTS

    def _record_outcome(self, ok: bool) -> None:
        if ok:
            self._consecutive_failures = 0
            return
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.max_consecutive_failures:
            if self.outage_pauses_s:
                pause, *rest = self.outage_pauses_s
                self.outage_pauses_s = tuple(rest)
                self.warn(
                    f"{self._consecutive_failures} kegagalan beruntun, menunggu server "
                    f"{pause / 60:.0f} menit lalu melanjutkan"
                )
                self.checkpoint(force=True)
                time.sleep(pause)
                self._consecutive_failures = 0
                return
            raise CircuitOpen(
                f"{self._consecutive_failures} kegagalan beruntun, run dihentikan "
                "(server menolak/tidak tersedia atau R2 bermasalah)"
            )

    def checkpoint(self, *, force: bool = False) -> None:
        """Tulis manifest sementara ke key yang sama; manifest akhir menimpanya."""
        if self.checkpoint_every_s is None:
            return
        if not force and time.monotonic() - self._last_checkpoint < self.checkpoint_every_s:
            return
        self._last_checkpoint = time.monotonic()
        try:
            self.sink.put_json(
                manifest_key(self.ingest_date, self.run_id),
                {**self._header("running"), "files": self.files},
            )
            log.info("manifest sementara: %d file", len(self.files))
        except Exception as exc:  # noqa: BLE001 - manifest akhir masih akan ditulis
            log.warning("manifest sementara gagal ditulis: %s", exc)

    def _header(self, status: str) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "ingest_date": self.ingest_date.isoformat(),
            "scraper_version": __version__,
            "git_sha": git_sha(),
            "status": status,
            "started_at": self.started_at.isoformat(),
            "finished_at": None if status == "running" else datetime.now(UTC).isoformat(),
            "params": {
                **self.params.as_dict(),
                "max_empty_ratio": self.max_empty_ratio,
                "max_consecutive_failures": self.max_consecutive_failures,
            },
        }

    # ----------------------------------------------------------- satu request
    def fetch_and_store(
        self,
        *,
        endpoint_name: str,
        api_endpoint: str,
        api_params: dict[str, Any],
        level: str,
        level_id: str | int,
        jenis_pasar: str | None = None,
        chunk: tuple[date, date] | None = None,
        context: dict[str, Any] | None = None,
    ) -> RawResponse | None:
        """Ambil satu respons, simpan apa adanya, catat ke manifest.

        Kegagalan request dicatat, tidak dilempar; hanya CircuitOpen yang bisa keluar.
        """
        key = object_key(
            endpoint=endpoint_name,
            ingest_date=self.ingest_date,
            run_id=self.run_id,
            level=level,
            level_id=level_id,
            jenis_pasar=jenis_pasar,
            chunk=chunk,
        )
        entry: dict[str, Any] = {
            "path": key,
            "endpoint": api_endpoint,
            "jenis_pasar": jenis_pasar,
            "level": level,
            "level_id": level_id,
            **(context or {}),
            "url": None,
            "params": api_params,
            "http_status": None,
            "fetched_at": None,
            "bytes": None,
            "gz_bytes": None,
            "sha256": None,
            "records": None,
            "ok": False,
            "error": None,
        }
        self.files.append(entry)

        if key in self._written:
            entry["path"] = None
            entry["error"] = f"key duplikat dalam satu run: {key}"
            log.error("FAIL %s", entry["error"])
            return None

        raw = self._attempt(entry)
        if raw is None and api_endpoint in self._list_endpoints:
            log.warning("mengulang %s dalam %.0f detik", api_endpoint, self.retry_wait_s)
            time.sleep(self.retry_wait_s)
            raw = self._attempt(entry)
        return raw

    def _attempt(self, entry: dict[str, Any]) -> RawResponse | None:
        """Jalankan request di `entry` dan perbarui hasilnya di tempat."""
        key, api_endpoint, api_params = entry["path"], entry["endpoint"], entry["params"]
        level, level_id = entry["level"], entry["level_id"]
        try:
            raw = self.client.fetch(api_endpoint, api_params)
        except PihpsError as exc:
            entry.update(url=exc.url, http_status=exc.status_code, error=str(exc))
            entry["fetched_at"] = datetime.now(UTC).isoformat()
            log.error("FAIL %s %s=%s: %s", api_endpoint, level, level_id, exc)
            if isinstance(exc, PihpsBlocked):
                self.blocked = True
                raise CircuitOpen(f"{exc}, run dihentikan tanpa mencoba ulang") from exc
            self._record_outcome(False)
            return None

        sha = hashlib.sha256(raw.body).hexdigest()
        gz = gzip.compress(raw.body, mtime=0)
        entry.update(
            url=raw.url,
            http_status=raw.status_code,
            fetched_at=raw.fetched_at.isoformat(),
            bytes=len(raw.body),
            gz_bytes=len(gz),
            sha256=sha,
            records=count_records(raw.payload),
            error=None,
        )
        try:
            self.sink.put_bytes(
                key,
                gz,
                content_type="application/gzip",
                metadata={"sha256": sha, "run-id": self.run_id, "source-url": raw.url[:1024]},
            )
        except Exception as exc:  # noqa: BLE001 - kegagalan upload dicatat, run lanjut
            entry["error"] = f"upload gagal: {type(exc).__name__}: {exc}"
            log.error("FAIL upload %s: %s", key, exc)
            self._record_outcome(False)
            return raw

        self._written.add(key)
        self._record_outcome(True)
        entry["ok"] = True
        if api_endpoint == GRID_KOMODITAS:
            self._note_regions(raw.payload, api_params)
        log.info("OK   %s (%d record, %d B)", key, entry["records"], len(raw.body))
        self.checkpoint()
        return raw

    def retry_failed(self) -> None:
        """Satu putaran ulang di akhir run untuk request yang gagal.

        Daftar wilayah/komoditas yang gagal diambil tidak diulang di sini: isinya sudah
        terlewat, jadi run harus tetap gagal.
        """
        todo = [
            f
            for f in self.files
            if not f["ok"]
            and f["path"]
            and not (f["endpoint"] in self._list_endpoints and f["records"] is None)
        ]
        if not todo:
            return
        log.info("putaran ulang: %d request gagal, dalam %.0f detik", len(todo), self.retry_wait_s)
        self.checkpoint(force=True)
        time.sleep(self.retry_wait_s)
        self._consecutive_failures = 0
        self.outage_pauses_s = ()
        try:
            for entry in todo:
                raw = self._attempt(entry)
                self.recovered += entry["ok"]
                if (
                    raw is not None
                    and entry["endpoint"] == GRID_DAERAH
                    and entry["level"] == "nasional"
                    and entry["params"]["price_type_id"] == SENTINEL_PRICE_TYPE
                ):
                    p = entry["params"]
                    self._sentinel(
                        raw,
                        (date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"])),
                    )
        except CircuitOpen as exc:
            self.warn(f"putaran ulang dihentikan: {exc}")
        log.info("putaran ulang: %d dari %d pulih", self.recovered, len(todo))

    # -------------------------------------------------------------- referensi
    def fetch_refs(self) -> dict[int, dict[int, list[dict[str, Any]]]]:
        """Snapshot referensi. Mengembalikan {price_type_id: {province_id: [regency, ...]}}."""
        for name, ep in [
            ("ref_price_type", "GetRefPriceType"),
            ("ref_commodity", "GetRefCommodityAndCategory"),
        ]:
            raw = self.fetch_and_store(
                endpoint_name=name,
                api_endpoint=ep,
                api_params={},
                level="nasional",
                level_id=NATIONAL_ID,
            )
        if self.params.per == PER_KOMODITAS:
            self.comcats = [c for c in raw.payload["data"] if c and "id" in c] if raw else []
            if len(self.comcats) < EXPECTED_COMCATS:
                self._short_reference(
                    "GetRefCommodityAndCategory",
                    f"{len(self.comcats)} komoditas & kategori, seharusnya {EXPECTED_COMCATS}",
                )

        provinces: list[dict[str, Any]] = []
        if {"provinsi", "kabkota"} & set(self.params.levels):
            raw = self.fetch_and_store(
                endpoint_name="ref_province",
                api_endpoint="GetRefProvince",
                api_params={},
                level="nasional",
                level_id=NATIONAL_ID,
            )
            if raw is not None:
                provinces = [p for p in raw.payload["data"] if p and "id" in p]
                if len(provinces) < EXPECTED_PROVINCES:
                    self._short_reference(
                        "GetRefProvince",
                        f"{len(provinces)} provinsi, seharusnya {EXPECTED_PROVINCES}",
                    )
                elif len(provinces) > EXPECTED_PROVINCES:
                    self.warn(
                        f"GetRefProvince mengembalikan {len(provinces)} provinsi "
                        f"(diharapkan {EXPECTED_PROVINCES})"
                    )
        self.provinces = provinces

        regencies: dict[int, dict[int, list[dict[str, Any]]]] = {}
        if "kabkota" in self.params.levels and self.params.per == PER_WILAYAH:
            for pt in self.params.price_types:
                regencies[pt] = {}
                for prov in provinces:
                    raw = self.fetch_and_store(
                        endpoint_name="ref_regency",
                        api_endpoint="GetRefRegency",
                        api_params={"price_type_id": pt, "ref_prov_id": prov["id"]},
                        level="provinsi",
                        level_id=prov["id"],
                        jenis_pasar=PRICE_TYPES[pt],
                        context={"province_id": prov["id"], "province_name": prov.get("name")},
                    )
                    if raw is not None:
                        regencies[pt][prov["id"]] = [
                            r for r in raw.payload["data"] if r and "id" in r
                        ]
                n = sum(len(regs) for regs in regencies[pt].values())
                expected = self.expected_regencies.get(pt, 0)
                if n < MIN_REGENCY_RATIO * expected:
                    self._short_reference(
                        f"GetRefRegency {PRICE_TYPES[pt]}",
                        f"{n} kab/kota, biasanya {expected}",
                        jenis_pasar=PRICE_TYPES[pt],
                    )
        return regencies

    def _short_reference(self, check: str, reason: str, jenis_pasar: str | None = None) -> None:
        """Daftar referensi menyusut: run ditandai gagal, sisanya tetap diambil."""
        item = {
            "check": f"daftar {check}",
            "jenis_pasar": jenis_pasar,
            "start_date": self.params.start.isoformat(),
            "end_date": self.params.end.isoformat(),
            "reason": reason,
        }
        self.silent_failures.append(item)
        log.error("SILENT FAILURE %s", item)

    # ------------------------------------------------------------------ harga
    def fetch_grids(self, regencies: dict[int, dict[int, list[dict[str, Any]]]]) -> None:
        chunks = split_range(self.params.start, self.params.end)
        chunk_in_name = len(chunks) > 1
        for pt in self.params.price_types:
            slug = PRICE_TYPES[pt]
            for chunk in chunks:
                common = {
                    "endpoint_name": "grid_daerah",
                    "api_endpoint": GRID_DAERAH,
                    "jenis_pasar": slug,
                    "chunk": chunk if chunk_in_name else None,
                }

                def gp(
                    pt: int = pt, chunk: tuple[date, date] = chunk, **ids: Any
                ) -> dict[str, Any]:
                    return grid_daerah_params(
                        price_type_id=pt, start_date=chunk[0], end_date=chunk[1], **ids
                    )

                if "nasional" in self.params.levels:
                    raw = self.fetch_and_store(
                        **common, api_params=gp(), level="nasional", level_id=NATIONAL_ID
                    )
                    if pt == SENTINEL_PRICE_TYPE:
                        self._sentinel(raw, chunk)

                for prov in self.provinces if "provinsi" in self.params.levels else []:
                    self.fetch_and_store(
                        **common,
                        api_params=gp(province_id=prov["id"]),
                        level="provinsi",
                        level_id=prov["id"],
                        context={"province_id": prov["id"], "province_name": prov.get("name")},
                    )

                for prov_id, regs in regencies.get(pt, {}).items():
                    for reg in regs:
                        self.fetch_and_store(
                            **common,
                            api_params=gp(province_id=prov_id, regency_id=reg["id"]),
                            level="kabkota",
                            level_id=reg["id"],
                            context={
                                "province_id": prov_id,
                                "regency_id": reg["id"],
                                "regency_name": reg.get("name"),
                            },
                        )

    def fetch_grids_by_commodity(self) -> None:
        """Satu request per jenis pasar x komoditas; respons memuat semua wilayah."""
        chunks = split_range(self.params.start, self.params.end)
        for pt in self.params.price_types:
            for chunk in chunks:
                for comcat in self.comcats:
                    self.fetch_and_store(
                        endpoint_name="grid_komoditas",
                        api_endpoint=GRID_KOMODITAS,
                        api_params=grid_komoditas_params(
                            price_type_id=pt,
                            comcat_id=comcat["id"],
                            start_date=chunk[0],
                            end_date=chunk[1],
                            show_kota="kabkota" in self.params.levels,
                        ),
                        level="komoditas",
                        level_id=comcat["id"],
                        jenis_pasar=PRICE_TYPES[pt],
                        chunk=chunk if len(chunks) > 1 else None,
                        context={"comcat_name": comcat.get("name")},
                    )

    def _note_regions(self, payload: dict[str, Any], params: dict[str, Any]) -> None:
        pt = params["price_type_id"]
        key = (pt, params["start_date"], params["end_date"])
        names = self._coverage.setdefault(key, Coverage()).add(payload)
        self._regency_names.setdefault(pt, set()).update(names)

    def fetch_new_regencies(self) -> None:
        """Snapshot GetRefRegency hanya untuk provinsi yang memuat kab/kota belum dikenal.

        Respons per komoditas hanya menyebut nama; id-nya dipetakan staging lewat snapshot
        referensi. Biasanya tidak ada nama baru, jadi tidak ada request tambahan.
        """
        prov_by_name = {norm_name(p["name"]): p for p in self.provinces}
        for pt in self.params.price_types:
            new: dict[str, set[str]] = {}
            for prov_name, name in self._regency_names.get(pt, set()):
                prov = prov_by_name.get(prov_name)
                if prov is None or (prov["id"], name) not in self.known_regencies:
                    new.setdefault(prov_name, set()).add(name)
            if new:
                listed = ", ".join(sorted(n for names in new.values() for n in names)[:10])
                self.warn(f"kab/kota belum dikenal di {PRICE_TYPES[pt]}: {listed}")
            wanted = set(prov_by_name) if self.refresh_regencies else set(new)
            for prov_name in sorted(wanted):
                prov = prov_by_name.get(prov_name)
                if prov is None:
                    self.warn(f"provinsi {prov_name!r} tidak ada di GetRefProvince")
                    continue
                self.fetch_and_store(
                    endpoint_name="ref_regency",
                    api_endpoint="GetRefRegency",
                    api_params={"price_type_id": pt, "ref_prov_id": prov["id"]},
                    level="provinsi",
                    level_id=prov["id"],
                    jenis_pasar=PRICE_TYPES[pt],
                    context={"province_id": prov["id"], "province_name": prov.get("name")},
                )

    def _sentinel(self, raw: RawResponse | None, chunk: tuple[date, date]) -> None:
        if raw is None:
            return  # sudah tercatat sebagai file gagal
        if reason := check_silent_failure(raw.payload):
            item = {
                "check": f"grid_daerah nasional {PRICE_TYPES[SENTINEL_PRICE_TYPE]}",
                "start_date": chunk[0].isoformat(),
                "end_date": chunk[1].isoformat(),
                "reason": reason,
            }
            self.silent_failures.append(item)
            log.error("SILENT FAILURE %s", item)

    def _coverage_quality(self) -> dict[str, Any]:
        """Padanan `_grid_quality` untuk mode per komoditas.

        Wilayah tanpa data tidak muncul di respons, jadi "kosong" = provinsi & kab/kota yang
        biasanya ada tetapi tidak punya satu harga pun di semua komoditas pada rentang itu.
        """
        periods = [
            (s.isoformat(), e.isoformat())
            for s, e in split_range(self.params.start, self.params.end)
        ]
        missing_by_level = {lv: 0 for lv in LEVELS}
        missing_by_price_type: dict[str, int] = {}
        regencies: dict[str, int] = {}
        total = 0
        for pt in self.params.price_types:
            slug = PRICE_TYPES[pt]
            expected = {
                "provinsi": EXPECTED_PROVINCES,
                "kabkota": self.expected_regencies.get(pt, 0),
            }
            expected = {lv: n for lv, n in expected.items() if lv in self.params.levels}
            missing = 0
            for start, end in periods:
                cov = self._coverage.get((pt, start, end), Coverage())
                if not cov.nasional:
                    missing_by_level["nasional"] += 1
                    if pt == SENTINEL_PRICE_TYPE:
                        item = {
                            "check": f"grid_komoditas nasional {slug}",
                            "start_date": start,
                            "end_date": end,
                            "reason": "tidak ada harga nasional di semua komoditas",
                        }
                        self.silent_failures.append(item)
                        log.error("SILENT FAILURE %s", item)
                for lv, n in expected.items():
                    gap = max(0, n - len(getattr(cov, lv)))
                    missing_by_level[lv] += gap
                    missing += gap
            n_regions = sum(expected.values()) * len(periods)
            total += n_regions
            missing_by_price_type[slug] = missing
            if "kabkota" in self.params.levels:
                covs = [c for (p, _, _), c in self._coverage.items() if p == pt]
                regencies[slug] = len(set().union(*(c.kabkota for c in covs)))
            if n_regions and missing / n_regions > self.max_empty_ratio:
                self._report_ratio(
                    pt,
                    f"{slug}: {missing} dari {n_regions} wilayah tanpa harga = "
                    f"{missing / n_regions:.1%} > {self.max_empty_ratio:.0%}",
                )
        n_missing = sum(missing_by_price_type.values())
        return {
            "grid_empty_by_level": missing_by_level,
            "grid_empty_by_price_type": missing_by_price_type,
            "empty_or_failed_ratio": round(n_missing / total, 4) if total else 0.0,
            "regencies_by_price_type": regencies,
        }

    def _report_ratio(self, pt: int, reason: str) -> None:
        item = {
            "check": RATIO_CHECK,
            "jenis_pasar": PRICE_TYPES[pt],
            "start_date": self.params.start.isoformat(),
            "end_date": self.params.end.isoformat(),
            "reason": reason,
        }
        if pt in WARN_ONLY_PRICE_TYPES:
            self.empty_warnings.append(item)
            self.warn(f"banyak respons kosong, {reason}")
        else:
            self.silent_failures.append(item)
            log.error("SILENT FAILURE %s", item)

    def _grid_quality(self) -> dict[str, Any]:
        """Aturan silent failure kedua: (gagal + kosong) / request harga > 10% per jenis pasar.

        "Kosong" = HTTP 200 dan tersimpan, tetapi tanpa record, dihitung di level provinsi
        dan kab/kota. "Gagal" = request harga yang gagal di level mana pun. Pasar modern &
        produsen (`WARN_ONLY_PRICE_TYPES`) hanya menghasilkan peringatan; request yang gagal
        tetap menggagalkan run lewat `failed_files`.
        """
        grid = [f for f in self.files if f["endpoint"] == GRID_DAERAH]
        empty_by_level = {
            lv: sum(1 for f in grid if f["level"] == lv and f["ok"] and f["records"] == 0)
            for lv in LEVELS
        }
        n_failed = sum(1 for f in grid if not f["ok"])
        n_empty = sum(empty_by_level[lv] for lv in EMPTY_COUNTED_LEVELS)
        ratio = (n_failed + n_empty) / len(grid) if grid else 0.0
        empty_by_price_type: dict[str, int] = {}
        for pt in self.params.price_types:
            slug = PRICE_TYPES[pt]
            sub = [f for f in grid if f["jenis_pasar"] == slug]
            failed = sum(1 for f in sub if not f["ok"])
            empty = sum(
                1
                for f in sub
                if f["level"] in EMPTY_COUNTED_LEVELS and f["ok"] and f["records"] == 0
            )
            empty_by_price_type[slug] = empty
            sub_ratio = (failed + empty) / len(sub) if sub else 0.0
            if sub_ratio <= self.max_empty_ratio:
                continue
            self._report_ratio(
                pt,
                f"{slug}: {failed} gagal + {empty} kosong dari {len(sub)} request = "
                f"{sub_ratio:.1%} > {self.max_empty_ratio:.0%}",
            )
        regencies_by_price_type: dict[str, int] = {}
        for f in self.files:
            if f["endpoint"] == "GetRefRegency" and f["ok"]:
                slug = f["jenis_pasar"]
                regencies_by_price_type[slug] = regencies_by_price_type.get(slug, 0) + (
                    f["records"] or 0
                )
        return {
            "grid_empty_by_level": empty_by_level,
            "grid_empty_by_price_type": empty_by_price_type,
            "empty_or_failed_ratio": round(ratio, 4),
            "regencies_by_price_type": regencies_by_price_type,
        }

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        log.warning(msg)

    # -------------------------------------------------------------------- run
    def run(self) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            regencies = self.fetch_refs()
            if self.params.per == PER_KOMODITAS:
                self.fetch_grids_by_commodity()
            else:
                self.fetch_grids(regencies)
            self.retry_failed()
            # Setelah putaran ulang, supaya nama dari respons yang baru pulih ikut diperiksa.
            if self.params.per == PER_KOMODITAS and not self.blocked:
                if self.refresh_regencies or "kabkota" in self.params.levels:
                    self.fetch_new_regencies()
        except CircuitOpen as exc:
            log.error("CIRCUIT BREAKER: %s", exc)
            self.warn(f"run berhenti: {exc}")
            aborted = True
        except Exception as exc:  # noqa: BLE001 - bug tak terduga tetap menghasilkan manifest
            log.exception("run berhenti karena error tak terduga")
            self.warn(f"run berhenti: {type(exc).__name__}: {exc}")
            aborted = True
        else:
            aborted = False

        grid = [f for f in self.files if f["endpoint"] in GRID_ENDPOINTS]
        if self.blocked or (aborted and self.params.per == PER_KOMODITAS):
            # Cakupan run yang terpotong tidak berarti apa-apa; penyebabnya sudah dilaporkan.
            quality = {
                "grid_empty_by_level": {},
                "grid_empty_by_price_type": {},
                "empty_or_failed_ratio": 0.0,
                "regencies_by_price_type": {},
            }
        elif self.params.per == PER_WILAYAH:
            quality = self._grid_quality()
        else:
            quality = self._coverage_quality()
        failed = [f for f in self.files if not f["ok"]]
        status = "failed" if (failed or self.silent_failures or aborted) else "success"
        return {
            **self._header(status),
            "summary": {
                "requests_total": len(self.files),
                "http_attempts": self.client.n_requests,
                "succeeded": len(self.files) - len(failed),
                "failed": len(failed),
                "recovered": self.recovered,
                "records_total": sum(f["records"] or 0 for f in self.files),
                "bytes_total": sum(f["bytes"] or 0 for f in self.files),
                "duration_s": round(time.monotonic() - t0, 1),
                "silent_failures": len(self.silent_failures),
                "aborted": aborted or self.blocked,
                "blocked": self.blocked,
                "grid_requests": len(grid),
                "grid_failed": sum(1 for f in grid if not f["ok"]),
                **quality,
                "by_endpoint": _count_by(self.files),
            },
            "silent_failures": self.silent_failures,
            "empty_warnings": self.empty_warnings,
            "warnings": self.warnings,
            "failed_files": [
                {k: f[k] for k in ("endpoint", "jenis_pasar", "level", "level_id", "error")}
                for f in failed
            ],
            "files": self.files,
        }


def _count_by(files: Iterable[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for f in files:
        name = f"{f['endpoint']}/{f['jenis_pasar'] or '-'}/{f['level']}"
        bucket = out.setdefault(name, {"ok": 0, "failed": 0})
        bucket["ok" if f["ok"] else "failed"] += 1
    return out


# ----------------------------------------------------------------- pelaporan
def to_telegram_html(report: str) -> str:
    """Escape teks (error/nama wilayah bisa memuat `<` atau `&`) lalu tebalkan baris judul."""
    head, _, rest = html.escape(report, quote=False).partition("\n")
    return f"<b>{head}</b>\n{rest}"


def format_report(manifest: dict[str, Any], manifest_location: str) -> str:
    s = manifest["summary"]
    p = manifest["params"]
    icon = "✅" if manifest["status"] == "success" else "❌"
    lines = [
        f"{icon} PIHPS extract {manifest['run_id']} ({manifest['status']})",
        f"Rentang {p['start_date']} → {p['end_date']}",
        f"{s['succeeded']}/{s['requests_total']} request OK, {s['failed']} gagal, "
        f"{s['records_total']} record, {s['duration_s']}s",
        f"Harga: {s['grid_requests']} request, kosong {s['grid_empty_by_level']}, "
        f"rasio gagal+kosong {s['empty_or_failed_ratio']:.1%}",
    ]
    if s.get("blocked"):
        lines.insert(1, "⛔ Diblokir BI: run berhenti pada penolakan pertama, coba lagi di jadwal")
    if s.get("recovered"):
        lines.append(f"Pulih di putaran ulang: {s['recovered']} request")
    if s["regencies_by_price_type"]:
        lines.append(f"Kab/kota: {s['regencies_by_price_type']}")
    for sf in manifest["silent_failures"]:
        lines.append(f"⚠️ silent failure: {sf['check']} {sf['start_date']}: {sf['reason']}")
    for w in manifest["warnings"][:5]:
        lines.append(f"⚠️ {w}")
    for f in manifest["failed_files"][:10]:
        lines.append(
            f"• {f['endpoint']} {f['jenis_pasar'] or ''} {f['level']}={f['level_id']}: "
            f"{(f['error'] or '')[:100]}"
        )
    if len(manifest["failed_files"]) > 10:
        lines.append(f"… dan {len(manifest['failed_files']) - 10} lainnya")
    lines.append(f"Manifest: {manifest_location}")
    return "\n".join(lines)


# ----------------------------------------------------------------------- CLI
def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


def _parse_price_types(s: str) -> list[int]:
    ids = [int(x) for x in s.split(",") if x.strip()]
    unknown = [i for i in ids if i not in PRICE_TYPES]
    if unknown or not ids:
        raise argparse.ArgumentTypeError(f"price_type_id tidak dikenal: {unknown or s!r}")
    return ids


def _parse_levels(s: str) -> list[str]:
    levels = [x.strip() for x in s.split(",") if x.strip()]
    unknown = [lv for lv in levels if lv not in LEVELS]
    if unknown or not levels:
        raise argparse.ArgumentTypeError(f"level tidak dikenal: {unknown or s!r}")
    return levels


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m pihps.extract", description=__doc__.split("\n")[0])
    ap.add_argument("--start", type=_parse_date, help="YYYY-MM-DD (default: end - days + 1)")
    ap.add_argument("--end", type=_parse_date, help="YYYY-MM-DD (default: hari ini, WIB)")
    ap.add_argument(
        "--days", type=int, default=MAX_SINGLE_CHUNK_DAYS, help="panjang rentang default (hari)"
    )
    ap.add_argument(
        "--price-types",
        type=_parse_price_types,
        default=list(PRICE_TYPES),
        help="price_type_id dipisah koma (default: 1,2,3,4)",
    )
    ap.add_argument(
        "--levels",
        type=_parse_levels,
        default=list(LEVELS),
        help="nasional,provinsi,kabkota (default: semua)",
    )
    ap.add_argument(
        "--per",
        choices=[PER_KOMODITAS, PER_WILAYAH],
        default=PER_KOMODITAS,
        help="satu request per komoditas (default) atau per wilayah (cadangan, 5x lebih banyak)",
    )
    ap.add_argument(
        "--refresh-regencies",
        action="store_true",
        help="ambil ulang daftar kab/kota semua provinsi (+34 request per jenis pasar)",
    )
    ap.add_argument("--local-dir", type=Path, help="tulis ke direktori lokal, bukan R2 (untuk dev)")
    ap.add_argument(
        "--min-interval",
        type=float,
        default=MIN_INTERVAL_S,
        help=f"jeda minimum antar-request, detik (>= {MIN_INTERVAL_S})",
    )
    ap.add_argument(
        "--max-empty-ratio",
        type=float,
        default=MAX_EMPTY_OR_FAILED_RATIO,
        help="ambang (gagal + kosong) / request harga per jenis pasar sebelum run dianggap gagal "
        f"(default {MAX_EMPTY_OR_FAILED_RATIO}; backfill memakai nilai lebih longgar). "
        "Pasar modern & produsen: peringatan saja",
    )
    ap.add_argument(
        "--max-consecutive-failures",
        type=int,
        default=MAX_CONSECUTIVE_FAILURES,
        help=f"circuit breaker: hentikan run setelah N kegagalan beruntun "
        f"(default {MAX_CONSECUTIVE_FAILURES}, exit code {EXIT_ABORTED})",
    )
    ap.add_argument(
        "--manifest-out",
        type=Path,
        default=Path("extract_manifest.json"),
        help="salinan lokal manifest (untuk artifact CI)",
    )
    ap.add_argument(
        "--notify",
        choices=["failure", "always", "never"],
        default="failure",
        help="kirim ringkasan ke Telegram (default: hanya saat gagal; workflow terjadwal: always)",
    )
    return ap


def resolve_range(
    start: date | None, end: date | None, days: int, today: date
) -> tuple[date, date]:
    end = end or today
    start = start or end - timedelta(days=days - 1)
    if start > end:
        raise ValueError(f"--start ({start}) setelah --end ({end})")
    return start, end


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = build_arg_parser().parse_args(argv)
    if not 0 <= args.max_empty_ratio <= 1 or args.max_consecutive_failures < 1:
        log.error("--max-empty-ratio harus 0..1 dan --max-consecutive-failures >= 1")
        return EXIT_USAGE
    if args.min_interval < MIN_INTERVAL_S:
        log.error("--min-interval minimal %.1f detik (sopan ke server)", MIN_INTERVAL_S)
        return EXIT_USAGE

    now = datetime.now(TZ_WIB)
    run_id = now.strftime("%Y%m%dT%H%M%S")
    try:
        start, end = resolve_range(args.start, args.end, args.days, now.date())
    except ValueError as exc:
        log.error("%s", exc)
        return EXIT_USAGE
    params = RunParams(start, end, args.price_types, args.levels, args.per)

    if args.local_dir:
        sink: Sink = LocalSink(args.local_dir)
        location_prefix = f"{args.local_dir}/"
    else:
        from pihps.storage import R2Storage

        cfg = R2Config.from_env()
        sink = R2Storage(cfg)
        location_prefix = f"r2://{cfg.bucket}/"

    log.info("run_id=%s rentang %s → %s, params=%s", run_id, start, end, params.as_dict())
    with PihpsClient(min_interval=args.min_interval) as client:
        manifest = Extractor(
            client,
            sink,
            params,
            run_id,
            now.date(),
            max_empty_ratio=args.max_empty_ratio,
            refresh_regencies=args.refresh_regencies,
            max_consecutive_failures=args.max_consecutive_failures,
            outage_pauses_s=OUTAGE_PAUSES_S,
            retry_wait_s=RETRY_WAIT_S,
            checkpoint_every_s=CHECKPOINT_EVERY_S,
        ).run()

    mkey = manifest_key(now.date(), run_id)
    manifest_ok = True
    try:
        sink.put_json(mkey, manifest)
    except Exception as exc:  # noqa: BLE001
        log.error("gagal menulis manifest ke %s: %s", mkey, exc)
        manifest_ok = False
    args.manifest_out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str))

    report = format_report(manifest, location_prefix + mkey)
    print(report)
    summary = {k: v for k, v in manifest["summary"].items() if k != "by_endpoint"}
    log.info("summary %s", json.dumps(summary, ensure_ascii=False))
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary_path, "a") as fh:
            fh.write(f"## PIHPS extract\n\n```\n{report}\n```\n")

    ok = manifest["status"] == "success" and manifest_ok
    if args.notify == "always" or (args.notify == "failure" and not ok):
        from pihps.notify import send_telegram
        from pihps.pesan import acuan_tayang, pesan_extract

        try:
            acuan = None if args.local_dir else acuan_tayang(sink)
            pesan = pesan_extract(manifest, acuan=acuan)
            sent = send_telegram(pesan.teks, tombol=pesan.tombol)
            log.info("notifikasi Telegram %s", "terkirim" if sent else "TIDAK terkirim")
        except Exception as exc:  # noqa: BLE001 - notifikasi tidak boleh mengubah exit code
            log.error("notifikasi Telegram gagal: %s", exc)
    if manifest["summary"]["aborted"]:
        return EXIT_ABORTED
    return EXIT_OK if ok else EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
