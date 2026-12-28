import { describe, expect, it } from "vitest";
import { rentangAda, rentangBawaan, tahunAwal, tren, type BahanTren, type DataTren } from "../../src/lib/tampil/tren";

const bahan: BahanTren = {
  id: "com_1", nama: "Beras", satuan: "kg", t: "2026-12-23", h: 120, w: 100, b: null, y: 90, aktif: true,
  harian: [110, 111, null, 115, 120],
  bulanan: [50, 95, 100, 105, 999],
};
const d: DataTren = {
  acuan: "2026-12-23",
  tempat: "Jawa Barat, pasar tradisional",
  hari: ["2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"],
  bulan: ["2019-03", "2026-02", "2026-10", "2026-11", "2026-12"],
  bahan: [bahan],
};
const titik = (s: string) =>
  JSON.parse(s.match(/data-titik="([^"]*)"/)![1]!.replaceAll("&quot;", '"').replaceAll("&#34;", '"')) as [number, number, string, string][];

describe("tren wilayah", () => {
  it("3 bulan memakai harga harian dan berakhir di harga terbaru tanpa titik ganda", () => {
    const r = tren(d, bahan, "bulan3", "/x/");
    expect(titik(r.grafik.value).map((t) => t[2])).toEqual(["110", "111", "115", "120"]);
    expect(titik(r.grafik.value)[0]![3]).toBe("17 Des");
    expect(r.bawah.value).toContain("harga harian");
    expect(r.grafik.value).toContain('<span class="akhir">23 Des</span>');
    expect(r.atas.value).toContain("Naik Rp20");
    expect(r.atas.value).toContain('href="/x/komoditas/com_1/"');
  });
  it("1 tahun memakai rata-rata bulanan; bulan berjalan diganti harga terbaru", () => {
    const r = tren(d, bahan, "tahun1", "/");
    expect(titik(r.grafik.value).map((t) => t[2])).toEqual(["90", "95", "100", "105", "120"]);
    expect(titik(r.grafik.value)[1]![3]).toBe("Feb 2026");
    expect(r.bawah.value).toContain("rata-rata bulanan");
    expect(r.bawah.value).toContain("Bulan tanpa data");
  });
  it("seluruh riwayat dimulai dari bulan pertama yang ada", () => {
    expect(titik(tren(d, bahan, "semua", "/").grafik.value)[0]![2]).toBe("50");
    expect(tahunAwal(d, bahan)).toBe("2019");
  });
  it("rentang yang datanya terlalu sedikit tidak ditawarkan", () => {
    expect(rentangAda(d, bahan)).toEqual(["bulan3", "tahun1", "semua"]);
    const lama = { ...bahan, t: "2020-09-24", aktif: false, harian: [null, null, null, null, null], bulanan: [50, null, null, null, null], y: null };
    expect(rentangAda(d, lama)).toEqual([]);
    expect(rentangBawaan([])).toBeUndefined();
    expect(rentangBawaan(["bulan3", "semua"])).toBe("semua");
    const r = tren(d, lama, undefined, "/");
    expect(r.grafik.value).toBe("");
    expect(r.bawah.value).toContain("belum cukup");
    expect(r.atas.value).toContain("Data lama");
    expect(r.atas.value).toContain("24 September 2020");
    expect(r.atas.value).not.toContain("minggu lalu");
  });
});
