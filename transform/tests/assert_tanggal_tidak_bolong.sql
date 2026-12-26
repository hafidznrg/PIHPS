{{ config(severity='warn') }}
-- Hari kerja tanpa harga nasional sama sekali, per jenis pasar. Run mingguan 31 hari menambal
-- celah yang belakangan dilengkapi BI; yang masih muncul di sini berarti sumbernya memang kosong
-- atau perlu backfill manual. 7 hari terakhir dilewati (data masih bisa menyusul), dan seri yang
-- berhenti total dijaga pihps.freshness. Sejak 2019:
-- sebelumnya data produsen memang belum rutin. Per 26 Des 2026 tidak ada celah.
with hari as (
    select tanggal
    from {{ ref('dim_tanggal') }}
    where is_hari_kerja and tanggal >= date '2019-01-01' and tanggal < current_date - 7
),
ada as (
    select distinct jenis_pasar_id, tanggal
    from {{ ref('fct_harga_harian') }}
    where kode_wilayah = 'nasional'
),
pasar as (
    select jenis_pasar_id, min(tanggal) as mulai, max(tanggal) as akhir
    from ada
    group by all
)
select pasar.jenis_pasar_id, hari.tanggal
from hari
inner join pasar on hari.tanggal between pasar.mulai and pasar.akhir
left join ada on ada.jenis_pasar_id = pasar.jenis_pasar_id and ada.tanggal = hari.tanggal
where ada.tanggal is null
