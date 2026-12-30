{{ config(materialized='view') }}
-- Sel fakta tanpa outlier, dan tanpa angka nasional pada tanggal yang cakupan provinsinya
-- kurang (lihat srv_cakupan_nasional). Dasar semua model serving.
--
-- Angka nasional yang ikut memuat rata-rata provinsi ber-outlier juga ditahan, sekecil apa pun
-- geserannya: 30 Des 2026 satu salah input di Kab. Nunukan membuat beras super I naik 2,5%,
-- padahal +-0,4%. int_outlier tidak menandainya karena bergeser < outlier_terbawa_min. Situs
-- memakai angka nasional bersih terakhir beserta tanggalnya. Angka BI di marts tidak berubah.
with provinsi_outlier as (
    select distinct tanggal, jenis_pasar_id, komoditas_id
    from {{ ref('fct_harga_harian') }}
    where is_outlier and kode_wilayah like 'prov-%'
)

select
    f.tanggal,
    f.jenis_pasar_id,
    f.kode_wilayah,
    f.komoditas_id,
    f.level_komoditas,
    f.harga
from {{ ref('fct_harga_harian') }} as f
left join {{ ref('srv_cakupan_nasional') }} as c
    on f.kode_wilayah = 'nasional'
    and f.jenis_pasar_id = c.jenis_pasar_id
    and f.tanggal = c.tanggal
left join provinsi_outlier as o
    on f.kode_wilayah = 'nasional'
    and f.tanggal = o.tanggal
    and f.jenis_pasar_id = o.jenis_pasar_id
    and f.komoditas_id = o.komoditas_id
where not f.is_outlier
    and o.tanggal is null
    and coalesce(c.is_cukup, true)
