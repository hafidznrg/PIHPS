{{ config(materialized='table') }}
-- Sel dugaan salah input, satu baris per sel, dengan alasannya:
--
-- batas_absolut  harga di luar outlier_harga_min..outlier_harga_max. Menangkap salah input
--                berkepanjangan yang ikut mencemari median.
-- menyimpang     > outlier_faktor x (atau < 1/faktor) dari median seri itu sendiri. Pada
--                hari-hari terakhir seri (belum ada outlier_jendela hari sesudahnya) lonjakan
--                asli dan salah ketik terlihat sama, jadi harus JUGA > outlier_faktor_nasional x
--                dari harga nasional hari itu. Diuji ke data 2017-2026: tanda keliru turun dari
--                2.831 ke 1.091 sel, 303 dari 305 salah input tetap tertangkap. Nasional sendiri
--                tidak punya pembanding, jadi tetap ditahan.
-- terbawa        rata-rata (kategori, provinsi, nasional) yang memuat sel di atas dan bergeser
--                >= outlier_terbawa_min ke arah yang sama dari mediannya.
with nasional as (
    select tanggal, jenis_pasar_id, komoditas_id, harga
    from {{ ref('int_harga_median') }}
    where kode_wilayah = 'nasional'
),

calon as (
    select
        *,
        harga < {{ var('outlier_harga_min') }} or harga > {{ var('outlier_harga_max') }}
            as di_luar_batas
    from {{ ref('int_harga_median') }}
    where harga < {{ var('outlier_harga_min') }}
        or harga > {{ var('outlier_harga_max') }}
        or (
            jumlah_tetangga >= {{ var('outlier_min_tetangga') }}
            and (
                harga > {{ var('outlier_faktor') }} * harga_median
                or harga * {{ var('outlier_faktor') }} < harga_median
            )
        )
),

langsung as (
    select
        calon.*,
        case when calon.di_luar_batas then 'batas_absolut' else 'menyimpang' end as alasan,
        case
            when calon.harga > {{ var('outlier_harga_max') }} then true
            when calon.harga < {{ var('outlier_harga_min') }} then false
            else calon.harga > calon.harga_median
        end as terlalu_tinggi
    from calon
    left join nasional
        on calon.tanggal = nasional.tanggal
        and calon.jenis_pasar_id = nasional.jenis_pasar_id
        and calon.komoditas_id = nasional.komoditas_id
    where calon.di_luar_batas
        or calon.jumlah_sesudah >= {{ var('outlier_jendela') }}
        or calon.kode_wilayah = 'nasional'
        or nasional.harga is null
        or calon.harga > {{ var('outlier_faktor_nasional') }} * nasional.harga
        or calon.harga * {{ var('outlier_faktor_nasional') }} < nasional.harga
),

-- semua rata-rata yang memuat sel itu: {wilayah, provinsi, nasional} x {komoditas, kategori}
induk_wilayah as (
    select *, kode_wilayah as wilayah_induk from langsung
    union all
    select *, 'prov-' || provinsi_id from langsung where kode_wilayah like 'kab-%'
    union all
    select *, 'nasional' from langsung where kode_wilayah <> 'nasional'
),

induk as (
    select distinct
        i.tanggal,
        i.jenis_pasar_id,
        i.wilayah_induk as kode_wilayah,
        k.komoditas_id,
        i.terlalu_tinggi
    from induk_wilayah as i
    inner join {{ ref('dim_komoditas') }} as d on i.komoditas_id = d.komoditas_id
    cross join lateral (
        select unnest(list_distinct([d.komoditas_id, d.kategori_id])) as komoditas_id
    ) as k
),

terbawa as (
    select distinct m.tanggal, m.jenis_pasar_id, m.kode_wilayah, m.komoditas_id
    from induk
    inner join {{ ref('int_harga_median') }} as m
        on induk.tanggal = m.tanggal
        and induk.jenis_pasar_id = m.jenis_pasar_id
        and induk.kode_wilayah = m.kode_wilayah
        and induk.komoditas_id = m.komoditas_id
    where m.jumlah_tetangga >= {{ var('outlier_min_tetangga') }}
        and case when induk.terlalu_tinggi
            then m.harga >= (1 + {{ var('outlier_terbawa_min') }}) * m.harga_median
            else m.harga <= (1 - {{ var('outlier_terbawa_min') }}) * m.harga_median end
)

select tanggal, jenis_pasar_id, kode_wilayah, komoditas_id, alasan
from langsung
union all
select tanggal, jenis_pasar_id, kode_wilayah, komoditas_id, 'terbawa'
from terbawa
anti join langsung using (tanggal, jenis_pasar_id, kode_wilayah, komoditas_id)
