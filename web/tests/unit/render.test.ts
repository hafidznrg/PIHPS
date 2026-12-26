import { describe, expect, it } from "vitest";
import { badgeArah, cakupanHtml, gridKomoditas, hitungHtml, judulInsight, kartu, penggerak, ringkasan, sorotanHtml, sparkline, tanggalPasar, ubahRingkas, type RenderCtx } from "../../src/lib/render";
import { keCsv } from "../../src/lib/duck";
import { kelasOf, legendaPeta, nasionalDari, palingTimpang, ringkas, ringkasPeta, sorotanPeta, tabelPeta } from "../../src/lib/peta";
import type { Komoditas, PasarWilayah, PetaBaris, Terkini } from "../../src/lib/types";

const kom = (id: `com_${number}` | `cat_${number}`, nama: string, level: 1 | 2): Komoditas => ({
  id,
  nama,
  tipe: level === 1 ? "kategori" : "komoditas",
  level,
  kategori_id: "cat_1",
  satuan: "kg",
  urutan: 1,
  het: null,
});

const ctx: RenderCtx = {
  base: "/PIHPS/",
  komoditas: new Map([
    ["cat_1", kom("cat_1", "Beras", 1)],
    ["com_1", kom("com_1", "Beras <Bawah>", 2)],
    ["com_2", kom("com_2", "Beras Medium", 2)],
  ]),
  kategori: [{ id: "cat_1", nama: "Beras", urutan: 1, komoditas: ["com_1", "com_2"] }],
  isNasional: false,
};

const t = (over: Partial<Terkini> = {}): Terkini => ({
  komoditas_id: "com_1",
  tanggal: "2026-10-30",
  harga: 16450,
  tanggal_sebelumnya: "2026-10-29",
  harga_sebelumnya: 16400,
  harga_7h: 16000,
  harga_30h: 15800,
  harga_1th: 15000,
  perubahan_pct_sebelumnya: 0.3,
  perubahan_pct_7h: 2.81,
  perubahan_pct_30h: 4.1,
  perubahan_pct_1th: 9.67,
  arah_7h: "naik",
  selisih_pct_nasional: 12.4,
  is_aktif: true,
  ...over,
});

describe("sparkline", () => {
  it("memutus garis pada null dan butuh minimal 2 titik", () => {
    const svg = sparkline([1, 2, null, 4, 5]).value;
    expect(svg.match(/M/g)?.length).toBe(3); // 2 segmen + titik akhir
    expect(sparkline([null, 3]).value).toBe("");
  });
});

describe("kartu", () => {
  it("menampilkan harga, arah dengan kata, tautan komoditas, dan escape nama", () => {
    const out = kartu(t(), [1, 2, 3], ctx).value;
    expect(out).toContain('href="/PIHPS/komoditas/com_1/"');
    expect(out).toContain("Rp16.450");
    expect(out).toContain("Naik 2,8%");
    expect(out).toContain("12,4% di atas rata-rata nasional");
    expect(out).toContain("Beras &lt;Bawah&gt;");
    expect(out).toContain('data-arah="naik"');
  });

  it("memberi tanggal pada harga aktif yang lebih tua dari pasarnya", () => {
    const lama = t({ tanggal: "2026-10-22" });
    expect(kartu(lama, [], ctx, "2026-10-30").value).toContain("Harga per 22 Okt 2026");
    expect(kartu(t(), [], ctx, "2026-10-30").value).not.toContain("Harga per");
  });
  it("menandai data lama dan tanpa pembanding", () => {
    const out = kartu(t({ is_aktif: false, arah_7h: null, perubahan_pct_7h: null, tanggal: "2026-08-12" }), [], ctx).value;
    expect(out).toContain("kartu--lama");
    expect(out).toContain("Data terakhir 12 Agu 2026");
    expect(badgeArah(t({ arah_7h: null })).value).toContain("Belum ada pembanding");
    expect(badgeArah(t({ arah_7h: "tetap", perubahan_pct_7h: 0.2 })).value).toContain("Stabil");
  });
});

