# Layout raw zone (R2)

Ditulis oleh `src/pihps/extract.py`. Raw zone **immutable**: setiap run menulis ke prefix
`run_id=` baru dan tidak pernah menimpa run lain. Isi file = byte respons API **apa adanya**
(tidak diparse/diubah), dikompres gzip (`mtime=0`, jadi deterministik).

```
raw/pihps/
  endpoint=grid_daerah/jenis_pasar=<slug>/ingest_date=YYYY-MM-DD/run_id=<YYYYMMDDTHHMMSS>/
      nasional=all.json.gz
      provinsi=<province_id>.json.gz
      kabkota=<regency_id>.json.gz
  endpoint=grid_komoditas/jenis_pasar=<slug>/ingest_date=YYYY-MM-DD/run_id=<YYYYMMDDTHHMMSS>/
      komoditas=<cat_x|com_x>.json.gz
  endpoint=ref_price_type/ingest_date=.../run_id=.../nasional=all.json.gz
  endpoint=ref_commodity/ingest_date=.../run_id=.../nasional=all.json.gz
  endpoint=ref_province/ingest_date=.../run_id=.../nasional=all.json.gz
  endpoint=ref_regency/jenis_pasar=<slug>/ingest_date=.../run_id=.../provinsi=<province_id>.json.gz
  _manifests/ingest_date=YYYY-MM-DD/run_id=<id>/_manifest.json
```

- `slug`: `pasar_tradisional` (1), `pasar_modern` (2), `pedagang_besar` (3), `produsen` (4).
- `ingest_date` dan `run_id` memakai waktu **WIB** saat run dimulai — bukan tanggal harga.
  Tanggal harga ada di kolom respons; rentang yang diminta ada di `params` manifest.
- **`grid_komoditas`** (bawaan sejak Des 2026): satu file per komoditas/kategori, memuat nasional,
  semua provinsi, dan semua kab/kota. **`grid_daerah`**: satu file per wilayah; semua data sebelum
  itu, dan `--per wilayah`. Staging membaca keduanya, versi dengan `fetched_at` terbaru menang.
- Mode per komoditas tidak mengambil `ref_regency`, kecuali untuk provinsi yang memuat nama
  kab/kota di luar seed `wilayah_kabkota_bps`, atau dengan `--refresh-regencies`.
- `grid_daerah`: kab/kota diminta dengan `province_id` + `regency_id`; `province_id` induknya dicatat di
  manifest (`files[].province_id`). Daftar kab/kota diambil dari `GetRefRegency` per jenis
  pasar per provinsi, jadi cakupannya bisa beda antar jenis pasar.
- **Backfill** (rentang > 31 hari) dipecah per bulan kalender. Supaya tidak bentrok di run
  yang sama, nama file diberi akhiran rentang:
  `provinsi=13_20170601-20170630.json.gz`. Run harian (≤ 31 hari) tidak memakai akhiran.
- **Pengambilan ulang**: run mingguan meminta 31 hari terakhir.
- `ContentType: application/gzip` tanpa `ContentEncoding`, jadi klien S3 tidak
  mendekompresi otomatis; ukuran objek = `gz_bytes` di manifest.

## Manifest

`_manifest.json` (JSON biasa, tidak di-gzip) — sumber kebenaran untuk staging:

| Field | Isi |
|---|---|
| `run_id`, `ingest_date`, `status` | `status` = `success` / `failed`; `running` = manifest berkala (lihat bawah) |
| `scraper_version`, `git_sha` | versi paket `pihps` dan commit (`GITHUB_SHA` atau `git rev-parse`) |
| `params` | rentang tanggal, jenis pasar, level, `per` (`komoditas`/`wilayah`), `tipe_laporan` |
| `summary` | `requests_total`, `http_attempts` (termasuk retry), `succeeded`, `failed`, `recovered` (pulih di putaran ulang), `records_total`, `bytes_total`, `duration_s`, `silent_failures`, `grid_requests`, `grid_failed`, `grid_empty_by_level`, `empty_or_failed_ratio`, `regencies_by_price_type`, `by_endpoint` |
| `files[]` | `path`, `endpoint`, `jenis_pasar`, `level`, `level_id`, `url`, `params`, `http_status`, `fetched_at` (UTC), `bytes` & `sha256` (respons mentah sebelum gzip), `gz_bytes`, `records`, `ok`, `error` |
| `silent_failures[]`, `empty_warnings[]`, `warnings[]`, `failed_files[]` | detail kegagalan & peringatan |

