// Logika harga yang murni (dipakai saat build dan di peramban).
import { angka, persen, tanggalBiasa } from "./format";
import type { Arah, CakupanNasional } from "./types";

export interface Ubah {
  arah: Arah;
  /** Selisih rupiah (bulat, selalu positif). */
  selisih: number;
  /** Persen (selalu positif). */
  pct: number;
}

/**
 * Perubahan dibanding harga lama. Dihitung dari rupiah bulat (yang juga ditampilkan) supaya
 * tidak muncul "Naik Rp0"; "tetap" bila persennya membulat ke 0,0%.
 */
export function ubah(kini: number, lalu: number | null | undefined): Ubah | null {
  if (lalu == null || lalu <= 0) return null;
  const d = Math.round(kini) - Math.round(lalu);
  const pct = (Math.abs(d) / Math.round(lalu)) * 100;
  const arah: Arah = d === 0 || pct < 0.05 ? "tetap" : d > 0 ? "naik" : "turun";
  return { arah, selisih: Math.abs(d), pct };
}

export const PANAH: Record<Arah, string> = { naik: "▲", turun: "▼", tetap: "" };
export const KATA: Record<Arah, string> = { naik: "Naik", turun: "Turun", tetap: "Tetap" };

/** "▲ Naik 15,4%" / "Tetap" / "Belum ada pembanding". */
export function ubahPersen(u: Ubah | null): string {
  if (!u) return "Belum ada pembanding";
  return u.arah === "tetap" ? "Tetap" : `${PANAH[u.arah]} ${KATA[u.arah]} ${persen(u.pct, { tanda: false })}`;
}

export interface Calon {
  id: string;
  aktif: boolean;
  harga: number;
  lalu: number | null;
}

/** Bahan pertama yang tampil: perubahan 7 hari terbesar (naik atau turun) di antara yang aktif. */
export function pilihBawaan(calon: Calon[]): string | undefined {
  const aktif = calon.filter((c) => c.aktif);
  const skor = (c: Calon) => ubah(c.harga, c.lalu)?.pct ?? -1;
  return [...aktif].sort((a, b) => skor(b) - skor(a))[0]?.id ?? calon[0]?.id;
}

/**
 * Kalimat cakupan angka nasional: jujur bila tanggal terbaru ditahan. `tanggal` = tanggal harga
 * bahan itu; lebih lama dari cakupannya bila angka terbarunya tidak ada atau memuat salah input.
 */
export function kalimatCakupan(c: CakupanNasional | undefined, tanggal?: string): string {
  if (!c) return "";
  if (tanggal && tanggal < c.tanggal)
    return `Angka nasional bahan ini per ${tanggalBiasa(tanggal)}. Angka yang lebih baru belum ada, atau tidak dipakai karena memuat harga daerah yang diduga salah input.`;
  const dasar = `Angka nasional adalah rata-rata ${c.n_provinsi} provinsi per ${tanggalBiasa(c.tanggal)}.`;
  return c.tanggal_terbaru > c.tanggal
    ? `${dasar} Data ${tanggalBiasa(c.tanggal_terbaru)} belum dipakai karena baru ada dari ${c.n_provinsi_terbaru} provinsi.`
    : dasar;
}

export interface Mata {
  nama: string;
  harga: number;
  tanggal: string;
}

export interface Jalur {
  judul: string;
  /** true bila harga tidak pernah turun dari mata rantai ke mata rantai: batang bisa ditumpuk. */
  menanjak: boolean;
  langkah: (Mata & { tambah: number | null })[];
}

/** Rantai produsen -> pedagang besar -> pasar tradisional (hanya yang datanya ada). */
export function jalurPasok(mata: Mata[], dariProdusen: boolean, sampaiPasar: boolean): Jalur | null {
  if (mata.length < 2) return null;
  const langkah = mata.map((m, i) => ({ ...m, tambah: i ? Math.round(m.harga) - Math.round(mata[i - 1]!.harga) : null }));
  const total = Math.round(mata[mata.length - 1]!.harga) - Math.round(mata[0]!.harga);
  let judul = "Harga di setiap jalur penjualan";
  if (dariProdusen && sampaiPasar) {
    judul =
      total > 0
        ? `Dari petani ke pasar, harganya bertambah ${angka(total)}`
        : total < 0
          ? `Harga di pasar ${angka(-total)} lebih rendah dari di petani`
          : "Harga di petani dan di pasar sama";
  }
  return { judul, menanjak: langkah.every((l) => (l.tambah ?? 0) >= 0), langkah };
}
