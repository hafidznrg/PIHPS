{{ config(severity='warn') }}
-- Nama wilayah di respons per komoditas yang tidak ditemukan di snapshot referensi: harganya
-- tidak ikut ke stg_pihps__harga. Extractor mengambil GetRefRegency untuk nama yang belum
-- dikenal, jadi baris di sini berarti pengambilan itu gagal atau namanya memang berbeda.
select distinct jenis_pasar_id, level_wilayah, provinsi_id, nama_wilayah
from {{ ref('stg_pihps__harga_komoditas_raw') }}
where kode_wilayah is null
