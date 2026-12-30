"""Isi pesan Telegram: mudah dibaca, HTML-nya sah, dan tidak memuat istilah teknis."""

import json
import re
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import httpx
import pytest

from pihps import kabar, notify
from pihps.config import SITE_URL, TelegramConfig
from pihps.pesan import (
    KOMODITAS,
    gabung,
    kabar_harga,
    minggu_berikutnya,
    nama_bahan,
    pesan_extract,
    pesan_freshness,
    pesan_transform_gagal,
    pesan_transform_peringatan,
    poin,
    tanpa_harga_baru,
)

FIXTURES = Path(__file__).parent / "fixtures"


class Teks(HTMLParser):
    """Memastikan tag yang dipakai didukung Telegram dan selalu ditutup."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.buka: list[str] = []
        self.utama = ""  # di luar detail teknis
        self.feed(html)
        assert self.buka == []

    def handle_starttag(self, tag, attrs):
        assert tag in {"b", "i", "blockquote"}
        self.buka.append(tag)

    def handle_endtag(self, tag):
        assert self.buka.pop() == tag

    def handle_data(self, data):
        if "blockquote" not in self.buka:
            self.utama += data


TEKNIS = re.compile(
    r"[{}\[\]]|request|record|manifest|dbt|run_id|assert_|cat_|com_|\d{4}-\d{2}-\d{2}"
)


def utama(pesan) -> str:
    teks = Teks(pesan.teks).utama
    assert not TEKNIS.search(teks), teks
    assert len(pesan.teks) < 4000
    return teks


# ---------------------------------------------------------------- kabar harga
def data(pct: dict[str, float], acuan: str = "2026-12-30") -> tuple[dict, dict]:
    nama = {
        "com_3": "Beras Kualitas Medium I",
        "com_7": "Daging Ayam Ras Segar",
        "com_13": "Cabai Merah Besar",
        "com_14": "Cabai Merah Keriting",
        "com_21": "Gula Pasir Lokal",
    }
    meta = {
        "tanggal_acuan": acuan,
        "sumber": {"nama": "PIHPS Nasional – Bank Indonesia"},
        "jenis_pasar": [{"id": 1, "slug": "pasar_tradisional"}, {"id": 2, "slug": "pasar_modern"}],
        "komoditas": [{"id": k, "nama": v, "tipe": "komoditas"} for k, v in nama.items()]
        + [{"id": "cat_7", "nama": "Cabai Merah", "tipe": "kategori"}],
        "wilayah": [
            {"kode": "kab-1", "nama": "Kota A & B", "level": "kabkota"},
            {"kode": "prov-1", "nama": "Aceh", "level": "provinsi"},
        ],
    }
    terkini = [
        {"komoditas_id": k, "harga": 90750, "perubahan_pct_7h": p, "is_aktif": True}
        for k, p in pct.items()
    ]
    lama = {"komoditas_id": "com_7", "harga": 1, "perubahan_pct_7h": 99.0, "is_aktif": False}
    pasar = [
        {"jenis_pasar_id": 1, "terkini": [*terkini, lama]},
        {"jenis_pasar_id": 2, "terkini": [{**lama, "is_aktif": True}]},
    ]
    return meta, {"pasar": pasar}


def test_weekly_news_lists_biggest_moves_first():
    pesan = kabar_harga(
        *data({"com_13": -4.3, "com_14": -6.78, "com_21": 1.49, "com_3": 0.3, "cat_7": -5.0})
    )
    teks = utama(pesan)
    assert teks.startswith("🛒 Harga pangan per 30 Desember 2026\nDibanding minggu lalu:")
    assert "Turun\nCabai merah keriting Rp90.750 (−6,8%)\nCabai merah besar" in teks
    assert "Naik\nGula lokal Rp90.750 (+1,5%)" in teks  # dibulatkan seperti di situs
    assert "1 bahan lain berubah kurang dari 1,5%." in teks
    assert "99" not in teks  # harga lama & pasar lain tidak ikut
    assert "Bank Indonesia" in teks and "⚠️" not in teks
    assert pesan.tombol[0] == ("Semua harga", SITE_URL)


def test_weekly_news_when_nothing_moves():
    teks = utama(kabar_harga(*data({"com_3": 0.3, "com_21": -1.0})))
    assert "Semua bahan berubah kurang dari 1,5%." in teks
    assert "Turun" not in teks and "Naik" not in teks


def test_weekly_news_mentions_odd_prices_and_gaps():
    j = {
        "bahan": "bawang putih",
        "wilayah": "Kota <A>",
        "pasar": "pasar modern",
        "harga": 380000,
        "biasanya": 38000,
    }
    teks = utama(kabar_harga(*data({"com_3": 2.0}), janggal=[j] * 5, kurang=(4, 127)))
    assert teks.count("Harga janggal: bawang putih di Kota <A> (pasar modern) Rp380.000") == 2
    assert "3 harga lain juga tampak janggal" in teks
    assert "4 dari 127 pengambilan gagal" in teks


# ------------------------------------------------------------ kapan dikabarkan
class Store:
    def __init__(self, tmp: Path, meta: dict, nasional: dict) -> None:
        self.tmp = tmp
        self.obj = {"serving/meta.json": meta, "serving/wilayah/nasional.json": nasional}

    def manifest(self, hari: str, run: str, status: str = "success", gagal: int = 0) -> None:
        key = f"{kabar.MANIFEST_PREFIX}ingest_date={hari}/run_id={run}/_manifest.json"
        s = {"failed": gagal, "requests_total": 127}
        self.obj[key] = {"run_id": run, "status": status, "summary": s}

    def list_objects(self, prefix):
        return [{"Key": k} for k in self.obj if k.startswith(prefix)]

    def get_json(self, key):
        return self.obj[key]

    def download_file(self, key, path):
        Path(path).write_bytes((self.tmp / self.obj[key]).read_bytes())


MINGGU = date(2027, 1, 3)


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path, *data({"com_3": 2.0}, acuan="2026-12-30"))
    s.obj[kabar.STATE_KEY] = {"tanggal_acuan": "2026-12-23"}
    return s


def test_new_prices_are_announced_once(store):
    store.manifest("2027-01-03", "a", gagal=4, status="failed")
    pesan, acuan = kabar.susun(store, MINGGU, jadwal=True)
    assert acuan == "2026-12-30" and "4 dari 127" in utama(pesan)
    store.obj[kabar.STATE_KEY] = {"tanggal_acuan": acuan}
    assert kabar.susun(store, MINGGU, jadwal=False)[0] is None  # build ulang manual


def test_no_new_prices_says_why(store):
    store.obj[kabar.STATE_KEY] = {"tanggal_acuan": "2026-12-30"}
    store.manifest("2026-12-30", "lama")
    pesan, _ = kabar.susun(store, MINGGU, jadwal=True)
    teks = utama(pesan)
    assert "Tidak ada pengambilan data minggu ini" in teks and "VPS" in teks
    assert "Rabu, 30 Des 2026" in teks and "Minggu, 10 Jan 2027" in teks

    store.manifest("2027-01-03", "a")
    # transform bisa terlambat sampai Senin dini hari
    pesan, _ = kabar.susun(store, date(2027, 1, 4), jadwal=True)
    assert "Belum ada harga baru minggu ini" in utama(pesan)

    store.manifest("2027-01-03", "b", status="failed", gagal=1)
    assert kabar.susun(store, MINGGU, jadwal=True)[0] is None  # extract sudah mengabari


def test_odd_prices_come_from_new_dates_only(store, tmp_path):
    duckdb = pytest.importorskip("duckdb")
    duckdb.sql(
        """
        select * from (values
            (date '2026-12-22', 'com_7', 'kab-1', 2, 380000, true, 38000),
            (date '2026-12-29', 'com_3', 'kab-1', 2, 150000, true, 15000),
            (date '2026-12-30', 'com_3', 'kab-1', 2, 160000, true, 15000),
            (date '2026-12-30', 'com_13', 'kab-1', 1, 81000, false, 80000),
            (date '2026-12-30', 'com_3', 'prov-1', 2, 90000, true, 15000),
            (date '2026-12-30', 'cat_7', 'kab-1', 2, 90000, true, 15000)
        ) as t(tanggal, komoditas_id, kode_wilayah, jenis_pasar_id, harga, is_outlier,
               harga_median_sekitar)
        """
    ).write_parquet(str(tmp_path / "f.parquet"))
    store.obj[f"{kabar.FAKTA_PREFIX}/tahun=2026/data_0.parquet"] = "f.parquet"
    pesan, _ = kabar.susun(store, MINGGU, jadwal=True)
    teks = utama(pesan)
    assert teks.count("Harga janggal") == 1
    assert "Naik" in teks  # pencilan hanya di pasar modern, rata-rata tradisional tidak terpengaruh
    assert (
        "beras medium I di Kota A & B (pasar modern) Rp160.000, biasanya sekitar Rp15.000" in teks
    )


@pytest.mark.parametrize("hari", ["2026-12-30", "2026-12-23"])  # acuan, atau pembandingnya
def test_national_average_skewed_by_typo_is_not_reported_as_a_rise(store, tmp_path, hari):
    """30 Des 2026: 58.050 di Nunukan membuat beras super I nasional tampak naik 2,5%."""
    duckdb = pytest.importorskip("duckdb")
    duckdb.sql(
        f"""
        select * from (values
            (date '2026-12-23', 'com_3', 'nasional', 1, 18250, false, 18250),
            (date '2026-12-30', 'com_3', 'nasional', 1, 18700, false, 18250),
            (date '{hari}', 'com_3', 'kab-1', 1, 58050, true, 17300)
        ) as t(tanggal, komoditas_id, kode_wilayah, jenis_pasar_id, harga, is_outlier,
               harga_median_sekitar)
        """
    ).write_parquet(str(tmp_path / "f.parquet"))
    store.obj[f"{kabar.FAKTA_PREFIX}/tahun=2026/data_0.parquet"] = "f.parquet"
    teks = utama(kabar.susun(store, MINGGU, jadwal=True)[0])
    assert "Naik" not in teks and "Tidak masuk daftar: beras medium I (+2,0%)" in teks
    assert ("Harga janggal" in teks) is (hari == "2026-12-30")


# --------------------------------------------------------------------- masalah
def manifest(gagal=(), *, status="failed", **summary) -> dict:
    total = 127
    s = {"succeeded": total - len(gagal), "requests_total": total, "duration_s": 213.0}
    return {
        "run_id": "20270103T152301",
        "status": status,
        "params": {"start_date": "2026-12-04", "end_date": "2027-01-03"},
        "summary": s | summary,
        "failed_files": [
            {
                "endpoint": "grid_komoditas",
                "jenis_pasar": "pasar_modern",
                "level": "komoditas",
                "level_id": k,
                "error": e,
            }
            for k, e in gagal
        ],
        "silent_failures": [],
    }


def test_blocked_message_has_impact_action_and_support_id():
    m = manifest([("com_1", "Akses Ditolak, Support ID 9381")], blocked=True, aborted=True)
    teks = utama(pesan_extract(m, acuan="2026-12-30"))
    assert teks.startswith("⛔ BI menolak pengambilan data")
    assert "Dampak: harga di situs tetap per Rabu, 30 Des 2026" in teks
    assert "jangan jalankan ulang" in teks and "Support ID: 9381" in teks
    assert "Dicoba lagi otomatis Minggu, 10 Jan 2027." in teks


def test_partial_failure_names_what_is_missing():
    m = manifest([(f"com_{i}", "HTTP 503") for i in range(13, 19)])
    pesan = pesan_extract(m)
    teks = utama(pesan)
    assert "Sebagian harga belum masuk" in teks and "121 dari 127" in teks
    assert "cabai rawit merah, dan 2 lainnya (pasar modern)" in teks
    assert "server BI terganggu" in teks
    assert "com_13 pasar modern: HTTP 503" in pesan.teks  # hanya di detail


def test_other_extract_outcomes():
    assert "tidak lengkap" in utama(pesan_extract(manifest()))
    assert "berhasil" in utama(pesan_extract(manifest(status="success")))
    aborted = manifest([("com_1", "ConnectError")], aborted=True)
    assert "terhenti" in utama(pesan_extract(aborted))


def test_transform_messages():
    teks = utama(pesan_transform_gagal("penyimpanan ke R2", ["x < y & z"], acuan="2026-12-30"))
    assert "Berhenti di: penyimpanan ke R2" in teks
    baru = [{"unique_id": "assert_wilayah_terpetakan", "failures": 2}]
    assert "nama wilayah baru" in utama(pesan_transform_peringatan(baru, acuan="2026-12-30"))


@pytest.mark.parametrize(
    ("keys", "judul", "isi"),
    [
        (["data"], "🔴 Harga sudah lama tidak diperbarui", "VPS"),
        (["data", "build", "cakupan:1"], "🔴 Harga sudah lama", "harga pasar tradisional belum"),
        (["build"], "🔴 Data harga tidak diolah ulang", "workflow transform"),
        (["situs"], "🔴 Situs belum menampilkan harga terbaru", "workflow web"),
        (["situs", "cakupan:2"], "🔴 Situs belum", "Masalah lain: harga pasar modern"),
        (["cakupan:2", "cakupan:4"], "⚠️ Harga pasar modern dan produsen belum lengkap", "BI"),
    ],
)
def test_freshness_messages(keys, judul, isi):
    pesan = pesan_freshness(
        keys, ["cakupan <teknis> 2026-12-30"], harga_terakhir=date(2026, 12, 30), lag=9
    )
    teks = utama(pesan)
    assert teks.startswith(judul) and isi in teks and "(9 hari kerja lalu)" in teks


def test_no_news_is_not_an_action_item():
    pesan = tanpa_harga_baru("2026-12-30", ada_pengambilan=True, hari_ini=MINGGU)
    assert "Tidak perlu tindakan" in utama(pesan)


def test_run_button_only_on_github(monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    assert pesan_transform_gagal("x", []).tombol == []
    monkeypatch.setenv("GITHUB_RUN_ID", "7")
    monkeypatch.setenv("GITHUB_REPOSITORY", "a/b")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    url = "https://github.com/a/b/actions/runs/7"
    assert pesan_transform_gagal("x", []).tombol == [("Lihat run", url)]


# ----------------------------------------------------------------------- dasar
def test_helpers():
    assert nama_bahan("Minyak Goreng Kemasan Bermerk 1") == "Minyak kemasan 1"
    assert nama_bahan("Beras Kualitas Super II", awal_kalimat=False) == "beras super II"
    assert gabung(["a", "b", "c"]) == "a, b, dan c" and gabung(["a", "b"]) == "a dan b"
    assert minggu_berikutnya(date(2026, 12, 30)) == MINGGU
    assert minggu_berikutnya(MINGGU) == date(2027, 1, 10)


def test_commodity_names_match_bi_reference():
    ref = json.loads((FIXTURES / "ref_commodity.json").read_text(encoding="utf-8"))["data"]
    nama = {r["id"]: nama_bahan(r["name"], awal_kalimat=False) for r in ref if r["id"] in KOMODITAS}
    # situs menyingkat dua kategori ini; di pesan nama lengkapnya lebih jelas
    assert nama | {"cat_9": "minyak goreng", "cat_10": "gula pasir"} == KOMODITAS


def test_long_detail_keeps_html_valid():
    fakta = [("a", "<" * 900), ("b", "&" * 900)]
    pesan = poin("x", fakta, detail=["a & b" * 900])
    utama(pesan)
    assert "Detail teknis" in pesan.teks


def test_telegram_sends_buttons_and_falls_back_to_plain_text(monkeypatch):
    kirim = []

    def post(url, json, timeout):
        kirim.append(dict(json))
        if "parse_mode" in json:
            return httpx.Response(400, text="can't parse entities")
        return httpx.Response(200)

    monkeypatch.setattr(httpx, "post", post)
    cfg = TelegramConfig("t", "c")
    assert notify.send_telegram("<b>a</b> &lt;", cfg, tombol=[("Buka", "https://x")])
    assert kirim[0]["reply_markup"]["inline_keyboard"] == [[{"text": "Buka", "url": "https://x"}]]
    assert kirim[1]["text"] == "a <"


# ------------------------------------------------------- kapan transform mengirim
@pytest.mark.parametrize(
    ("sukses", "peringatan", "notify_arg", "judul"),
    [
        (True, {}, "failure", None),
        (True, {}, "always", "✅ Data harga selesai diolah"),
        (True, {"assert_lonjakan_harga_harian": 9}, "failure", None),  # ada di kabar mingguan
        (True, {"assert_wilayah_terpetakan": 2}, "failure", "⚠️ Harga diperbarui, ada yang"),
        (True, {"lama": 1}, "failure", None),  # tidak bertambah sejak build terakhir
        (False, {}, "failure", "❌ Harga baru belum tampil di situs"),
        (False, {}, "never", None),
    ],
)
def test_transform_only_speaks_when_needed(
    tmp_path, monkeypatch, sukses, peringatan, notify_arg, judul
):
    from pihps import serving, transform

    objek = {
        transform.BUILD_INFO_KEY: {"dbt": {"warnings": [{"unique_id": "lama", "failures": 1}]}},
        "serving/meta.json": {"tanggal_acuan": "2026-12-30"},
    }

    class R2:
        def get_json(self, key):
            return objek[key]

    w = [{"unique_id": k, "failures": n} for k, n in peringatan.items()]
    galat = [] if sukses else [{"unique_id": "tes", "message": "Got 3 results"}]
    build = transform.BuildResult(sukses, {}, w, galat, 1.0)
    monkeypatch.setattr(transform, "_store", R2)
    monkeypatch.setattr(transform, "sync_raw", lambda *a: None)
    monkeypatch.setattr(transform, "dbt_build", lambda *a: build)
    monkeypatch.setattr(transform, "profile_outputs", lambda db: None)
    monkeypatch.setattr(
        transform, "publish", lambda *a: {"uploaded": 1, "uploaded_bytes": 1, "deleted": 0}
    )
    monkeypatch.setattr(
        serving, "export", lambda *a: {"files": [{"bytes": 1}], "tanggal_acuan": "2026-12-30"}
    )
    terkirim = []
    monkeypatch.setattr(notify, "send_telegram", lambda teks, tombol: terkirim.append(teks) or True)
    (tmp_path / "out/marts").mkdir(parents=True)
    args = ["run", "--publish", "--notify", notify_arg, "--out-dir", str(tmp_path / "out")]
    kode = transform.main([*args, "--report-out", str(tmp_path / "r.json")])
    assert kode == (0 if sukses else 1)
    assert len(terkirim) == (judul is not None)
    if judul:
        assert Teks(terkirim[0]).utama.startswith(judul)
