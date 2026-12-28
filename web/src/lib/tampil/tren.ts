// Tren satu bahan di satu wilayah: angka, grafik, dan pembanding. Harga harian hanya tersedia
// untuk tiga bulan terakhir; rentang yang lebih panjang memakai rata-rata bulanan.
import { tanggalBiasa, tanggalRingkas } from "../format";
import { ubah } from "../harga";
import { html, type Raw } from "../html";
import { deret, type Bidang, type Deret } from "../kurva";
import { angkaBesar, pembanding, perSatuan, sejak, ubahRupiah } from "./komponen";
import { kurva } from "./kurva";

export interface BahanTren {
  id: string;
  nama: string;
  satuan: string | null;
  t: string;
  h: number;
  w: number | null;
  b: number | null;
  y: number | null;
  aktif: boolean;
  harian: (number | null)[];
  bulanan: (number | null)[];
}

export interface DataTren {
  acuan: string;
  /** Nama wilayah dan jenis pasar untuk label grafik. */
  tempat: string;
  hari: string[];
  /** Bulan "YYYY-MM". */
  bulan: string[];
  bahan: BahanTren[];
}

export type RentangTren = "bulan3" | "tahun1" | "semua";
export const RENTANG_TREN: RentangTren[] = ["bulan3", "tahun1", "semua"];

const LEBAR: Bidang = { H: 400, atas: 48, dasar: 304, ujung: 990 };
const SEMPIT: Bidang = { H: 300, atas: 56, dasar: 212, ujung: 974 };

function deretTren(d: DataTren, b: BahanTren, r: RentangTren): Deret {
  if (r === "bulan3") return deret(d.hari, b.harian, { tanggal: b.t, kini: b.h, tahun: null, jeda: 0 });
  // Rata-rata bulan diletakkan di tengah bulannya; bulan berjalan diwakili harga terbaru.
  const bulanIni = b.t.slice(0, 7);
  return deret(
    d.bulan.map((m) => `${m}-15`),
    b.bulanan.map((v, i) => (d.bulan[i]! < bulanIni ? v : null)),
    { tanggal: b.t, kini: b.h, tahun: r === "tahun1" ? 1 : null, setahunLalu: b.y, jeda: 0, celah: 45 },
  );
}

/** Rentang yang punya cukup titik untuk digambar; garis dari satu-dua titik akan menyesatkan. */
export const rentangAda = (d: DataTren, b: BahanTren): RentangTren[] =>
  RENTANG_TREN.filter((r) => deretTren(d, b, r).titik.length >= 4);

export const rentangBawaan = (ada: RentangTren[]): RentangTren | undefined =>
  ada.includes("tahun1") ? "tahun1" : (ada.find((r) => r === "semua") ?? ada[0]);

/** Tahun pertama yang punya data untuk bahan ini, untuk tombol "Sejak 2017". */
export function tahunAwal(d: DataTren, b: BahanTren): string {
  const i = b.bulanan.findIndex((v) => v != null);
  return (d.bulan[i] ?? b.t).slice(0, 4);
}

export function tren(d: DataTren, b: BahanTren, r: RentangTren | undefined, base: string): { atas: Raw; grafik: Raw; bawah: Raw } {
  const u = ubah(b.h, b.w);
  const atas = html`${angkaBesar(b.h, b.satuan, "besar")}<p class="ubah">${
    b.aktif ? html`${ubahRupiah(u)} ${sejak(u)}.` : html`<b class="netral">Data lama</b>, terakhir ${tanggalBiasa(b.t)}.`
  }<br>${perSatuan(b.satuan)}${b.aktif && b.t !== d.acuan ? ` Harga per ${tanggalBiasa(b.t)}.` : ""}<br><a class="taut" href="${base}komoditas/${b.id}/">Lihat harga nasional</a></p>`;
  if (!r) return { atas, grafik: html``, bawah: html`<div class="isi catatan"><p>Riwayat harga di sini belum cukup untuk digambar.</p></div>` };
  const seri = deretTren(d, b, r);
  const harian = r === "bulan3";
  const grafik = kurva(seri, {
    lebar: LEBAR,
    sempit: SEMPIT,
    rekor: true,
    skala: harian ? "hari" : "bulan",
    label: `Grafik harga ${b.nama} di ${d.tempat}`,
    satuan: b.satuan,
    akhir: tanggalRingkas(b.t, d.acuan),
  });
  const bawah = html`${b.aktif ? pembanding(b.h, b.w, b.b, b.y) : ""}<div class="isi catatan lembut"><p>Grafik memakai ${
    harian ? "harga harian" : "rata-rata bulanan"
  }. Grafik tidak dimulai dari nol.${seri.bolong ? ` ${harian ? "Hari" : "Bulan"} tanpa data disambung dengan garis.` : ""}</p></div>`;
  return { atas, grafik, bawah };
}
