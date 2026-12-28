import { describe, expect, it } from "vitest";
import { keCsv } from "../../src/lib/duck";
import { hasilCari, type DataCari } from "../../src/lib/klien/cari";
import { daftarBeranda, puncak, type DataBeranda } from "../../src/lib/tampil/beranda";
import { kolomBatang, tabelHasil } from "../../src/lib/tampil/hasil";
import { angkaBesar, baris, garisTitik, ubahRupiah } from "../../src/lib/tampil/komponen";
import { isiPeta, type BahanPeta } from "../../src/lib/tampil/peta";
import { rincian, type DataRincian } from "../../src/lib/tampil/rincian";
import { ubah } from "../../src/lib/harga";

const jumlah = (s: string, re: RegExp) => s.match(re)?.length ?? 0;

describe("komponen", () => {
  it("angka besar punya nama yang bisa dibaca dan satuan dari data", () => {
    const out = angkaBesar(85250, "liter", "raksasa").value;
    expect(out).toContain('aria-hidden="true">85.250<');
    expect(out).toContain("Rp85.250 per liter");
  });
  it("arah ditulis dengan kata", () => {
    expect(ubahRupiah(ubah(85250, 73850)).value).toContain("Naik Rp11.400");
    expect(ubahRupiah(ubah(1, 2)).value).toContain("Turun Rp1");
    expect(ubahRupiah(ubah(1, 1)).value).toContain("Tetap");
    expect(ubahRupiah(null).value).toContain("Belum ada pembanding");
  });
  it("baris meng-escape nama, menulis tanggal harga lama, dan jujur bila kosong", () => {
    const out = baris({ nama: "Beras <x>", href: "/a/", harga: 15000.6, tanggal: "2026-12-22" }).value;
    expect(out).toContain("Beras &lt;x&gt;");
    expect(out).toContain("22 Des");
    expect(out).toContain("15.001");
    expect(baris({ nama: "A", href: "/a/", harga: 1, tanggal: "2020-09-24", acuan: "2026-12-23" }).value).toContain("24 Sep 2020");
    expect(baris({ nama: "A", href: "/a/", harga: null }).value).toContain("Belum ada data");
  });
  it("garis titik menaruh nasional sesuai skala", () => {
    const out = garisTitik([{ nama: "A", p: -1 }, { nama: "B", p: 1, terpilih: true }], [-15, 15], { nasional: "Nasional", kiri: ["A"], kanan: ["B"], label: "l" }).value;
    expect(out).toContain('class="nas" style="left:50.00%"');
    expect(out).toContain("left:46.67%");
    expect(out.indexOf('title="A"')).toBeLessThan(out.indexOf('title="B"'));
  });
});

const beranda: DataBeranda = {
  acuan: "2026-12-23",
  minggu: ["2026-12-07", "2026-12-14"],
  bahan: [
    { id: "com_1", nama: "Beras", satuan: "kg", terkini: { t: "2026-12-23", h: 110, w: 100, y: 90 }, seri: [100, 105] },
    { id: "com_2", nama: "Gula", satuan: "kg", terkini: { t: "2026-11-01", h: 100, w: null, y: null }, seri: [null, null] },
    { id: "com_3", nama: "Telur", satuan: "kg", terkini: null, seri: [null, null] },
  ],
};

