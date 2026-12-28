// Peta: provinsi termurah & termahal, provinsi terpilih, garis titik, dan daftar.
import { angka, persen, tanggalTipis } from "../format";
import { html, type Raw } from "../html";
import { PANAH, KATA } from "../harga";
import { satuanPanjang } from "../nama";
import { persenDari, rentangPersen, warnaDari } from "../skala";
import { angkaBesar, baris, daftar, garisTitik, lebarEm, rp } from "./komponen";

/** [kode BPS, kode wilayah, nama, harga, tanggal, % seminggu, % dari nasional] */
export type BarisProv = readonly [string, string, string, number, string, number | null, number | null];

export interface BahanPeta {
  id: string;
  nama: string;
  satuan: string | null;
  nas: number | null;
  tanggal: string;
  prov: BarisProv[];
}

export interface DataPeta {
  acuan: string;
  bahan: BahanPeta[];
}

export interface Provinsi {
  bps: string;
  kode: string | null;
  nama: string;
}

export interface IsiPeta {
  ujung: Raw;
  terpilih: Raw;
  daftar: Raw;
  catatan: string;
  /** Per kode BPS: warna (null = tanpa data) dan keterangan untuk judul/label. */
  warna: Map<string, { isi: string | null; label: string }>;
}

const median = (v: number[]) => {
  const s = [...v].sort((a, b) => a - b);
  return s.length ? (s[(s.length - 1) >> 1]! + s[s.length >> 1]!) / 2 : 0;
};

const selisihKata = (s: number) =>
  Math.abs(s) < 0.05 ? "sama dengan nasional" : `${persen(Math.abs(s), { tanda: false })} ${s > 0 ? "di atas" : "di bawah"} nasional`;

const mingguKata = (p: number) =>
  Math.abs(p) < 0.05 ? "Tetap seminggu" : `${p > 0 ? PANAH.naik : PANAH.turun} ${p > 0 ? KATA.naik : KATA.turun} ${persen(Math.abs(p), { tanda: false })} seminggu`;

export function isiPeta(b: BahanPeta, semua: Provinsi[], pilih: string, base: string): IsiPeta {
  const urut = [...b.prov].sort((x, y) => x[3] - y[3] || x[2].localeCompare(y[2], "id"));
  const acuan = b.nas ?? median(urut.map((r) => r[3]));
  const pctOf = (r: BarisProv) => persenDari(r[3], acuan);
  const rentang = rentangPersen(urut.map(pctOf));
  const ada = new Map(urut.map((r) => [r[0], r]));
  const terpilih = ada.get(pilih);
  const provPilih = semua.find((p) => p.bps === pilih);
  const url = (kode: string | null) => (kode ? `${base}wilayah/${kode}/` : `${base}wilayah/`);

  const murah = urut[0];
  const mahal = urut[urut.length - 1];
  const sisi = (r: BarisProv, ket: string) =>
    html`<div>${angkaBesar(r[3], b.satuan, "besar", lebarEm(angka(mahal![3])))}<p><b>${r[2]}</b><span class="koma">, </span><span class="ket-sisi">${ket}</span></p></div>`;
  const ujung =
    !murah || !mahal
      ? html`<p class="kosong">Belum ada data provinsi untuk bahan ini.</p>`
      : urut.length === 1
        ? sisi(murah, "satu-satunya yang melapor")
        : html`${sisi(murah, "paling murah")}${sisi(mahal, "paling mahal")}`;

  const titik = urut.map((r) => ({ nama: `${r[2]} Rp${angka(r[3])}`, p: pctOf(r), terpilih: r[0] === pilih }));
  const ket = terpilih
    ? [terpilih[5] == null ? "" : mingguKata(terpilih[5]), selisihKata(terpilih[6] ?? pctOf(terpilih))].filter(Boolean).join(", ")
    : "Belum ada data untuk bahan ini";
  const garis =
    murah && mahal && b.nas != null
      ? garisTitik(titik, rentang, {
          nasional: `Nasional ${angka(b.nas)}`,
          kiri: [murah[2], angka(murah[3])],
          kanan: [mahal[2], angka(mahal[3])],
          label: `Harga ${b.nama} di ${urut.length} provinsi: termurah ${murah[2]} Rp${angka(murah[3])}, termahal ${mahal[2]} Rp${angka(mahal[3])}, nasional Rp${angka(b.nas)}.`,
        })
      : "";
  const blok = provPilih
    ? html`<div class="sorot"><p class="nama-prov"><a class="taut" href="${url(terpilih?.[1] ?? provPilih.kode)}">${provPilih.nama}</a>${terpilih ? html` <b>${rp(terpilih[3])}</b>` : ""}</p><p class="lembut">${ket}</p></div>${garis}`
    : html`${garis}`;

  const tanpa = semua.filter((p) => !ada.has(p.bps));
  const rows = daftar([
    ...urut.map((r) => baris({ nama: r[2], href: url(r[1]), harga: r[3], tanggal: r[4] !== b.tanggal ? r[4] : null, terpilih: r[0] === pilih })),
    ...tanpa.map((p) => baris({ nama: p.nama, href: url(p.kode), harga: null, terpilih: p.bps === pilih })),
  ]);
  const catatan = `Harga per ${satuanPanjang(b.satuan)} di pasar tradisional, dari yang termurah.${
    tanpa.length ? ` ${tanpa.length} provinsi belum ada data, digambar garis tepinya saja.` : ""
  }`;

  const warna = new Map(
    semua.map((p) => {
      const r = ada.get(p.bps);
      return [
        p.bps,
        r
          ? { isi: warnaDari(pctOf(r), rentang), label: `${p.nama}, Rp${angka(r[3])}${r[4] !== b.tanggal ? `, harga per ${tanggalTipis(r[4])}` : ""}` }
          : { isi: null, label: `${p.nama}, belum ada data` },
      ];
    }),
  );
  return { ujung, terpilih: blok, daftar: rows, catatan, warna };
}
