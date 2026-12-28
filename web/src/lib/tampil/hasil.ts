// Hasil kueri sebagai tabel; bila bentuknya "label/waktu + angka", angkanya juga jadi batang.
import { html, raw, type Raw } from "../html";
import type { Hasil } from "../duck";

const fmt = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 2 });
const ANGKA = /Int|Float|Decimal/;

/** Indeks kolom yang digambar sebagai batang, atau -1. */
export function kolomBatang(h: Hasil): number {
  const pertama = h.kolom[0];
  if (!pertama || h.baris.length < 2) return -1;
  const label = /Utf8|Date|Timestamp/.test(pertama.tipe) || /^(tahun|bulan|minggu|tanggal)$/.test(pertama.nama);
  if (!label) return -1;
  const i = h.kolom.findIndex((k, j) => j > 0 && ANGKA.test(k.tipe));
  if (i < 0) return -1;
  const v = h.baris.map((r) => r[i]).filter((x) => x != null);
  return v.every((x) => typeof x === "number" && x >= 0) && v.some((x) => (x as number) > 0) ? i : -1;
}

export function tabelHasil(judul: string, h: Hasil): Raw {
  if (h.kolom.length === 0) return html`<p class="lembut">Selesai (${h.ms.toFixed(0)} ms).</p>`;
  const b = kolomBatang(h);
  const maks = b < 0 ? 0 : Math.max(...h.baris.map((r) => Number(r[b] ?? 0)));
  const angka = (i: number) => ANGKA.test(h.kolom[i]!.tipe);
  const head = h.kolom.map((k, i) => html`<th class="${angka(i) ? "r" : ""}" scope="col">${k.nama}</th>`);
  const body = h.baris.map(
    (r) =>
      html`<tr>${r.map((v, i) => html`<td class="${angka(i) ? "r" : ""}">${v == null ? "∅" : typeof v === "number" ? (/^tahun$/.test(h.kolom[i]!.nama) ? String(v) : fmt.format(v)) : String(v)}</td>`)}${
        b < 0 ? "" : html`<td class="g" aria-hidden="true">${raw(`<i style="width:${((Number(r[b] ?? 0) / maks) * 100).toFixed(2)}%"></i>`)}</td>`
      }</tr>`,
  );
  const ket = `${h.total.toLocaleString("id-ID")} baris${h.total > h.baris.length ? `, ${h.baris.length.toLocaleString("id-ID")} ditampilkan` : ""}.`;
  return html`<h2>${judul}</h2><div class="gulir" tabindex="0" role="region" aria-label="Hasil kueri"><table class="tabel"><thead><tr>${head}${
    b < 0 ? "" : html`<td class="g"></td>`
  }</tr></thead><tbody>${body}</tbody></table></div><p class="lembut">${ket}</p>`;
}
