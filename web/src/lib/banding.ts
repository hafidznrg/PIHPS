// Perbandingan satu wilayah dengan rata-rata nasional.
import type { Terkini } from "./types";

export interface Kelompok {
  murah: Terkini[];
  mahal: Terkini[];
  sama: Terkini[];
  /** Harga baru tetapi tidak ada pembanding nasional. */
  tanpa: Terkini[];
  /** Harga sudah lama tidak diperbarui. */
  lama: Terkini[];
}

export function kelompokkan(rows: Terkini[]): Kelompok {
  const k: Kelompok = { murah: [], mahal: [], sama: [], tanpa: [], lama: [] };
  for (const t of rows) {
    const s = t.selisih_pct_nasional;
    if (!t.is_aktif) k.lama.push(t);
    else if (s == null) k.tanpa.push(t);
    else if (Math.abs(s) < 0.05) k.sama.push(t);
    else (s < 0 ? k.murah : k.mahal).push(t);
  }
  k.murah.sort((a, b) => a.selisih_pct_nasional! - b.selisih_pct_nasional!);
  k.mahal.sort((a, b) => b.selisih_pct_nasional! - a.selisih_pct_nasional!);
  return k;
}

export interface Pembuka {
  angka: number;
  kalimat: string;
}

/** Kalimat utama halaman wilayah. Tidak pernah "0 dari 0". */
export function pembuka(k: Kelompok): Pembuka | null {
  const dibanding = k.murah.length + k.mahal.length + k.sama.length;
  if (dibanding) {
    const lebih = k.murah.length >= k.mahal.length;
    const n = lebih ? k.murah.length : k.mahal.length;
    if (n === 0) return { angka: dibanding, kalimat: `dari ${dibanding} bahan harganya sama dengan rata-rata nasional.` };
    return { angka: n, kalimat: `dari ${dibanding} bahan lebih ${lebih ? "murah" : "mahal"} daripada rata-rata nasional.` };
  }
  if (k.tanpa.length) return { angka: k.tanpa.length, kalimat: "bahan punya harga di sini, belum bisa dibandingkan dengan nasional." };
  return null;
}
