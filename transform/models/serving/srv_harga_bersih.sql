{{ config(materialized='view') }}
-- Sel fakta tanpa outlier, dan tanpa angka nasional pada tanggal yang cakupan provinsinya
-- kurang (lihat srv_cakupan_nasional). Dasar semua model serving.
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
where not f.is_outlier
    and coalesce(c.is_cukup, true)