Selama run, manifest sementara (`status: running`, hanya kepala + `files[]`) ditulis ke key yang
sama tiap ±2 menit dan ditimpa manifest akhir. Bila `running` tertinggal, run itu mati di tengah
(timeout/dibatalkan); file `ok: true` di dalamnya sudah tersimpan dan tetap dibaca staging.

`records` = jumlah elemen non-kosong di `data` (respons kosong PIHPS berbentuk `[{}]`).
Staging sebaiknya hanya membaca file dengan `ok: true` dari manifest run yang dipilih,
bukan glob buta atas prefix.

## Kapan run dianggap gagal (exit code 1)

1. Ada request yang gagal setelah retry (HTTP non-200, timeout, respons bukan `{"data": ...}`)
   atau upload R2 gagal. Wilayah lain tetap diambil; kegagalan dicatat di manifest.
2. **Silent failure**: respons `GetGridDataDaerah` nasional pasar tradisional HTTP 200 tetapi
   tanpa record, tanpa kolom tanggal, atau semua harga kosong. Respons tetap disimpan untuk
   audit.
3. **Silent failure rasio**: (request harga gagal + respons HTTP 200 tanpa record di level
   provinsi & kab/kota) / request harga (`GetGridDataDaerah`) > 10%, dihitung **per jenis
   pasar** untuk pasar tradisional dan pedagang besar. Pasar modern dan produsen yang melewati
   ambang hanya dicatat di `empty_warnings[]` dan `warnings[]`; status run tidak berubah.
   Jumlah kosong dicatat di `summary.grid_empty_by_level` dan `summary.grid_empty_by_price_type`;
   `summary.empty_or_failed_ratio` = rasio gabungan semua jenis pasar (informasi saja).
   Mode per komoditas: wilayah tanpa data tidak muncul di respons, jadi yang dihitung adalah
   provinsi & kab/kota yang biasanya ada (34; 110/78/75/143) tetapi tidak punya satu harga pun
   di semua komoditas pada rentang itu. Ambang dan perlakuan per jenis pasar sama.
4. Manifest gagal ditulis ke R2.
5. **Diblokir BI** (exit code 3): halaman "Akses Ditolak" menghentikan run saat itu juga, tanpa
   percobaan ulang atau menunggu. `summary.blocked = true`, Support ID ada di `error`.

Ambang rasio diatur dengan `--max-empty-ratio` (default 0,10 untuk run mingguan; backfill memakai
0,5 karena tahun-tahun awal memang jarang datanya). Nilainya tercatat di `params` manifest.

**Server terganggu**: tiap request dicoba 4 kali (3xx, 429, 5xx, koneksi putus, halaman HTML).
Judul dan teks halaman HTML itu dicatat di log dan di kolom `error` manifest.
Setelah `--max-consecutive-failures` (default 10) gagal berturut-turut, run menunggu 5, lalu 15,
lalu 30 menit dan melanjutkan. Di akhir run, request yang masih gagal diulang satu putaran. Daftar
provinsi/kab-kota diulang langsung; bila tetap gagal, run berstatus gagal.

**Circuit breaker**: bila setelah ketiga jeda itu server masih menolak, run berhenti (`summary.aborted: true`) agar tidak terus membebani server yang
menolak. Kode keluar: 0 sukses, 1 gagal, 2 argumen tidak valid, 3 dihentikan (circuit breaker
atau error tak terduga).

Peringatan (tidak menggagalkan run): pasar modern/produsen melewati ambang kosong; jumlah provinsi dari `GetRefProvince` ≠ 34.
