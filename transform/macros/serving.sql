{#- Perubahan persen dua desimal; NULL bila pembanding kosong/nol. -#}
{% macro persen(baru, lama) -%}
    round(100.0 * ({{ baru }} - {{ lama }}) / nullif({{ lama }}, 0), 2)
{%- endmacro %}

{#- Dua angka nasional sebanding bila jumlah provinsi penyusunnya mirip. Selain nasional
    (tanpa baris cakupan) selalu sebanding. -#}
{% macro sebanding(a, b) -%}
    coalesce(
        least({{ a }}.n_provinsi, {{ b }}.n_provinsi)
        >= {{ var('cakupan_min_rasio') }} * greatest({{ a }}.n_provinsi, {{ b }}.n_provinsi),
        true
    )
{%- endmacro %}
