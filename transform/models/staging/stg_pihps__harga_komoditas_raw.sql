{{ config(materialized='table') }}
-- Format lebar GetGridDataKomoditas -> panjang: satu file = satu komoditas untuk semua wilayah.
-- Kolomnya sama dengan bagian GetGridDataDaerah di stg_pihps__harga_raw, yang menggabungkan
-- keduanya. Respons hanya menyebut NAMA wilayah; id-nya dicari di snapshot referensi. Nama
-- yang belum terpetakan menghasilkan kode_wilayah NULL (lihat tes assert_wilayah_terpetakan).
with records as (
    {{ raw_records("endpoint=grid_komoditas/*/*/*/*.json.gz", "GetGridDataKomoditas") }}
      and m.records > 0
),

baris as (
    select
        *,
        trim(rec ->> 'name') as nama_wilayah,
        try_cast(rec ->> 'level' as integer) as level_baris
    from records
    where json_keys(rec) <> []
),

-- Baris kab/kota (level 2) mengikuti baris provinsinya (level 1) dalam urutan respons.
berinduk as (
    select
        *,
        last_value(case when level_baris = 1 then nama_wilayah end ignore nulls) over (
            partition by path order by urutan_rec
            rows between unbounded preceding and current row
        ) as nama_provinsi
    from baris
),

provinsi as (
    select {{ norm_name('nama') }} as nama_norm, arg_max(provinsi_id, _ingested_at) as provinsi_id
    from {{ ref('stg_pihps__ref_provinsi') }}
    group by all
),

kabkota as (
    select
        provinsi_id,
        {{ norm_name('nama') }} as nama_norm,
        arg_max(kabkota_id, _ingested_at) as kabkota_id
    from {{ ref('stg_pihps__ref_kabkota') }}
    group by all
),

komoditas as (
    select komoditas_id, arg_max(nama, _ingested_at) as nama
    from {{ ref('stg_pihps__ref_komoditas') }}
    group by all
),

terpetakan as (
    select
        berinduk.*,
        provinsi.provinsi_id,
        kabkota.kabkota_id,
        komoditas.nama as nama_komoditas,
        unnest(json_keys(berinduk.rec)) as kolom
    from berinduk
    left join provinsi
        on berinduk.level_baris >= 1
        and {{ norm_name('berinduk.nama_provinsi') }} = provinsi.nama_norm
    left join kabkota
        on berinduk.level_baris = 2
        and provinsi.provinsi_id = kabkota.provinsi_id
        and {{ norm_name('berinduk.nama_wilayah') }} = kabkota.nama_norm
    left join komoditas on berinduk.level_id = komoditas.komoditas_id
)

select
    cast(try_strptime(kolom, '%d/%m/%Y') as date) as tanggal,
    price_type_id as jenis_pasar_id,
    jenis_pasar,
    case level_baris when 0 then 'nasional' when 1 then 'provinsi' when 2 then 'kabkota' end
        as level_wilayah,
    case level_baris
        when 0 then 'nasional'
        when 1 then 'prov-' || provinsi_id
        when 2 then 'kab-' || kabkota_id
    end as kode_wilayah,
    provinsi_id,
    kabkota_id,
    nama_wilayah,
    level_id as komoditas_id,
    nama_komoditas,
    {{ norm_name('nama_komoditas') }} as nama_komoditas_norm,
    case when level_id like 'cat%' then 1 else 2 end as level_komoditas,
    rec ->> kolom as harga_raw,
    {{ parse_harga('rec ->> kolom') }} as harga,
    run_id as _run_id,
    ingest_date as _ingest_date,
    fetched_at as _ingested_at,
    path as _source_path
from terpetakan
where regexp_matches(kolom, '^\d{2}/\d{2}/\d{4}$')