describe("grid & ringkasan", () => {
  const pasar: PasarWilayah = {
    jenis_pasar_id: 1,
    terkini: [t(), t({ komoditas_id: "com_2", arah_7h: "turun", perubahan_pct_7h: -1 }), t({ komoditas_id: "cat_1" })],
    harian: { tanggal: ["2026-10-29", "2026-10-30"], harga: { com_1: [1, 2], com_2: [2, 1] } },
    bulanan: { bulan: [], harga: {} },
  };
  it("hanya menghitung komoditas level 2 yang aktif", () => {
    expect(ringkasan(pasar, ctx)).toEqual({ naik: 1, turun: 1, tetap: 0, total: 2 });
  });
  it("judul insight memakai perubahan mingguan terbesar (mutlak)", () => {
    const p = penggerak(pasar, ctx);
    expect(p.naik?.komoditas_id).toBe("com_1");
    expect(p.turun?.komoditas_id).toBe("com_2");
    expect(judulInsight(pasar, ctx)).toBe("Beras <Bawah> naik 2,8% dalam seminggu");
    const sepi = { ...pasar, terkini: pasar.terkini.map((x) => ({ ...x, arah_7h: "tetap" as const, perubahan_pct_7h: 0 })) };
    expect(judulInsight(sepi, ctx)).toBe("Harga pangan stabil dibanding minggu lalu");
  });
  it("judul tidak mengaku stabil bila tidak ada pembanding", () => {
    const tanpa = (over: Partial<Terkini>) => ({
      ...pasar,
      terkini: pasar.terkini.map((x) => ({ ...x, arah_7h: null, perubahan_pct_7h: null, ...over })),
    });
    expect(judulInsight(tanpa({}), ctx)).toBe("Harga pangan per 30 Okt 2026");
    expect(judulInsight(tanpa({ is_aktif: false, tanggal: "2020-09-24" }), ctx)).toBe("Data harga terakhir 24 Sep 2020");
    // seri lama yang punya arah pun tidak dihitung sebagai perubahan minggu ini
    const lama = { ...pasar, terkini: pasar.terkini.map((x) => ({ ...x, is_aktif: false })) };
    expect(judulInsight(lama, ctx)).toBe("Data harga terakhir 30 Okt 2026");
    expect(judulInsight({ ...pasar, terkini: [] }, ctx)).toBe("Belum ada data harga");
  });
  it("menjelaskan cakupan nasional dan tanggal yang ditahan", () => {
    const c = { jenis_pasar_id: 1 as const, tanggal: "2026-12-23", n_provinsi: 34, tanggal_terbaru: "2026-12-25", n_provinsi_terbaru: 8 };
    const nas = { ...ctx, isNasional: true, cakupan: [c] };
    expect(cakupanHtml(pasar, nas).value).toContain("34 provinsi per 23 Des 2026. Data 25 Des 2026 belum dipakai karena baru ada dari 8 provinsi.");
    expect(cakupanHtml(pasar, { ...nas, cakupan: [{ ...c, tanggal_terbaru: c.tanggal }] }).value).not.toContain("belum dipakai");
    expect(cakupanHtml(pasar, { ...nas, isNasional: false }).value).toBe("");
    expect(cakupanHtml(pasar, { ...nas, cakupan: undefined }).value).toBe("");
  });
  it("hitungan naik/turun/stabil & kartu sorotan tanpa duplikat", () => {
    expect(hitungHtml(ringkasan(pasar, ctx)).value).toContain("<strong>1</strong> naik");
    const out = sorotanHtml(pasar, ctx).value;
    expect(out).toContain("Naik paling tinggi");
    expect(out).toContain("Turun paling dalam");
    expect(out.match(/class="sorot"/g)?.length).toBe(2); // beras acuan = com_1/com_2 sudah dipakai
    expect(out).toContain("Beras &lt;Bawah&gt;");
  });
  it("perubahan ringkas tetap punya kata untuk pembaca layar", () => {
    expect(ubahRingkas(t()).value).toContain("Naik 2,8% dari minggu lalu");
    expect(ubahRingkas(t({ arah_7h: null })).value).toContain("belum ada pembanding");
  });
  it("mengelompokkan per kategori sesuai urutan", () => {
    const out = gridKomoditas(pasar, ctx).value;
    expect(out.indexOf("com_1")).toBeLessThan(out.indexOf("com_2"));
    expect(out).toContain('id="kat-p1-cat_1"');
  });
});

