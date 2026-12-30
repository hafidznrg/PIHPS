"""Isi pesan Telegram: "Kabar harga" untuk pesan mingguan, "Poin utama" untuk masalah.

Pembacanya anggota grup, bukan log: sebut apa yang terjadi, dampaknya, dan yang perlu dilakukan.
Istilah teknis hanya di detail yang terlipat. Laporan teknis lengkap (`format_report` di tiap
modul) tetap dicetak ke log dan step summary. Mockup: mockups/pesan-bot.html.
"""

from __future__ import annotations

import html
import logging
import os
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pihps.config import PRICE_TYPES, SITE_URL

log = logging.getLogger(__name__)

HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
BULAN = (
    "Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember"
).split()
MAX_PESAN = 3900  # batas Telegram 4096; dipotong di detail supaya tag HTML tetap utuh
AMBANG_PCT = 1.5  # perubahan di bawah ini cukup disebut jumlah bahannya
MAX_PER_ARAH = 3

# Nama pendek, sama dengan yang tampil di situs (web/src/lib/nama.ts).
BUANG = re.compile(r" (Kualitas|Ras Segar|Ukuran Sedang|Bermerk|Goreng|Pasir)\b")
KOMODITAS = {
    "cat_1": "beras",
    "cat_2": "daging ayam",
    "cat_3": "daging sapi",
    "cat_4": "telur ayam",
    "cat_5": "bawang merah",
    "cat_6": "bawang putih",
    "cat_7": "cabai merah",
    "cat_8": "cabai rawit",
    "cat_9": "minyak goreng",
    "cat_10": "gula pasir",
    "com_1": "beras bawah I",
    "com_2": "beras bawah II",
    "com_3": "beras medium I",
    "com_4": "beras medium II",
    "com_5": "beras super I",
    "com_6": "beras super II",
    "com_7": "daging ayam",
    "com_8": "daging sapi 1",
    "com_9": "daging sapi 2",
    "com_10": "telur ayam",
    "com_11": "bawang merah",
    "com_12": "bawang putih",
    "com_13": "cabai merah besar",
    "com_14": "cabai merah keriting",
    "com_15": "cabai rawit hijau",
    "com_16": "cabai rawit merah",
    "com_17": "minyak curah",
    "com_18": "minyak kemasan 1",
    "com_19": "minyak kemasan 2",
    "com_20": "gula premium",
    "com_21": "gula lokal",
}


@dataclass
class Pesan:
    teks: str
    tombol: list[tuple[str, str]] = field(default_factory=list)


# --------------------------------------------------------------- format dasar
def tanggal(d: date | str, *, hari: bool = True, pendek: bool = True) -> str:
    d = date.fromisoformat(d[:10]) if isinstance(d, str) else d
    bulan = BULAN[d.month - 1][:3] if pendek else BULAN[d.month - 1]
    teks = f"{d.day} {bulan} {d.year}"
    return f"{HARI[d.weekday()]}, {teks}" if hari else teks


def ribuan(n: float) -> str:
    return f"{round(n):,}".replace(",", ".")


def persen(p: float) -> str:
    return f"{'−' if p < 0 else '+'}{abs(p):.1f}%".replace(".", ",")


def nama_bahan(nama: str, *, awal_kalimat: bool = True) -> str:
    """`Beras Kualitas Medium I` -> `Beras medium I`; angka Romawi tetap kapital."""
    kata = [
        k if re.fullmatch(r"[IVX]+", k) or (i == 0 and awal_kalimat) else k.lower()
        for i, k in enumerate(BUANG.sub("", nama).split())
    ]
    return " ".join(kata)


def nama_pasar(slug: str | None) -> str:
    return (slug or "").replace("_", " ")


def gabung(items: Iterable[str], maks: int = 4) -> str:
    """`a, b, dan c`; sisanya disebut jumlahnya."""
    items = list(items)
    if len(items) > maks:
        return f"{', '.join(items[:maks])}, dan {len(items) - maks} lainnya"
    if len(items) < 3:
        return " dan ".join(items)
    return f"{', '.join(items[:-1])}, dan {items[-1]}"


def minggu_berikutnya(d: date) -> date:
    """Jadwal extract berikutnya (tiap Minggu) setelah tanggal d."""
    return d + timedelta(days=7 - d.isoweekday() % 7)


def esc(s: object) -> str:
    return html.escape(str(s), quote=False)


