-- Angka nasional yang dipakai situs tidak boleh memuat rata-rata provinsi ber-outlier.
select b.tanggal, b.jenis_pasar_id, b.komoditas_id, b.harga
from {{ ref('srv_harga_bersih') }} as b
where b.kode_wilayah = 'nasional'
    and exists (
        select 1
        from {{ ref('fct_harga_harian') }} as f
        where f.is_outlier
            and f.kode_wilayah like 'prov-%'
            and f.tanggal = b.tanggal
            and f.jenis_pasar_id = b.jenis_pasar_id
            and f.komoditas_id = b.komoditas_id
    )
