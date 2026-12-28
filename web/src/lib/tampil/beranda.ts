// Beranda: angka besar, grafik setahun, dan daftar semua bahan.
import { persen, tanggalRingkas } from "../format";
import { html, type Raw } from "../html";
import { ubah } from "../harga";
import { deret, type Bidang } from "../kurva";
import { angkaBesar, baris, daftar, pemilih, perSatuan, sejak, selUbah, ubahRupiah } from "./komponen";
import { kurva } from "./kurva";

export interface BahanBeranda {
  id: string;
  nama: string;
  satuan: string | null;
  terkini: { t: string; h: number; w: number | null; y: number | null } | null;
  seri: (number | null)[];
}

export interface DataBeranda {
  acuan: string;
  minggu: string[];
  bahan: BahanBeranda[];
}

const LEBAR: Bidang = { H: 332, atas: 48, dasar: 276, ujung: 990, bebas: 116, bebasX: 750 };
const SEMPIT: Bidang = { H: 232, atas: 56, dasar: 176, ujung: 974 };

export function puncak(d: DataBeranda, id: string, base: string): Raw {
  const b = d.bahan.find((x) => x.id === id);
  if (!b) return html``;
  const judul = pemilih(b.nama, "bahan", `${base}komoditas/`);
  const t = b.terkini;
  if (!t) return html`<div class="isi">${judul}<p class="ubah">Belum ada data nasional untuk bahan ini.</p></div>`;
  const u = ubah(t.h, t.w);
  const lama = t.t !== d.acuan;
  const seri = deret(d.minggu, b.seri, { tanggal: t.t, kini: t.h, tahun: 1, setahunLalu: t.y });
  return html`<div class="isi">${judul}<div class="puncak">${angkaBesar(t.h, b.satuan, "raksasa")}<p class="ubah">${ubahRupiah(u)}<br>${sejak(u)}.<br>${perSatuan(b.satuan)}${
    lama ? html`<br>Harga per ${tanggalRingkas(t.t, d.acuan)}.` : ""
  }<br><a class="taut" href="${base}komoditas/${b.id}/">Lihat rincian</a></p></div></div>
<div class="cakrawala">${kurva(seri, {
    lebar: LEBAR,
    sempit: SEMPIT,
    lalu: t.y,
    label: `Grafik harga ${b.nama} setahun terakhir`,
    satuan: b.satuan,
    akhir: tanggalRingkas(t.t, d.acuan),
  })}</div>
<p class="catatan-grafik"><span class="isi">Grafik tidak dimulai dari nol.</span></p>`;
}

export function daftarBeranda(d: DataBeranda, id: string, base: string): Raw {
  return daftar(
    d.bahan.map((b) => {
      const t = b.terkini;
      const u = t ? ubah(t.h, t.w) : null;
      return baris({
        nama: b.nama,
        href: `${base}komoditas/${b.id}/`,
        harga: t?.h ?? null,
        tanggal: t && t.t !== d.acuan ? t.t : null,
        acuan: d.acuan,
        kanan: t ? selUbah(u, u ? persen(u.pct, { tanda: false }) : "") : undefined,
        terpilih: b.id === id,
        id: b.id,
      });
    }),
  );
}
