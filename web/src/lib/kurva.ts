// Geometri grafik "cakrawala" (area harga yang berakhir tepat di harga terbaru). Murni:
// koordinat x 0..1000 (diregangkan selebar wadah), y dalam piksel.
import { bulanSaja, selisihHari } from "./format";

export interface Titik {
  /** Hari relatif terhadap tanggal harga terbaru (<= 0). */
  d: number;
  v: number;
  tanggal: string;
}

export interface Deret {
  titik: Titik[];
  /** Ada minggu tanpa data di tengah deret; garisnya disambung. */
  bolong: boolean;
}

/**
 * Deret mingguan sampai harga terbaru. Minggu berjalan diganti harga hari itu. Untuk rentang
 * setahun, titik pertama = harga setahun lalu bila ada. `jeda`: titik dalam sekian hari terakhir
 * dibuang; `celah`: jarak hari antar-titik yang dianggap bolong (bawaan untuk data mingguan).
 */
export function deret(
  minggu: string[],
  seri: (number | null)[],
  o: { tanggal: string; kini: number; tahun: number | null; setahunLalu?: number | null; jeda?: number; celah?: number },
): Deret {
  const mulai = o.tahun ? -365 * o.tahun : -Infinity;
  const titik: Titik[] = [];
  minggu.forEach((m, i) => {
    const v = seri[i];
    const d = selisihHari(o.tanggal, m);
    if (v != null && d > mulai && d < -(o.jeda ?? 6)) titik.push({ d, v, tanggal: m });
  });
  const bolong = titik.some((t, i) => i > 0 && t.d - titik[i - 1]!.d > (o.celah ?? 10));
  if (o.tahun === 1 && o.setahunLalu != null) titik.unshift({ d: -365, v: o.setahunLalu, tanggal: tambah(o.tanggal, -365) });
  titik.push({ d: 0, v: o.kini, tanggal: o.tanggal });
  return { titik, bolong };
}

const tambah = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);

export interface Bidang {
  H: number;
  /** Batas y puncak tertinggi. */
  atas: number;
  /** y harga terendah. */
  dasar: number;
  /** x titik terakhir (0..1000). */
  ujung: number;
  /** Di kiri `bebasX` puncak tidak boleh lebih tinggi dari `bebas` (angka besar menumpang). */
  bebas?: number;
  bebasX?: number;
}

export interface Bentuk {
  /** [x, y] per titik deret. */
  P: [number, number][];
  garis: string;
  area: string;
}

export function bentuk(titik: Titik[], b: Bidang): Bentuk {
  const x0 = Math.min(titik[0]?.d ?? -1, -1);
  const x = (d: number) => ((d - x0) / -x0) * b.ujung;
  const v = titik.map((t) => t.v);
  const lo = Math.min(...v);
  const hi = Math.max(...v);
  // Rentang minimal 30% dari harga tertinggi: perubahan kecil tidak tampak seperti jurang.
  const span = Math.max(hi - lo, hi * 0.3) || 1;
  let k = (b.dasar - b.atas) / span;
  for (const t of titik) {
    if (t.v <= lo) continue;
    const lim = b.bebas != null && x(t.d) < (b.bebasX ?? 0) ? b.bebas : b.atas;
    k = Math.min(k, (b.dasar - lim) / (t.v - lo));
  }
  const naik = b.bebas != null ? 0 : (b.dasar - b.atas - (hi - lo) * k) * 0.3;
  const P = titik.map((t): [number, number] => [x(t.d), b.dasar - naik - (t.v - lo) * k]);
  // Satu titik saja (riwayat belum ada): garis datar.
  const Q: [number, number][] = P.length === 1 ? [[0, P[0]![1]], P[0]!] : P;
  const garis = mulus(Q);
  const akhir = Q[Q.length - 1]!;
  return { P, garis, area: `${garis}L1000 ${f(akhir[1])}V${b.H}H0Z` };
}

const f = (n: number) => n.toFixed(1);

/** Kurva kubik monoton: halus tanpa melampaui nilai data. */
export function mulus(P: [number, number][]): string {
  const n = P.length;
  if (n === 0) return "";
  const s: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    const dx = P[i + 1]![0] - P[i]![0];
    s.push(dx === 0 ? 0 : (P[i + 1]![1] - P[i]![1]) / dx);
  }
  const m = P.map((_, i) => {
    if (i === 0) return s[0] ?? 0;
    if (i === n - 1) return s[n - 2] ?? 0;
    const a = s[i - 1]!;
    const b = s[i]!;
    return a * b <= 0 ? 0 : (2 * a * b) / (a + b);
  });
  let d = `M${f(P[0]![0])} ${f(P[0]![1])}`;
  for (let i = 0; i < n - 1; i++) {
    const [ax, ay] = P[i]!;
    const [bx, by] = P[i + 1]!;
    const h = (bx - ax) / 3;
    d += `C${f(ax + h)} ${f(ay + m[i]! * h)} ${f(bx - h)} ${f(by - m[i + 1]! * h)} ${f(bx)} ${f(by)}`;
  }
  return d;
}

export interface Tanda {
  /** Posisi 0..1000. */
  x: number;
  label: string;
  /** Tahun pada label Januari; disembunyikan di layar sempit. */
  tahun?: number;
  /** Disembunyikan di layar sempit. */
  jarang: boolean;
}

/** Label sumbu waktu: per bulan (tiga bulan), per triwulan (≤ ±1 tahun) atau per tahun. */
export function sumbu(titik: Titik[], ujung: number): Tanda[] {
  const akhir = titik[titik.length - 1];
  if (!akhir) return [];
  const x0 = Math.min(titik[0]!.d, -1);
  const x = (iso: string) => ((selisihHari(akhir.tanggal, iso) - x0) / -x0) * ujung;
  const th = Number(akhir.tanggal.slice(0, 4));
  const out: Tanda[] = [];
  if (-x0 < 130) {
    // Tiga bulan: label tiap awal bulan.
    for (let i = 5; i >= 0; i--) {
      const iso = new Date(Date.UTC(th, Number(akhir.tanggal.slice(5, 7)) - 1 - i, 1)).toISOString().slice(0, 10);
      out.push({ x: x(iso), label: bulanSaja(iso), jarang: false });
    }
  } else if (-x0 < 400) {
    for (let y = th - 1; y <= th; y++)
      for (const m of ["01", "04", "07", "10"]) {
        const iso = `${y}-${m}-01`;
        out.push({ x: x(iso), label: bulanSaja(iso), ...(m === "01" ? { tahun: y } : {}), jarang: false });
      }
  } else {
    const awal = Number(titik[0]!.tanggal.slice(0, 4));
    for (let y = awal + 1; y <= th; y++) out.push({ x: x(`${y}-01-01`), label: String(y), jarang: -x0 > 1200 && y % 2 !== 0 });
  }
  // Sisakan ruang untuk label tanggal terakhir di ujung kanan.
  return out.filter((t) => t.x >= 0 && t.x < ujung * 0.9);
}
