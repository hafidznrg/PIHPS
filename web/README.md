# Situs harga pangan (F4)

Situs statis Astro (tanpa pustaka grafik: kurva & batang SVG/HTML buatan sendiri) untuk masyarakat umum: harga hari ini per wilayah, naik/turun dari
minggu lalu, peta provinsi, tren komoditas sejak 2017, rantai pasok produsen → pasar, dan halaman
**Jelajahi** (SQL di peramban dengan DuckDB-WASM atas Parquet marts). Tidak ada server: semua
data berasal dari **serving layer** (`serving/` di R2) yang dibuat dbt + `pihps.serving`.

```
R2 serving/*.json ──► public/data/serving ──► astro build (halaman statis per wilayah & bahan)
R2 marts/*.parquet ─► public/data/marts ────► /jelajahi/ (DuckDB-WASM, HTTP range)
```

## Menjalankan lokal

```bash
# dari root repo: data sintetis lewat jalur yang sama dengan produksi (raw -> dbt -> serving)
uv run python -m pihps.serving demo --dest web/public/data
# atau data nyata (butuh env R2_*)
uv run python -m pihps.serving download --dest web/public/data

cd web
npm ci
npm run dev            # http://localhost:4321
npm run check          # astro check (TypeScript strictest)
npm test               # vitest: logika harga, skala & kurva, potongan HTML, kontrak JSON Schema
npm run build && npx playwright test   # e2e HP & desktop (E2E_OFFLINE=1 melewati DuckDB-WASM)
```

Tanpa akses CDN (mis. sandbox), halaman Jelajahi bisa memakai bundle lokal:
`node scripts/copy-duckdb.mjs && PUBLIC_DUCKDB_BUNDLE=local npm run build` (ekstensi Parquet
tetap diunduh dari `extensions.duckdb.org`).

## Struktur

| Path | Isi |
| --- | --- |
| `src/lib/types.ts` | tipe kontrak serving (cermin `src/pihps/serving_schemas/*.schema.json`) |
| `src/lib/harga.ts`, `banding.ts`, `skala.ts`, `kurva.ts`, `format.ts`, `nama.ts` | logika murni bertipe: arah perubahan, bahan bawaan, perbandingan wilayah, skala warna terhadap nasional, geometri grafik |
| `src/lib/muat.ts` | menyusun data ringkas per halaman saat build |
| `src/lib/tampil/` | potongan HTML yang sama dipakai saat build dan di peramban, dengan escaping otomatis |
| `src/lib/klien/` | pembacaan grafik (kursor, sentuh, papan ketik) dan dialog pencarian |
| `src/lib/geo.ts` | path SVG peta dibangun saat build |
| `src/lib/duck.ts` | DuckDB-WASM: bundle jsDelivr (versi = package-lock), view `harga`, `wilayah`, `komoditas`, `pasar`, `tanggal` |
| `src/pages/` | `/`, `/komoditas/`, `/wilayah/`, `/peta/`, `/jelajahi/`, `/tentang/`, `/cari.json` |
| `src/data/provinsi-34.geo.json` | 34 provinsi, kode BPS (dibuat `scripts/prep_geo.py`, sumber MIT) |
| `tests/unit/contract.test.ts` | validasi data situs terhadap JSON Schema yang sama dengan pipeline Python |

## Prinsip (sistem "Simpel")

- **Satu angka, satu garis, sisanya tenang.** Kertas `#F5F1EA`, tinta `#2A1512`, satu bidang merah
  `#B02A18`; font Host Grotesk (*self-host*); jarak hanya 4 8 16 24 40 64 96; hanya mode terang.
- **Tanpa JS tetap terbaca**: HTML statis, daftar harga berupa tautan, grafik SVG ikut dirender.
  JS menambah ganti bahan di tempat, pembacaan grafik, pencarian, dan DuckDB (setelah diminta).
- **Jujur**: arah selalu kata + ikon (bukan warna saja); harga bertanggal lain diberi tanggalnya;
  grafik ditulisi "tidak dimulai dari nol"; warna peta dipatok minimal ±15% dari nasional.
- **Aksesibel**: angka besar punya nama "Rp… per kg", grafik bisa dibaca dengan panah, target
  sentuh ≥ 44 px, fokus terlihat.
- **Atribusi** ke PIHPS Nasional – Bank Indonesia di setiap halaman.

## Deploy

Workflow [`web`](../.github/workflows/web.yml) berjalan setelah `transform` sukses: unduh data
nyata dari R2 → uji kontrak → build (`SITE_BASE=/PIHPS`) → e2e pada data nyata → GitHub Pages
(hanya dari `main`). Pages harus diaktifkan sekali: **Settings → Pages → Source: GitHub Actions**.
