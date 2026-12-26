-- Cakupan harga nasional: jumlah provinsi yang punya harga per tanggal x jenis pasar.
--
-- Angka "nasional" PIHPS = rata-rata provinsi yang SUDAH melapor. Saat hanya sebagian provinsi
-- terisi (umumnya hari libur; 24-25 Des 2026: 8 dari 34), angkanya bergeser karena komposisi
-- provinsi, bukan karena harga. Tanggal seperti itu tidak dipakai sebagai angka nasional.
--
-- Pembanding = median 20 hari publikasi terakhir atau 20 hari berikutnya, mana yang LEBIH KECIL:
-- penurunan sesaat tetap tertangkap (sebelum & sesudahnya tinggi), sedangkan perubahan cakupan
-- yang menetap di sumber diterima sebagai keadaan baru setelah +-11 hari publikasi.
with harian as (
    select
        jenis_pasar_id,
        tanggal,
        count(distinct kode_wilayah) filter (where kode_wilayah like 'prov-%') as n_provinsi,
        bool_or(kode_wilayah = 'nasional') as ada_nasional
    from {{ ref('fct_harga_harian') }}
    where not is_outlier
    group by all
),

jendela as (
    select
        *,
        median(n_provinsi) over sebelum as median_sebelum,
        case when count(*) over sesudah >= {{ var('cakupan_min_hari_sesudah') }}
            then median(n_provinsi) over sesudah end as median_sesudah
    from harian
    window
        sebelum as (
            partition by jenis_pasar_id order by tanggal
            rows between {{ var('cakupan_jendela') - 1 }} preceding and current row
        ),
        sesudah as (
            partition by jenis_pasar_id order by tanggal
            rows between 1 following and {{ var('cakupan_jendela') }} following
        )
)

select
    jenis_pasar_id,
    tanggal,
    ada_nasional,
    n_provinsi,
    cast(round(least(median_sebelum, coalesce(median_sesudah, median_sebelum))) as integer)
        as n_provinsi_biasa,
    n_provinsi >= {{ var('cakupan_min_rasio') }}
        * least(median_sebelum, coalesce(median_sesudah, median_sebelum)) as is_cukup
from jendela
