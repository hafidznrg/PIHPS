// Rincian bahan: angka, grafik, dan pembanding untuk satu jenis pasar.
import { angka, tanggalBiasa, tanggalRingkas } from "../format";
import { html, type Raw } from "../html";
import { kalimatCakupan, ubah, ubahPersen } from "../harga";
import { deret, type Bidang } from "../kurva";
import type { CakupanNasional } from "../types";
import { angkaBesar, perSatuan, sejak, ubahRupiah } from "./komponen";
import { kurva } from "./kurva";

export interface PasarRincian {
  id: number;
  nama: string;
  t: string;
  h: number;
  w: number | null;
  b: number | null;
  y: number | null;
  aktif: boolean;
  seri: (number | null)[];
  cakupan?: CakupanNasional | undefined;
}

export interface DataRincian {
  id: string;
  satuan: string | null;
  acuan: string;
  minggu: string[];
  pasar: PasarRincian[];
}

/** 0 = seluruh riwayat. */
export type Rentang = 0 | 1 | 3;

const LEBAR: Bidang = { H: 400, atas: 48, dasar: 304, ujung: 990 };
const SEMPIT: Bidang = { H: 300, atas: 56, dasar: 212, ujung: 974 };

export function rincian(d: DataRincian, p: PasarRincian, tahun: Rentang, nama: string): { atas: Raw; grafik: Raw; bawah: Raw } {
  const u = ubah(p.h, p.w);
  const lama = p.t !== d.acuan;
  const seri = deret(d.minggu, p.seri, { tanggal: p.t, kini: p.h, tahun: tahun || null, setahunLalu: p.y });
  const di = p.id === 1 ? "" : ` di ${p.nama.toLowerCase()}`;
  const atas = html`${angkaBesar(p.h, d.satuan, "besar")}<p class="ubah">${ubahRupiah(u)} ${sejak(u)}${di}.<br>${perSatuan(d.satuan)}${
    !p.aktif ? ` Data lama, terakhir ${tanggalBiasa(p.t)}.` : lama ? ` Harga per ${tanggalBiasa(p.t)}.` : ""
  }</p>`;
  const grafik = kurva(seri, {
    lebar: LEBAR,
    sempit: SEMPIT,
    rekor: true,
    label: `Grafik harga ${nama} di ${p.nama.toLowerCase()}`,
    satuan: d.satuan,
    akhir: tanggalRingkas(p.t, d.acuan),
  });
  const banding = (
    [
      ["Minggu lalu", p.w],
      ["Bulan lalu", p.b],
      ["Setahun lalu", p.y],
    ] as const
  ).map(
    ([n, h]) =>
      html`<li><strong>${ubahPersen(ubah(p.h, h))}</strong><span class="lembut">${n}${h == null ? " belum ada data" : html` <span class="sr">Rp</span>${angka(h)}`}</span></li>`,
  );
  const bawah = html`<ul class="isi banding">${banding}</ul><div class="isi catatan lembut"><p>Grafik memakai rata-rata mingguan. Grafik tidak dimulai dari nol.${
    seri.bolong ? " Minggu tanpa data disambung dengan garis." : ""
  }</p>${p.cakupan ? html`<p>${kalimatCakupan(p.cakupan)}</p>` : ""}</div>`;
  return { atas, grafik, bawah };
}
