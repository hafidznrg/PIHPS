import { describe, expect, it } from "vitest";
import { kelompokkan, pembuka } from "../../src/lib/banding";
import { jalurPasok, kalimatCakupan, pilihBawaan, ubah, ubahPersen } from "../../src/lib/harga";
import { bentuk, deret, mulus, sumbu } from "../../src/lib/kurva";
import { panasDari, persenDari, posisi, rentangPersen } from "../../src/lib/skala";
import type { Terkini } from "../../src/lib/types";

describe("perubahan harga", () => {
  it("arah selalu punya kata; tanpa pembanding tidak dikarang", () => {
    expect(ubah(85250, 73850)).toMatchObject({ arah: "naik", selisih: 11400 });
    expect(ubahPersen(ubah(85250, 73850))).toBe("▲ Naik 15,4%");
    expect(ubahPersen(ubah(90, 100))).toBe("▼ Turun 10,0%");
    expect(ubahPersen(ubah(100, null))).toBe("Belum ada pembanding");
    expect(ubah(100, 0)).toBeNull();
  });
  it("harga berdesimal yang membulat sama ditulis tetap, bukan naik Rp0", () => {
    expect(ubah(15000.4, 14999.6)).toMatchObject({ arah: "tetap", selisih: 0 });
    expect(ubah(1_000_001, 1_000_000)?.arah).toBe("tetap");
  });
  it("bahan bawaan: perubahan terbesar ke arah mana pun, hanya yang aktif", () => {
    const c = (id: string, harga: number, lalu: number | null, aktif = true) => ({ id, harga, lalu, aktif });
    expect(pilihBawaan([c("a", 110, 100), c("b", 80, 100), c("c", 300, 100, false)])).toBe("b");
    expect(pilihBawaan([c("a", 100, null), c("b", 100, 100)])).toBe("b");
    expect(pilihBawaan([c("z", 1, 1, false)])).toBe("z");
    expect(pilihBawaan([])).toBeUndefined();
  });
  it("cakupan nasional menyebut tanggal yang ditahan", () => {
    const c = { jenis_pasar_id: 1 as const, tanggal: "2026-12-23", n_provinsi: 34, tanggal_terbaru: "2026-12-25", n_provinsi_terbaru: 8 };
    expect(kalimatCakupan(c)).toContain("34 provinsi per 23 Desember 2026. Data 25 Desember 2026 belum dipakai karena baru ada dari 8 provinsi.");
    expect(kalimatCakupan({ ...c, tanggal_terbaru: c.tanggal })).not.toContain("belum dipakai");
    expect(kalimatCakupan(undefined)).toBe("");
    expect(kalimatCakupan(c, c.tanggal)).toBe(kalimatCakupan(c));
    // harga bahan ini ditahan: cakupan tanggal yang lebih baru bukan miliknya
    const ditahan = kalimatCakupan(c, "2026-12-22");
    expect(ditahan).toContain("per 22 Desember 2026");
    expect(ditahan).toContain("salah input");
    expect(ditahan).not.toContain("34 provinsi");
  });
  it("rantai pasok: judul mengikuti arah, batang ditumpuk hanya bila tidak pernah turun", () => {
    const m = (...h: number[]) => h.map((harga, i) => ({ nama: `m${i}`, harga, tanggal: "2026-12-01" }));
    const naik = jalurPasok(m(100, 120, 150), true, true)!;
    expect(naik.judul).toBe("Dari petani ke pasar, harganya bertambah 50");
    expect(naik.menanjak).toBe(true);
    expect(naik.langkah.map((l) => l.tambah)).toEqual([null, 20, 30]);
    expect(jalurPasok(m(100, 90, 130), true, true)!.menanjak).toBe(false);
    expect(jalurPasok(m(100, 80), true, true)!.judul).toContain("lebih rendah");
    expect(jalurPasok(m(100, 120), false, true)!.judul).toBe("Harga di setiap jalur penjualan");
    expect(jalurPasok(m(100), true, false)).toBeNull();
  });
});

describe("skala terhadap nasional", () => {
  it("selisih kecil tidak tampak dramatis: setengah-lebar minimal 15%", () => {
    const r = rentangPersen([-1, 2]);
    expect(r).toEqual([-15, 15]);
    expect(posisi(2, r) - posisi(-1, r)).toBeCloseTo(0.1);
    expect(panasDari(2, r)).toBeLessThan(0.6);
    expect(panasDari(-1, r)).toBeGreaterThan(0.4);
  });
  it("nasional di tengah warna; ujung rentang lebar mencapai warna ujung", () => {
    const r = rentangPersen([-50, 70]);
    expect(panasDari(0, r)).toBe(0.5);
    expect(panasDari(-50, r)).toBe(0);
    expect(panasDari(70, r)).toBe(1);
    expect(posisi(-50, r)).toBe(0);
    expect(persenDari(110, 100)).toBeCloseTo(10);
    expect(persenDari(110, 0)).toBe(0);
  });
});