def poin(
    judul: str,
    fakta: Iterable[tuple[str, str]],
    *,
    penutup: str | None = None,
    detail: Iterable[str] = (),
    tombol: list[tuple[str, str]] | None = None,
) -> Pesan:
    """Judul tebal, fakta berlabel, kalimat penutup, lalu detail teknis yang terlipat."""
    teks = f"<b>{esc(judul)}</b>\n\n"
    teks += "\n".join(f"<b>{esc(label)}:</b> {esc(isi[:300])}" for label, isi in fakta)
    if penutup:
        teks += f"\n\n{esc(penutup)}"
    isi_detail = "\n".join(detail)
    while len(esc(isi_detail)) > max(0, MAX_PESAN - len(teks) - 80):
        isi_detail = isi_detail[: len(isi_detail) * 3 // 4]
    if isi_detail:
        teks += f"\n\n<blockquote expandable><b>Detail teknis</b>\n{esc(isi_detail)}</blockquote>"
    return Pesan(teks, tombol or [])


def tombol_situs() -> list[tuple[str, str]]:
    return [("Buka situs", SITE_URL)]


def tombol_run() -> list[tuple[str, str]]:
    """Tautan run GitHub Actions; kosong di luar GitHub (mis. VPS)."""
    e = os.environ
    if not (e.get("GITHUB_RUN_ID") and e.get("GITHUB_REPOSITORY")):
        return []
    server = e.get("GITHUB_SERVER_URL", "https://github.com")
    return [("Lihat run", f"{server}/{e['GITHUB_REPOSITORY']}/actions/runs/{e['GITHUB_RUN_ID']}")]


def acuan_tayang(store: Any) -> str | None:
    """Tanggal harga yang sekarang dipakai situs; None bila tidak terbaca (hanya pelengkap)."""
    try:
        return store.get_json("serving/meta.json")["tanggal_acuan"]
    except Exception as exc:  # noqa: BLE001
        log.warning("tanggal acuan situs tidak terbaca: %s", type(exc).__name__)
        return None


def _situs_tetap(acuan: str | None) -> str:
    return f"harga di situs tetap per {tanggal(acuan)}" if acuan else "harga di situs tidak berubah"


# -------------------------------------------------------------- kabar mingguan
def kabar_harga(
    meta: dict[str, Any],
    nasional: dict[str, Any],
    *,
    janggal: list[dict[str, Any]] = (),
    tercemar: Collection[str] = (),
    kurang: tuple[int, int] | None = None,
) -> Pesan:
    """Bahan yang paling turun & naik. `janggal`: harga baru yang ditandai pencilan;
    `tercemar`: komoditas yang rata-rata nasionalnya terpengaruh pencilan, tidak masuk daftar;
    `kurang`: (gagal, total) pengambilan bila tidak semuanya berhasil."""
    nama = {k["id"]: k["nama"] for k in meta["komoditas"] if k["tipe"] != "kategori"}
    pasar = next(p for p in meta["jenis_pasar"] if p["id"] == 1)
    rows = [
        (round(t["perubahan_pct_7h"], 1), t)
        for p in nasional["pasar"]
        if p["jenis_pasar_id"] == pasar["id"]
        for t in p["terkini"]
        if t["komoditas_id"] in nama and t["is_aktif"] and t["perubahan_pct_7h"] is not None
    ]
    ragu = [r for r in rows if r[1]["komoditas_id"] in tercemar and abs(r[0]) >= AMBANG_PCT]
    rows = [r for r in rows if r not in ragu]
    turun = sorted((r for r in rows if r[0] <= -AMBANG_PCT), key=lambda r: r[0])
    naik = sorted((r for r in rows if r[0] >= AMBANG_PCT), key=lambda r: -r[0])

    acuan = meta["tanggal_acuan"]
    bagian = [
        f"🛒 <b>Harga pangan per {tanggal(acuan, hari=False, pendek=False)}</b>\n"
        "Dibanding minggu lalu:"
    ]
    for ikon, label, daftar in (("🔻", "Turun", turun), ("🔺", "Naik", naik)):
        if daftar:
            baris = [
                f"{esc(nama_bahan(nama[t['komoditas_id']]))} Rp{ribuan(t['harga'])} ({persen(pct)})"
                for pct, t in daftar[:MAX_PER_ARAH]
            ]
            if len(daftar) > MAX_PER_ARAH:
                baris.append(f"dan {len(daftar) - MAX_PER_ARAH} bahan lain")
            bagian.append(f"{ikon} <b>{label}</b>\n" + "\n".join(baris))
    tenang = len(rows) - len(turun) - len(naik)
    batas = f"{AMBANG_PCT:.1f}%".replace(".", ",")
    if not turun and not naik:
        bagian.append(f"{'Semua bahan' if not ragu else 'Bahan lain'} berubah kurang dari {batas}.")
    elif tenang:
        bagian.append(f"{tenang} bahan lain berubah kurang dari {batas}.")

    for j in list(janggal)[:2]:
        bagian.append(
            f"⚠️ Harga janggal: {esc(j['bahan'])} di {esc(j['wilayah'])} ({esc(j['pasar'])}) "
            f"Rp{ribuan(j['harga'])}, biasanya sekitar Rp{ribuan(j['biasanya'])}. "
            "Kemungkinan salah input di sumber."
        )
    if len(janggal) > 2:
        bagian.append(f"⚠️ {len(janggal) - 2} harga lain juga tampak janggal.")
    if ragu:
        daftar = gabung(
            f"{nama_bahan(nama[t['komoditas_id']], awal_kalimat=False)} ({persen(pct)})"
            for pct, t in ragu
        )
        bagian.append(
            f"⚠️ Tidak masuk daftar: {esc(daftar)}. Rata-rata nasionalnya terpengaruh harga janggal."
        )
    if kurang:
        bagian.append(
            f"⚠️ Sebagian harga belum masuk ({kurang[0]} dari {kurang[1]} pengambilan gagal). "
            "Diambil lagi Minggu depan."
        )
    bagian.append(
        "<i>Per kg, rata-rata nasional di pasar tradisional. "
        f"Sumber: {esc(meta['sumber']['nama'])}</i>"
    )
    return Pesan(
        "\n\n".join(bagian),
        [("Semua harga", SITE_URL), ("Harga di daerah saya", f"{SITE_URL}wilayah/")],
    )


def tanpa_harga_baru(acuan: str, *, ada_pengambilan: bool, hari_ini: date) -> Pesan:
    """Pesan mingguan bila tidak ada harga yang lebih baru daripada kabar terakhir."""
    if ada_pengambilan:
        return poin(
            "ℹ️ Belum ada harga baru minggu ini",
            [
                ("Harga terakhir", tanggal(acuan)),
                ("Penyebab", "pengambilan berhasil, tetapi BI belum menerbitkan harga baru"),
            ],
            penutup="Tidak perlu tindakan. Ini wajar saat libur panjang.",
            tombol=tombol_situs(),
        )
    return poin(
        "🔴 Tidak ada pengambilan data minggu ini",
        [
            ("Dampak", _situs_tetap(acuan)),
            ("Kemungkinan", "VPS atau jadwalnya mati"),
            ("Yang perlu Anda lakukan", "masuk ke VPS, lihat ~/pihps-extract.log"),
        ],
        penutup=f"Jadwal berikutnya {tanggal(minggu_berikutnya(hari_ini))}.",
        tombol=tombol_situs(),
    )


# --------------------------------------------------------------------- extract
def _belum_masuk(gagal: list[dict[str, Any]]) -> str:
    per_pasar: dict[str, list[str]] = {}
    for f in gagal:
        if f["endpoint"] == "grid_komoditas":
            nama = KOMODITAS.get(str(f["level_id"]), str(f["level_id"]))
        elif f["endpoint"] == "grid_daerah":
            nama = f"{f['level']} {f['level_id']}"
        else:
            nama = "daftar referensi"
        daftar = per_pasar.setdefault(nama_pasar(f["jenis_pasar"]), [])
        if nama not in daftar:
            daftar.append(nama)
    return "; ".join(f"{gabung(v)}{f' ({k})' if k else ''}" for k, v in per_pasar.items())


def _penyebab(gagal: list[dict[str, Any]]) -> str:
    galat = " ".join(f["error"] or "" for f in gagal)
    if "upload gagal" in galat:
        return "gagal menyimpan ke R2"
    if re.search(r"HTTP (3|429|5)|[Tt]imeout|Connect|Protocol|ReadError|HTML", galat):
        return "server BI terganggu atau tidak menjawab"
    return "lihat detail teknis"


def pesan_extract(manifest: dict[str, Any], *, acuan: str | None = None) -> Pesan:
    s = manifest["summary"]
    akhir = date.fromisoformat(manifest["params"]["end_date"])
    gagal = manifest["failed_files"]
    lagi = f"Diambil lagi otomatis {tanggal(minggu_berikutnya(akhir))}."
    detail = [
        f"run_id {manifest['run_id']}, {s['succeeded']}/{s['requests_total']} request, "
        f"{s['duration_s']:.0f} detik",
        *(f"{f['level_id']} {nama_pasar(f['jenis_pasar'])}: {f['error']}"[:200] for f in gagal[:6]),
        *(f"{x['check']}: {x['reason']}"[:200] for x in manifest["silent_failures"][:4]),
    ]

    if s.get("blocked"):
        cocok = re.search(r"Support ID:? *(\d+)", " ".join(f["error"] or "" for f in gagal))
        return poin(
            "⛔ BI menolak pengambilan data",
            [
                ("Dampak", _situs_tetap(acuan)),
                ("Yang dilakukan bot", "berhenti, tidak mencoba lagi"),
                (
                    "Yang perlu Anda lakukan",
                    "hubungi BI dengan Support ID ini, jangan jalankan ulang",
                ),
                ("Support ID", cocok[1] if cocok else "tidak tercantum"),
            ],
            penutup=lagi.replace("Diambil", "Dicoba"),
            detail=detail,
            tombol=tombol_run(),
        )
    if gagal:
        berhenti = s.get("aborted")
        return poin(
            "❌ Pengambilan harga terhenti" if berhenti else "⚠️ Sebagian harga belum masuk",
            [
                ("Berhasil", f"{s['succeeded']} dari {s['requests_total']} pengambilan"),
                ("Belum masuk", _belum_masuk(gagal)),
                ("Penyebab", _penyebab(gagal)),
                ("Dampak", "harga itu memakai data terakhir, yang berhasil tetap ditayangkan"),
            ],
            penutup=lagi,
            detail=detail,
            tombol=tombol_run(),
        )
    if manifest["status"] != "success":
        return poin(
            "⚠️ Harga dari BI tidak lengkap",
            [
                ("Berhasil", f"{s['succeeded']} dari {s['requests_total']} pengambilan"),
                ("Masalah", "BI menjawab, tetapi banyak harga atau wilayah yang kosong"),
                ("Dampak", "situs memakai tanggal terakhir yang datanya cukup"),
                ("Yang perlu Anda lakukan", "cek apakah tabel harga di situs PIHPS juga kosong"),
            ],
            penutup=lagi,
            detail=detail,
            tombol=tombol_run(),
        )
    return poin(
        "✅ Pengambilan harga berhasil",
        [
            ("Rentang", f"{tanggal(manifest['params']['start_date'])} – {tanggal(akhir)}"),
            ("Pengambilan", f"{s['succeeded']} dari {s['requests_total']} berhasil"),
        ],
        penutup="Harga tayang di situs setelah transformasi selesai.",
        detail=detail,
        tombol=tombol_run(),
    )


# ------------------------------------------------------------------- transform
# Harga janggal disebut satu per satu di kabar mingguan, jadi tidak perlu pesan tersendiri.
TES_HARGA = ("assert_lonjakan_harga_harian", "dalam_rentang_")
ARTI_TES = {
    "assert_wilayah_terpetakan": "ada nama wilayah baru di BI, harganya belum ikut tayang",
    "kabkota_terpetakan_ke_bps": "ada kabupaten/kota baru yang belum dipasangkan ke kode BPS",
    "assert_seed_provinsi_cocok_referensi": "daftar provinsi di BI berubah",
    "assert_nasional_tradisional_lengkap": "ada bahan tanpa harga nasional",
    "assert_tanggal_tidak_bolong": "ada hari kerja tanpa harga nasional",
}


def arti_tes(nama: str) -> str:
    return next((arti for awal, arti in ARTI_TES.items() if nama.startswith(awal)), nama)


def pesan_transform_gagal(tahap: str, detail: Iterable[str], *, acuan: str | None = None) -> Pesan:
    return poin(
        "❌ Harga baru belum tampil di situs",
        [
            ("Berhenti di", tahap),
            ("Dampak", _situs_tetap(acuan)),
            ("Yang perlu Anda lakukan", "buka run dan lihat langkah yang merah"),
        ],
        detail=detail,
        tombol=tombol_run(),
    )


def pesan_transform_peringatan(baru: list[dict[str, Any]], *, acuan: str | None = None) -> Pesan:
    fakta = [("Masalah", "; ".join(dict.fromkeys(arti_tes(w["unique_id"]) for w in baru)))]
    if acuan:
        fakta.append(("Data sampai", tanggal(acuan)))
    return poin(
        "⚠️ Harga diperbarui, ada yang perlu dicek",
        [*fakta, ("Dampak", "situs tetap diperbarui, harga lain tidak terpengaruh")],
        detail=[f"{w['unique_id']}: {w['failures']} baris" for w in baru[:8]],
        tombol=tombol_situs() + tombol_run(),
    )


def pesan_transform_sukses(acuan: str | None) -> Pesan:
    return poin(
        "✅ Data harga selesai diolah",
        [("Data sampai", tanggal(acuan) if acuan else "tidak tercatat")],
        tombol=tombol_situs() + tombol_run(),
    )


# ------------------------------------------------------------------- freshness
def _pasar_dari_kunci(kunci: str) -> str:
    return nama_pasar(PRICE_TYPES.get(int(kunci.split(":")[1]), "jenis pasar lain"))


def nama_masalah(kunci: str) -> str:
    if kunci.startswith("cakupan:"):
        return f"harga {_pasar_dari_kunci(kunci)} belum lengkap"
    return {
        "data": "harga lama tidak diperbarui",
        "build": "data tidak diolah ulang",
        "situs": "situs tertinggal dari data terbaru",
    }.get(kunci, kunci)


def pesan_freshness(
    keys: list[str],
    problems: list[str],
    *,
    harga_terakhir: date | None,
    lag: int | None,
    pulih: Collection[str] = (),
) -> Pesan:
    terakhir = "tidak tercatat"
    if harga_terakhir:
        terakhir = f"{tanggal(harga_terakhir)} ({lag} hari kerja lalu)"
    fakta = [("Harga terakhir", terakhir)]
    if pulih:
        fakta.append(("Sudah pulih", gabung(nama_masalah(k) for k in pulih)))
    if not keys:
        judul = "✅ Pembaruan harga sudah normal lagi" if pulih else "✅ Harga di situs terbaru"
        return poin(judul, fakta, tombol=tombol_situs())

    cakupan = [k for k in keys if k.startswith("cakupan:")]
    if "data" in keys:
        judul = "🔴 Harga sudah lama tidak diperbarui"
        sebab, aksi = "VPS atau jadwalnya mati", "masuk ke VPS, lihat ~/pihps-extract.log"
    elif "build" in keys:
        judul = "🔴 Data harga tidak diolah ulang"
        sebab, aksi = "jadwal transform di GitHub berhenti", "jalankan workflow transform"
    elif "situs" in keys:
        judul = "🔴 Situs belum menampilkan harga terbaru"
        sebab, aksi = "penerbitan situs gagal atau tertahan", "cek workflow web"
    else:
        judul = f"⚠️ Harga {gabung(_pasar_dari_kunci(k) for k in cakupan)} belum lengkap"
        sebab = "BI baru menerbitkan harga dari sebagian provinsi"
        aksi = "tidak ada; situs memakai tanggal terakhir yang lengkap"
    lain = [k for k in keys if k in ("build", "situs") or k in cakupan]
    if "data" in keys or ("build" in keys or "situs" in keys) and len(keys) > 1:
        utama = next(k for k in ("data", "build", "situs") if k in keys)
        if sisa := [k for k in lain if k != utama]:
            fakta.append(("Masalah lain", gabung(nama_masalah(k) for k in sisa)))
    return poin(
        judul,
        [*fakta, ("Kemungkinan", sebab), ("Yang perlu Anda lakukan", aksi)],
        penutup="Diingatkan lagi dalam 7 hari bila belum pulih.",
        detail=problems,
        tombol=tombol_run(),
    )


def pesan_freshness_error(galat: str) -> Pesan:
    return poin(
        "❌ Kondisi harga tidak bisa diperiksa",
        [
            ("Dampak", "belum tentu ada masalah di situs, tetapi alarm tidak bekerja"),
            ("Yang perlu Anda lakukan", "buka run dan lihat langkah yang merah"),
        ],
        detail=[galat],
        tombol=tombol_run(),
    )
