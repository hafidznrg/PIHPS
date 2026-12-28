// Skala warna & posisi terhadap rata-rata nasional. Dipatok ke persen dari nasional dengan
// setengah-lebar minimal 15%: selisih 1-2% tetap tampak berdekatan, bukan merah tua vs pucat.

export const SETENGAH_MIN = 15;

export const persenDari = (harga: number, acuan: number): number => (acuan > 0 ? ((harga - acuan) / acuan) * 100 : 0);

export type Rentang = readonly [number, number];

/** Rentang persen [bawah, atas]; selalu memuat -15..+15. */
export function rentangPersen(pct: number[]): Rentang {
  return [Math.min(-SETENGAH_MIN, ...pct), Math.max(SETENGAH_MIN, ...pct)];
}

/** Posisi 0..1 di dalam rentang (untuk garis titik). */
export function posisi(p: number, [lo, hi]: Rentang): number {
  return Math.max(0, Math.min(1, (p - lo) / (hi - lo)));
}

/**
 * Kepanasan 0..1 dengan nasional tepat di tengah. Tiap sisi diskalakan ke ujung rentangnya
 * (minimal 15%), jadi ujung warna = ujung garis titik bila selisihnya memang besar.
 */
export function panasDari(p: number, [lo, hi]: Rentang): number {
  return Math.max(0, Math.min(1, 0.5 + (0.5 * p) / (p < 0 ? -lo : hi)));
}

export const warnaDari = (p: number, r: Rentang): string => warnaPanas(panasDari(p, r));

/** Warna panas berjenjang: --h0 (murah) -> --h1 -> --h2 (mahal). */
export function warnaPanas(t: number): string {
  const x = Math.max(0, Math.min(1, t)) * 2;
  const i = x < 1 ? 0 : 1;
  return `color-mix(in oklab, var(--h${i + 1}) ${Math.round((x - i) * 100)}%, var(--h${i}))`;
}
