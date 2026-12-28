// Nama pendek untuk layar: nama PIHPS ("Beras Kualitas Medium I") terlalu panjang untuk daftar
// tiga kolom. Data & kontrak tidak diubah; hanya tampilannya.

const BUANG = [/ Kualitas\b/g, / Ras Segar\b/g, / Ukuran Sedang\b/g, / Bermerk\b/g, / Goreng\b/g, / Pasir\b/g];

export function namaBahan(nama: string): string {
  const pendek = BUANG.reduce((s, r) => s.replace(r, ""), nama);
  // Huruf kapital hanya di awal; angka Romawi tetap kapital.
  return pendek
    .split(" ")
    .map((k, i) => (i === 0 || /^[IVX]+$/.test(k) ? k : k.toLowerCase()))
    .join(" ");
}

export const namaWilayah = (nama: string): string => nama.replace(/^Kepulauan Bangka Belitung$/i, "Bangka Belitung");

const SATUAN: Record<string, string> = { kg: "kilogram", l: "liter", lt: "liter" };

/** "kg" -> "kilogram"; satuan tak dikenal ditulis apa adanya. */
export const satuanPanjang = (s: string | null | undefined): string => (s ? (SATUAN[s.toLowerCase()] ?? s) : "satuan");
