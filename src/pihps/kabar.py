"""Kabar harga mingguan ke Telegram, dikirim setelah situs terbit (job `kabar` di workflow web).

- Ada harga yang lebih baru daripada kabar terakhir: kirim bahan yang paling turun & naik.
- Tidak ada, dan `--jadwal`: sebutkan sebabnya. Tanpa manifest extract dalam 2 hari terakhir
  berarti VPS mati; ini tanda tercepat, alarm freshness baru berbunyi setelah 8 hari kerja.
  Extract yang gagal sudah mengirim pesannya sendiri, jadi tidak diulang di sini.

Kabar terakhir dicatat di R2 (monitoring/kabar.json), supaya build ulang tidak mengirim dua kali.

    uv run python -m pihps.kabar --jadwal
    uv run python -m pihps.kabar --cetak     # tampilkan saja, tanpa mengirim dan mencatat
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from pihps.config import TZ_WIB
from pihps.pesan import Pesan, kabar_harga, nama_bahan, nama_pasar, tanpa_harga_baru

log = logging.getLogger("kabar")

STATE_KEY = "monitoring/kabar.json"
MANIFEST_PREFIX = "raw/pihps/_manifests/"
FAKTA_PREFIX = "marts/fct_harga_harian"
MANIFEST_DAYS = 2


def manifest_terbaru(store: Any, hari_ini: date) -> dict[str, Any] | None:
    """Manifest extract terakhir dalam MANIFEST_DAYS hari; None bila tidak ada."""
    for mundur in range(MANIFEST_DAYS):
        prefix = f"{MANIFEST_PREFIX}ingest_date={hari_ini - timedelta(days=mundur)}/"
        if keys := sorted(o["Key"] for o in store.list_objects(prefix)):
            return store.get_json(keys[-1])
    return None


def harga_janggal(
    store: Any, meta: dict[str, Any], sejak: date
) -> tuple[list[dict[str, Any]], set[str]]:
    """(harga setelah `sejak` yang ditandai pencilan, komoditas yang perubahannya tercemar).

    Rata-rata nasional dari BI ikut memuat salah input daerah: 30 Des 2026 satu harga di Nunukan
    (58.050, biasanya 17.300) mengubah beras super I dari +0,4% menjadi +2,5%. Tercemar = ada
    pencilan di pasar tradisional pada tanggal acuan atau tanggal pembandingnya (>= 7 hari lalu)."""
    import duckdb

    acuan = date.fromisoformat(meta["tanggal_acuan"])
    bahan = {k["id"]: k["nama"] for k in meta["komoditas"] if k["tipe"] != "kategori"}
    wilayah = {w["kode"]: w["nama"] for w in meta["wilayah"] if w["level"] == "kabkota"}
    pasar = {p["id"]: p["slug"] for p in meta["jenis_pasar"]}
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for tahun in range(min(sejak, acuan - timedelta(days=30)).year, acuan.year + 1):
            for o in store.list_objects(f"{FAKTA_PREFIX}/tahun={tahun}/"):
                path = Path(tmp) / f"{len(files)}.parquet"
                store.download_file(o["Key"], str(path))
                files.append(path.as_posix())
        if not files:
            return [], set()
        with duckdb.connect() as con:
            rows = con.execute(
                """
                select komoditas_id, kode_wilayah, jenis_pasar_id, harga, harga_median_sekitar
                from read_parquet(?, hive_partitioning = false)
                where is_outlier and tanggal > ? and harga > 0 and harga_median_sekitar > 0
                qualify row_number() over (
                    partition by komoditas_id, kode_wilayah, jenis_pasar_id order by tanggal desc
                ) = 1
                order by abs(ln(harga / harga_median_sekitar)) desc, kode_wilayah, komoditas_id
                """,
                [files, sejak],
            ).fetchall()
            tercemar = con.execute(
                """
                with f as (
                    select * from read_parquet(?, hive_partitioning = false)
                    where jenis_pasar_id = 1
                ),
                pembanding as (
                    select max(tanggal) as tanggal from f
                    where kode_wilayah = 'nasional' and tanggal <= ?
                )
                select distinct komoditas_id from f
                where is_outlier and (tanggal = ? or tanggal = (select tanggal from pembanding))
                """,
                [files, acuan - timedelta(days=7), acuan],
            ).fetchall()
    janggal = [
        {
            "bahan": nama_bahan(bahan[k], awal_kalimat=False),
            "wilayah": wilayah[w],
            "pasar": nama_pasar(pasar[p]),
            "harga": harga,
            "biasanya": median,
        }
        for k, w, p, harga, median in rows
        if k in bahan and w in wilayah  # tanpa kategori & rata-rata provinsi yang ikut tercemar
    ]
    return janggal, {k for (k,) in tercemar}


def susun(store: Any, hari_ini: date, *, jadwal: bool) -> tuple[Pesan | None, str]:
    """(pesan atau None bila tidak perlu, tanggal acuan yang sekarang tayang)."""
    meta = store.get_json("serving/meta.json")
    acuan = meta["tanggal_acuan"]
    state = store.get_json(STATE_KEY) if store.list_objects(STATE_KEY) else {}
    terakhir = state.get("tanggal_acuan")
    manifest = manifest_terbaru(store, hari_ini)

    if terakhir and acuan <= terakhir:
        if not jadwal:
            log.info("harga per %s sudah dikabarkan", acuan)
            return None, acuan
        if manifest and manifest["status"] != "success":
            log.info("extract %s gagal dan sudah mengirim pesannya sendiri", manifest["run_id"])
            return None, acuan
        ada = manifest is not None
        return tanpa_harga_baru(acuan, ada_pengambilan=ada, hari_ini=hari_ini), acuan

    sejak = date.fromisoformat(terakhir or acuan) - timedelta(days=0 if terakhir else 7)
    try:
        janggal, tercemar = harga_janggal(store, meta, sejak)
    except Exception:  # noqa: BLE001 - hanya pelengkap; kabar harga tetap dikirim
        log.exception("harga janggal tidak terbaca")
        janggal, tercemar = [], set()
    kurang = None
    if manifest and manifest["summary"]["failed"]:
        kurang = (manifest["summary"]["failed"], manifest["summary"]["requests_total"])
    nasional = store.get_json("serving/wilayah/nasional.json")
    return kabar_harga(meta, nasional, janggal=janggal, tercemar=tercemar, kurang=kurang), acuan


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # URL Telegram berisi token
    ap = argparse.ArgumentParser(prog="python -m pihps.kabar", description=__doc__.split("\n")[0])
    ap.add_argument(
        "--jadwal", action="store_true", help="run mingguan: kabari juga bila tidak ada harga baru"
    )
    ap.add_argument("--cetak", action="store_true", help="tampilkan saja, tanpa mengirim")
    args = ap.parse_args(argv)

    from pihps.config import R2Config
    from pihps.notify import send_telegram
    from pihps.storage import R2Storage

    store = R2Storage(R2Config.from_env())
    now = datetime.now(UTC)
    pesan, acuan = susun(store, now.astimezone(TZ_WIB).date(), jadwal=args.jadwal)
    if pesan is None:
        return 0
    print(pesan.teks)
    if args.cetak:
        return 0
    if not send_telegram(pesan.teks, tombol=pesan.tombol):
        return 1
    store.put_json(STATE_KEY, {"tanggal_acuan": acuan, "dikirim_pada": now.isoformat()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
