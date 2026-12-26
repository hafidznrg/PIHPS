-- Harga nasional terkini di situs (juga tanggal acuan) tidak boleh berasal dari tanggal yang
-- baru dilaporkan sebagian kecil provinsi: perubahannya mencerminkan komposisi, bukan harga.
select t.jenis_pasar_id, t.komoditas_id, t.tanggal, c.n_provinsi, c.n_provinsi_biasa
from {{ ref('srv_harga_terkini') }} as t
inner join {{ ref('srv_cakupan_nasional') }} as c using (jenis_pasar_id, tanggal)
where t.kode_wilayah = 'nasional' and not c.is_cukup
union all
select c.jenis_pasar_id, null, c.tanggal, c.n_provinsi, c.n_provinsi_biasa
from {{ ref('srv_tanggal_acuan') }} as a
inner join {{ ref('srv_cakupan_nasional') }} as c
    on c.jenis_pasar_id = 1 and a.tanggal_acuan = c.tanggal
where not c.is_cukup