describe("peta & csv", () => {
  const rows: PetaBaris[] = [
    { kode_wilayah: "prov-13", kode_bps: "31", nama: "DKI Jakarta", tanggal: "2026-10-30", harga: 20000, perubahan_pct_7h: 1, selisih_pct_nasional: 10, is_aktif: true },
    { kode_wilayah: "prov-14", kode_bps: "33", nama: "Jawa Tengah", tanggal: "2026-10-30", harga: 16000, perubahan_pct_7h: -1, selisih_pct_nasional: -5, is_aktif: true },
    { kode_wilayah: "prov-33", kode_bps: "94", nama: "Papua", tanggal: "2026-06-01", harga: 9000, perubahan_pct_7h: null, selisih_pct_nasional: null, is_aktif: false },
  ];
  it("mengurutkan dari termahal dan mengabaikan data tidak aktif", () => {
    expect(ringkasPeta(rows)).toBe("Termahal DKI Jakarta (Rp20.000), termurah Jawa Tengah (Rp16.000), selisih 25,0%.");
    const tbl = tabelPeta(rows, "/", "2026-10-30").value;
    expect(tbl.indexOf("DKI Jakarta")).toBeLessThan(tbl.indexOf("Jawa Tengah"));
    expect(tbl).not.toContain("Papua");
    expect(tbl).toContain("swatch k-h"); // +10% = lebih mahal
  });
  it("kelas warna mengikuti ambang ±5% dan ±15% terhadap nasional", () => {
    expect([-20, -15, -10, -5, -4.9, 0, 4.9, 5, 14.9, 15, 40, null].map(kelasOf)).toEqual(["jm", "jm", "m", "m", "s", "s", "s", "h", "h", "jh", "jh", "na"]);
  });
  it("rata-rata nasional diturunkan dari selisih per provinsi", () => {
    // 20000 = +10% -> 18182; 16000 = -5% -> 16842; median keduanya
    expect(nasionalDari(rows)).toBe(Math.round((20000 / 1.1 + 16000 / 0.95) / 2));
    expect(ringkas(rows)?.jumlah).toEqual({ jm: 0, m: 1, s: 0, h: 1, jh: 0 });
  });
  it("rata-rata nasional hanya memakai provinsi bertanggal terbaru", () => {
    const tertinggal = { ...rows[0]!, tanggal: "2026-10-29", harga: 50000, selisih_pct_nasional: 0 };
    expect(nasionalDari([...rows, tertinggal])).toBe(nasionalDari(rows));
  });
  it("legenda & sorotan peta menyebut jumlah provinsi dan selisih", () => {
    expect(legendaPeta(rows).value).toContain("1 prov");
    const s = sorotanPeta(rows, "/kg", "2026-10-30").value;
    expect(s).toContain("Termahal");
    expect(s).toContain("10,0% di atas nasional");
    expect(s).toContain("5,0% di bawah nasional");
  });
  it("paling timpang memilih selisih termahal-termurah terbesar", () => {
    const doc = { komoditas: { com_1: rows, com_2: rows.map((r) => ({ ...r, harga: r.harga * (r.nama === "DKI Jakarta" ? 2 : 1) })) } };
    expect(palingTimpang(doc, ["com_1", "com_2"], 2)?.komoditas_id).toBe("com_2");
    expect(palingTimpang(doc, ["com_1"], 3)).toBeNull();
  });
  it("CSV meng-escape koma, kutip, dan baris baru", () => {
    const csv = keCsv({
      kolom: [{ nama: "nama", tipe: "Utf8" }, { nama: "harga", tipe: "Int64" }],
      baris: [["Beras, \"premium\"", 1], ["a\nb", null]],
      total: 2,
      ms: 1,
    });
    expect(csv).toBe('nama,harga\n"Beras, ""premium""",1\n"a\nb",');
  });
});

describe("tanggal harga", () => {
  const p = (tgl: string[]): PasarWilayah =>
    ({ jenis_pasar_id: 2, terkini: tgl.map((tanggal, i) => t({ tanggal, komoditas_id: `com_${i + 1}` as const })), harian: { tanggal: [], harga: {} } }) as unknown as PasarWilayah;

  it("jenis pasar yang tertinggal menyebut tanggalnya", () => {
    const lama = p(["2026-10-15", "2026-10-14"]);
    expect(tanggalPasar(lama)).toBe("2026-10-15");
    expect(cakupanHtml(lama, { ...ctx, acuan: "2026-10-30" }).value).toContain("Data terbaru jenis pasar ini: 15 Okt 2026");
    expect(cakupanHtml(lama, { ...ctx, acuan: "2026-10-15" }).value).toBe("");
  });
  it("judul dari harga yang lebih tua menyebut tanggalnya", () => {
    const campur = p(["2026-10-22", "2026-10-30"]);
    campur.terkini[0]!.perubahan_pct_7h = 9;
    expect(judulInsight(campur, ctx)).toMatch(/9,0% dalam seminggu sampai 22 Okt 2026$/);
    expect(judulInsight(p(["2026-10-30"]), ctx)).toMatch(/dalam seminggu$/);
  });
  it("papan & sorotan hanya memberi tanggal pada harga yang lebih tua", () => {
    const campur = p(["2026-10-30", "2026-10-22"]);
    expect(gridKomoditas(campur, ctx).value.match(/Harga per/g)).toHaveLength(1);
    expect(sorotanHtml(campur, ctx).value).toContain("Harga per 22 Okt 2026");
    expect(gridKomoditas(p(["2026-10-15", "2026-10-15"]), ctx).value).not.toContain("Harga per");
  });
  it("tabel peta memberi tanggal pada provinsi yang tertinggal", () => {
    const b = (nama: string, tanggal: string): PetaBaris =>
      ({ kode_wilayah: `prov-${nama}`, nama, kode_bps: nama, tanggal, harga: 100, perubahan_pct_7h: 1, arah_7h: "naik", selisih_pct_nasional: 1, is_aktif: true }) as unknown as PetaBaris;
    const out = tabelPeta([b("A", "2026-10-30"), b("B", "2026-10-20")], "/", "2026-10-30").value;
    expect(out.match(/class="lama"/g)).toHaveLength(1);
    expect(out).toContain("Harga per 20 Okt 2026");
    // satu provinsi melapor lebih awal dari tanggal acuan: yang lain bukan "lama"
    expect(tabelPeta([b("A", "2026-11-02"), b("B", "2026-10-30")], "/", "2026-10-30").value).not.toContain("Harga per 30");
  });
});