describe("beranda", () => {
  it("angka, perubahan, tautan rincian, dan grafik", () => {
    const out = puncak(beranda, "com_1", "/PIHPS/").value;
    expect(out).toContain("Naik Rp10");
    expect(out).toContain('href="/PIHPS/komoditas/com_1/"');
    expect(out).toContain("Setahun lalu 90");
    // data bisa tertinggal: ujung grafik memakai tanggal, bukan "hari ini"
    expect(out).toContain('<span class="akhir">23 Des</span>');
    expect(out).not.toMatch(/hari ini/i);
    expect(out).toContain("Grafik tidak dimulai dari nol");
    expect(out).toContain('role="slider"');
  });
  it("harga lama menyebut tanggalnya dan tidak disebut hari ini", () => {
    const out = puncak(beranda, "com_2", "/").value;
    expect(out).toContain("Harga per 1 Nov");
    expect(out).not.toContain("Hari ini");
    expect(out).not.toContain("Setahun lalu");
  });
  it("daftar memuat semua bahan sebagai tautan, satu terpilih", () => {
    const out = daftarBeranda(beranda, "com_1", "/").value;
    expect(jumlah(out, /<a class="baris/g)).toBe(3);
    expect(jumlah(out, /aria-current="true"/g)).toBe(1);
    expect(out).toContain("belum ada pembanding");
    expect(out).toContain("Belum ada data");
  });
});

describe("rincian", () => {
  const d: DataRincian = { id: "com_1", satuan: "kg", acuan: "2026-12-23", minggu: ["2026-10-05", "2026-11-30", "2026-12-14"], pasar: [] };
  const p = {
    id: 2,
    nama: "Pasar Modern",
    t: "2026-12-15",
    h: 200,
    w: 210,
    b: null,
    y: null,
    aktif: true,
    seri: [150, 180, 190],
    cakupan: { jenis_pasar_id: 2 as const, tanggal: "2026-12-15", n_provinsi: 32, tanggal_terbaru: "2026-12-25", n_provinsi_terbaru: 19 },
  };
  it("menyebut jenis pasar, tanggal harga, pembanding yang kosong, bolong, dan cakupan", () => {
    const r = rincian(d, p, 1, "Beras");
    expect(r.atas.value).toContain("di pasar modern");
    expect(r.atas.value).toContain("Harga per 15 Desember 2026");
    expect(r.bawah.value).toContain("Belum ada pembanding");
    expect(r.bawah.value).toContain("Bulan lalu belum ada data");
    expect(r.bawah.value).toContain("Minggu tanpa data");
    expect(r.bawah.value).toContain("baru ada dari 19 provinsi");
    expect(r.grafik.value).toContain("Tertinggi 200");
    expect(r.grafik.value).toContain("Terendah 150");
  });
  it("data tidak aktif disebut data lama", () => {
    expect(rincian(d, { ...p, aktif: false }, 0, "Beras").atas.value).toContain("Data lama, terakhir 15 Desember 2026");
  });
});

describe("peta", () => {
  const b: BahanPeta = {
    id: "com_1",
    nama: "Beras",
    satuan: "kg",
    nas: 100,
    tanggal: "2026-12-23",
    prov: [
      ["31", "prov-1", "DKI Jakarta", 120, "2026-12-23", 1, 20],
      ["32", "prov-2", "Jawa Barat", 80, "2026-12-22", null, null],
    ],
  };
  const semua = [
    { bps: "31", kode: "prov-1", nama: "DKI Jakarta" },
    { bps: "32", kode: "prov-2", nama: "Jawa Barat" },
    { bps: "94", kode: "prov-9", nama: "Papua" },
  ];
  it("termurah, termahal, daftar dari termurah, provinsi tanpa data", () => {
    const isi = isiPeta(b, semua, "31", "/");
    expect(isi.ujung.value).toMatch(/Jawa Barat[\s\S]*paling murah[\s\S]*DKI Jakarta[\s\S]*paling mahal/);
    expect(isi.daftar.value.indexOf("Jawa Barat")).toBeLessThan(isi.daftar.value.indexOf("DKI Jakarta"));
    expect(isi.daftar.value).toContain("Belum ada data");
    expect(isi.daftar.value).toContain("22 Des");
    expect(isi.catatan).toContain("1 provinsi belum ada data");
    expect(isi.terpilih.value).toContain("Naik 1,0% seminggu, 20,0% di atas nasional");
    expect(isi.warna.get("94")).toEqual({ isi: null, label: "Papua, belum ada data" });
    expect(isi.warna.get("32")!.label).toContain("Rp80");
  });
  it("tanpa provinsi atau satu provinsi tidak mengarang peringkat", () => {
    const kosong = isiPeta({ ...b, prov: [] }, semua, "31", "/");
    expect(kosong.ujung.value).toContain("Belum ada data provinsi");
    expect(kosong.terpilih.value).toContain("Belum ada data untuk bahan ini");
    expect(isiPeta({ ...b, prov: b.prov.slice(0, 1) }, semua, "31", "/").ujung.value).not.toContain("paling");
  });
});

describe("pencarian", () => {
  const data: DataCari = {
    bahan: [{ id: "com_1", nama: "Cabai merah", harga: 100 }],
    wilayah: [
      { kode: "nasional", nama: "Indonesia", provinsi: null, lama: false },
      { kode: "kab-1", nama: "Kota Bogor", provinsi: "Jawa Barat", lama: true },
    ],
  };
  it("menyaring bahan & wilayah dan menaut ke halamannya", () => {
    expect(hasilCari(data, "semua", "bogor", "/x/", "").value).toContain('href="/x/wilayah/kab-1/"');
    expect(hasilCari(data, "semua", "jawa barat", "/", "").value).toContain("data lama");
    expect(hasilCari(data, "bahan", "", "/", "com_1").value).not.toContain("Kota Bogor");
    expect(hasilCari(data, "wilayah", "indo", "/x/", "").value).toContain('href="/x/"');
  });
  it("kata kunci di-escape saat tidak ada hasil", () => {
    expect(hasilCari(data, "semua", "<img>", "/", "").value).toContain("&lt;img&gt;");
  });
});

describe("hasil kueri", () => {
  const h = { kolom: [{ nama: "bulan", tipe: "Date32<DAY>" }, { nama: "harga", tipe: "Float64" }], baris: [["2026-01-01", 10], ["2026-02-01", 20]], total: 2, ms: 1 };
  it("batang hanya untuk label/waktu + angka positif", () => {
    expect(kolomBatang(h)).toBe(1);
    expect(tabelHasil("Judul", h).value).toContain("width:100.00%");
    expect(kolomBatang({ ...h, baris: [["a", -1], ["b", 2]] })).toBe(-1);
    expect(kolomBatang({ ...h, kolom: [{ nama: "n", tipe: "Int64" }, h.kolom[1]!] })).toBe(-1);
  });
  it("CSV meng-escape koma, kutip, dan baris baru", () => {
    const csv = keCsv({ kolom: [{ nama: "nama", tipe: "Utf8" }, { nama: "harga", tipe: "Int64" }], baris: [['Beras, "premium"', 1], ["a\nb", null]], total: 2, ms: 1 });
    expect(csv).toBe('nama,harga\n"Beras, ""premium""",1\n"a\nb",');
  });
});
