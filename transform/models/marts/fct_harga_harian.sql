{{
  config(
    location=var('out_root') ~ '/marts/fct_harga_harian',
    options={'partition_by': 'tahun', 'overwrite': true}
  )
}}
-- Fakta harga harian. Grain: tanggal x jenis_pasar x wilayah x komoditas (termasuk baris
-- kategori = rata-rata BI; bedakan lewat dim_komoditas.tipe). Hanya sel yang berharga:
-- nilai kosong ('-') tetap ada di staging untuk audit.
--
-- is_outlier MENANDAI (tidak membuang) dugaan salah input di sumber, mis. digit kurang/lebih
-- satu (13.900 vs 139.000), termasuk rata-rata yang tercemar olehnya. Aturan & alasan_outlier:
-- lihat int_outlier. Serving memakai sel tanpa outlier.
with wilayah as (
    select wilayah_sk, kode_wilayah, valid_from, valid_to
    from {{ ref('dim_wilayah') }}
)

select
    harga.tanggal,
    harga.jenis_pasar_id,
    harga.kode_wilayah,
    wilayah.wilayah_sk,
    harga.komoditas_id,
    harga.level_komoditas,
    harga.harga,
    outlier.alasan is not null as is_outlier,
    outlier.alasan as alasan_outlier,
    cast(round(harga.harga_median) as bigint) as harga_median_sekitar,
    harga._ingested_at,
    harga._run_id,
    harga.tahun
from {{ ref('int_harga_median') }} as harga
left join {{ ref('int_outlier') }} as outlier
    on harga.tanggal = outlier.tanggal
    and harga.jenis_pasar_id = outlier.jenis_pasar_id
    and harga.kode_wilayah = outlier.kode_wilayah
    and harga.komoditas_id = outlier.komoditas_id
left join wilayah
    on harga.kode_wilayah = wilayah.kode_wilayah
    and harga.tanggal >= wilayah.valid_from
    and (wilayah.valid_to is null or harga.tanggal < wilayah.valid_to)
order by harga.kode_wilayah, harga.komoditas_id, harga.jenis_pasar_id, harga.tanggal
