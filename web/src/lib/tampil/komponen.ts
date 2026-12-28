// Potongan HTML yang sama dipakai saat build (set:html) dan di peramban (innerHTML).
import { angka, tanggalRingkas } from "../format";
import { html, raw, type Raw } from "../html";
import { KATA, PANAH, ubah, ubahPersen, type Ubah } from "../harga";
import { satuanPanjang } from "../nama";
import { posisi, warnaDari, type Rentang } from "../skala";

/** Angka rupiah dengan "Rp" hanya untuk pembaca layar (tampilannya angka saja). */
export const rp = (n: number): Raw => html`<span class="sr">Rp</span>${angka(n)}`;

const TURUN = raw(
  '<svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6l6 6 6-6"/></svg>',
);

/** Judul halaman sekaligus pemilih (tautan biasa; dengan JS membuka pencarian). */
export const pemilih = (nama: string, jenis: "bahan" | "wilayah", url: string): Raw =>
  html`<h1><a class="pilih" href="${url}" data-cari="${jenis}" aria-haspopup="dialog"><span>${nama}</span>${TURUN}</a></h1>`;

/** Perkiraan lebar angka (em) untuk font tipis bertracking rapat; dipakai CSS agar pas. */
export const lebarEm = (teks: string): number =>
  Math.round([...teks].reduce((n, c) => n + (c === "." || c === "," ? 0.21 : 0.555), 0) * 100) / 100;

export function angkaBesar(harga: number, satuan: string | null, kelas: "raksasa" | "besar", em?: number): Raw {
  const t = angka(harga);
  return html`<strong class="angka ${kelas}" style="--em:${em ?? lebarEm(t)}"><span aria-hidden="true">${t}</span><span class="sr">Rp${t}${satuan ? ` per ${satuan}` : ""}</span></strong>`;
}

/** "▲ Naik Rp11.400" tebal; arah selalu berupa kata, bukan warna saja. */
export function ubahRupiah(u: Ubah | null): Raw {
  if (!u) return html`<b class="netral">Belum ada pembanding</b>`;
  if (u.arah === "tetap") return html`<b class="netral">Tetap</b>`;
  return html`<b><span aria-hidden="true">${PANAH[u.arah]}</span> ${KATA[u.arah]} Rp${angka(u.selisih)}</b>`;
}

/** "dari minggu lalu" / "sejak minggu lalu" / "minggu lalu" sesuai jenis perubahannya. */
export const sejak = (u: Ubah | null): string => (!u ? "minggu lalu" : u.arah === "tetap" ? "sejak minggu lalu" : "dari minggu lalu");

export const perSatuan = (satuan: string | null): string => `Harga per ${satuanPanjang(satuan)}.`;

export interface Baris {
  nama: string;
  href: string;
  harga: number | null;
  /** Ditulis di sebelah nama bila harganya bertanggal lain dari yang lain. */
  tanggal?: string | null | undefined;
  /** Tanggal acuan: tahun ditulis bila `tanggal` dari tahun lain. */
  acuan?: string | undefined;
  /** Kolom kecil di kanan (perubahan atau selisih). */
  kanan?: Raw | string | undefined;
  terpilih?: boolean;
  id?: string | undefined;
}

export function baris(b: Baris): Raw {
  return html`<li><a class="baris${b.terpilih ? " on" : ""}" href="${b.href}"${b.id ? html` data-id="${b.id}"` : ""}${b.terpilih ? raw(' aria-current="true"') : ""}><span>${b.nama}${
    b.tanggal ? html` <small><span class="sr">harga per </span>${tanggalRingkas(b.tanggal, b.acuan ?? b.tanggal)}</small>` : ""
  }</span>${b.harga == null ? html`<b class="kosong">Belum ada data</b>` : html`<b>${rp(b.harga)}</b>`}${b.kanan != null ? html`<i>${b.kanan}</i>` : ""}</a></li>`;
}

export const daftar = (rows: Raw[], kelas = ""): Raw => html`<ul class="daftar ${kelas}">${rows}</ul>`;

/** Sel perubahan ringkas di daftar: "▲ 0,7%" / "Tetap", dengan kata untuk pembaca layar. */
export function selUbah(u: Ubah | null, pct: string): Raw {
  if (!u) return html`<span aria-hidden="true">–</span><span class="sr">belum ada pembanding</span>`;
  if (u.arah === "tetap") return html`Tetap`;
  return html`<span aria-hidden="true">${PANAH[u.arah]} </span><span class="sr">${KATA[u.arah]} </span>${pct}`;
}

/** Tiga pembanding di bawah grafik: minggu, bulan, dan tahun lalu. */
export function pembanding(kini: number, minggu: number | null, bulan: number | null, tahun: number | null): Raw {
  const isi = [
    ["Minggu lalu", minggu],
    ["Bulan lalu", bulan],
    ["Setahun lalu", tahun],
  ] as const;
  return html`<ul class="isi banding">${isi.map(
    ([n, h]) =>
      html`<li><strong>${ubahPersen(ubah(kini, h))}</strong><span class="lembut">${n}${h == null ? " belum ada data" : html` <span class="sr">Rp</span>${angka(h)}`}</span></li>`,
  )}</ul>`;
}

export interface TitikGaris {
  nama: string;
  /** Persen terhadap acuan. */
  p: number;
  terpilih?: boolean;
}

/** Garis titik: semua tempat/bahan pada satu garis, dipatok ke acuan nasional. */
export function garisTitik(
  titik: TitikGaris[],
  rentang: Rentang,
  o: { nasional: string; kiri: (string | Raw)[]; kanan: (string | Raw)[]; label: string },
): Raw {
  const x = (p: number) => (posisi(p, rentang) * 100).toFixed(2);
  const urut = [...titik].sort((a, b) => Number(a.terpilih ?? false) - Number(b.terpilih ?? false));
  const n = posisi(0, rentang);
  // Label acuan digeser ke dalam bila acuannya dekat tepi.
  const geser = n < 0.2 ? "0%" : n > 0.8 ? "-100%" : "-50%";
  return html`<div class="titik" role="img" aria-label="${o.label}"><div class="rel"><span class="nas" style="left:${x(0)}%"><em style="transform:translateX(${geser})">${o.nasional}</em></span>${urut.map(
    (t) => html`<i class="${t.terpilih ? "on" : ""}" style="left:${x(t.p)}%;background:${warnaDari(t.p, rentang)}" title="${t.nama}"></i>`,
  )}</div><div class="ket"><p>${o.kiri.map((s) => html`<span>${s} </span>`)}</p><p>${o.kanan.map((s) => html`<span>${s} </span>`)}</p></div></div>`;
}