describe("kurva", () => {
  const minggu = ["2025-01-06", "2025-12-07", "2025-12-14", "2026-12-07", "2026-12-14", "2026-12-21"];
  const o = { tanggal: "2026-12-23", kini: 130, tahun: 1, setahunLalu: 90 };

  it("berakhir tepat di harga terbaru, diawali harga setahun lalu, melewati nilai kosong", () => {
    const d = deret(minggu, [50, 1, 100, null, 120, 999], o);
    expect(d.titik.map((t) => t.v)).toEqual([90, 120, 130]);
    expect(d.titik[0]!.d).toBe(-365);
    expect(d.titik.at(-1)).toMatchObject({ d: 0, tanggal: "2026-12-23" });
  });
  it("menandai minggu yang bolong", () => {
    const d = deret(["2026-11-02", "2026-11-09", "2026-12-07"], [1, 2, 3], { tanggal: "2026-12-23", kini: 4, tahun: null });
    expect(d.bolong).toBe(true);
    expect(deret(["2026-12-07", "2026-12-14"], [1, 2], { tanggal: "2026-12-23", kini: 3, tahun: null }).bolong).toBe(false);
  });
  it("geometri tetap di dalam bidang dan menghormati ruang angka besar", () => {
    const d = deret(minggu, [50, 60, 100, 80, 120, 0], { ...o, tahun: null }).titik;
    const g = bentuk(d, { H: 332, atas: 48, dasar: 276, ujung: 990, bebas: 116, bebasX: 750 });
    expect(g.P.at(-1)![0]).toBe(990);
    for (const [x, y] of g.P) {
      expect(y).toBeGreaterThanOrEqual((x < 750 ? 116 : 48) - 0.001);
      expect(y).toBeLessThanOrEqual(276);
    }
    expect(g.area).toContain("V332H0Z");
  });
  it("perubahan kecil tidak digambar seperti jurang; satu titik jadi garis datar", () => {
    const g = bentuk(deret(["2026-12-07"], [100], { tanggal: "2026-12-23", kini: 101, tahun: null }).titik, { H: 300, atas: 0, dasar: 300, ujung: 1000 });
    expect(Math.abs(g.P[0]![1] - g.P[1]![1])).toBeLessThan(15);
    const satu = bentuk(deret([], [], { tanggal: "2026-12-23", kini: 5, tahun: null }).titik, { H: 300, atas: 0, dasar: 300, ujung: 1000 });
    expect(satu.garis).not.toContain("NaN");
  });
  it("kurva monoton tidak melampaui data", () => {
    const angka = mulus([[0, 100], [10, 100], [20, 0], [30, 0]]).match(/-?\d+\.\d/g)!.map(Number);
    for (const y of angka.filter((_, i) => i % 2)) expect(y >= 0 && y <= 100).toBe(true);
  });
  it("label sumbu: triwulan untuk setahun, tahun untuk riwayat panjang", () => {
    const setahun = sumbu(deret([], [], o).titik, 990);
    expect(setahun.map((t) => t.label)).toContain("Apr");
    expect(setahun.find((t) => t.label === "Jan")?.tahun).toBe(2026);
    const panjang = sumbu(deret(["2017-06-05", "2020-01-06"], [1, 2], { tanggal: "2026-12-23", kini: 3, tahun: null }).titik, 990);
    expect(panjang.map((t) => t.label)).toContain("2018");
    expect(panjang.every((t) => t.x < 900)).toBe(true);
  });
});

describe("perbandingan wilayah", () => {
  const t = (selisih: number | null, aktif = true) => ({ selisih_pct_nasional: selisih, is_aktif: aktif }) as Terkini;
  it("mengelompokkan dan memimpin dengan kelompok terbanyak", () => {
    const k = kelompokkan([t(-5), t(-20), t(3), t(0), t(null), t(9, false)]);
    expect(k.murah.map((x) => x.selisih_pct_nasional)).toEqual([-20, -5]);
    expect([k.mahal.length, k.sama.length, k.tanpa.length, k.lama.length]).toEqual([1, 1, 1, 1]);
    expect(pembuka(k)).toEqual({ angka: 2, kalimat: "dari 4 bahan lebih murah daripada rata-rata nasional." });
  });
  it("tidak pernah menulis 0 dari 0", () => {
    expect(pembuka(kelompokkan([]))).toBeNull();
    expect(pembuka(kelompokkan([t(1, false)]))).toBeNull();
    expect(pembuka(kelompokkan([t(null), t(null)]))?.kalimat).toContain("belum bisa dibandingkan");
    expect(pembuka(kelompokkan([t(0)]))).toEqual({ angka: 1, kalimat: "dari 1 bahan harganya sama dengan rata-rata nasional." });
  });
});
