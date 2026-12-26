{{ config(materialized='table') }}
-- Sel berharga + median jendela +-outlier_jendela hari publikasi di seri yang sama. Tabel
-- (bukan view): dipakai int_outlier dan fct_harga_harian; window atas puluhan juta baris
-- dihitung sekali saja.
select
    tanggal,
    jenis_pasar_id,
    kode_wilayah,
    provinsi_id,
    komoditas_id,
    level_komoditas,
    harga,
    median(harga) over jendela as harga_median,
    count(*) over jendela as jumlah_tetangga,
    count(*) over (
        partition by jenis_pasar_id, kode_wilayah, komoditas_id
        order by tanggal
        rows between 1 following and {{ var('outlier_jendela') }} following
    ) as jumlah_sesudah,
    _ingested_at,
    _run_id,
    tahun
from {{ ref('stg_pihps__harga') }}
where harga is not null
window jendela as (
    partition by jenis_pasar_id, kode_wilayah, komoditas_id
    order by tanggal
    rows between {{ var('outlier_jendela') }} preceding
        and {{ var('outlier_jendela') }} following
)
