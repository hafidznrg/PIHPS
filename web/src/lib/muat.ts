// Penyusun data halaman saat build (Node): dari JSON serving ke bentuk ringkas yang disisipkan
// ke halaman.
import { getMeta, getPeta, getTren, getWilayah, komoditasMap } from "./data";
import { pilihBawaan } from "./harga";
import { namaBahan, namaWilayah } from "./nama";
import type { DataBeranda } from "./tampil/beranda";
import type { DataPeta } from "./tampil/peta";
import type { DataRincian } from "./tampil/rincian";
import type { DataTren } from "./tampil/tren";
import type { Komoditas, PasarWilayah, Terkini } from "./types";

const PASAR_TRADISIONAL = 1;

/** Harga nasional terkini di pasar tradisional per komoditas. */
export function terkiniNasional(): Map<string, Terkini> {
  const p = getWilayah("nasional").pasar.find((x) => x.jenis_pasar_id === PASAR_TRADISIONAL);
  return new Map(p?.terkini.map((t) => [t.komoditas_id, t]) ?? []);
}

/** Komoditas level 2, urut kategori lalu urutan di dalamnya. */
export function daftarBahan(): Komoditas[] {
  const meta = getMeta();
  const map = komoditasMap(meta);
  return meta.kategori.flatMap((k) => k.komoditas.map((id) => map.get(id)).filter((k): k is Komoditas => !!k && k.level === 2));
}

export function bahanBawaan(): string {
  const harga = terkiniNasional();
  const calon = daftarBahan().flatMap((k) => {
    const t = harga.get(k.id);
    return t ? [{ id: k.id, aktif: t.is_aktif, harga: t.harga, lalu: t.harga_7h }] : [];
  });
  return pilihBawaan(calon) ?? daftarBahan()[0]?.id ?? "com_1";
}

const MINGGU_BERANDA = 53;

export function dataBeranda(): DataBeranda {
  const harga = terkiniNasional();
  const bahan = daftarBahan();
  const tren = new Map(bahan.map((k) => [k.id, getTren(k.id).mingguan]));
  // Satu sumbu minggu bersama supaya JSON di halaman tetap kecil.
  const minggu = [...new Set(bahan.flatMap((k) => tren.get(k.id)!.minggu.slice(-MINGGU_BERANDA)))].sort().slice(-MINGGU_BERANDA);
  return {
    acuan: getMeta().tanggal_acuan,
    minggu,
    bahan: bahan.map((k) => {
      const t = harga.get(k.id);
      const m = tren.get(k.id)!;
      const idx = new Map(m.minggu.map((x, i) => [x, i]));
      return {
        id: k.id,
        nama: namaBahan(k.nama),
        satuan: k.satuan,
        terkini: t ? { t: t.tanggal, h: t.harga, w: t.harga_7h, y: t.harga_1th } : null,
        seri: minggu.map((x) => m.harga["1"]?.[idx.get(x) ?? -1] ?? null),
      };
    }),
  };
}

/** Riwayat semua bahan di satu wilayah untuk satu jenis pasar. */
export function dataTren(pasar: PasarWilayah, acuan: string, tempat: string): DataTren {
  const perId = new Map(pasar.terkini.map((t) => [t.komoditas_id as string, t]));
  const bulat = (s: (number | null)[] | undefined) => (s ?? []).map((v) => (v == null ? null : Math.round(v)));
  return {
    acuan,
    tempat,
    hari: pasar.harian.tanggal,
    bulan: pasar.bulanan.bulan,
    bahan: daftarBahan().flatMap((k) => {
      const t = perId.get(k.id);
      if (!t) return [];
      return [
        {
          id: k.id,
          nama: namaBahan(k.nama),
          satuan: k.satuan,
          t: t.tanggal,
          h: t.harga,
          w: t.harga_7h,
          b: t.harga_30h,
          y: t.harga_1th,
          aktif: t.is_aktif,
          harian: bulat(pasar.harian.harga[k.id]),
          bulanan: bulat(pasar.bulanan.harga[k.id]),
        },
      ];
    }),
  };
}

export function dataRincian(id: string): DataRincian {
  const meta = getMeta();
  const k = komoditasMap(meta).get(id)!;
  const tren = getTren(id);
  return {
    id,
    satuan: k.satuan,
    acuan: meta.tanggal_acuan,
    minggu: tren.mingguan.minggu,
    pasar: meta.jenis_pasar.flatMap((p) => {
      const t = tren.nasional_terkini.find((x) => x.jenis_pasar_id === p.id);
      if (!t) return [];
      return [
        {
          id: p.id,
          nama: p.nama,
          t: t.tanggal,
          h: t.harga,
          w: t.harga_7h,
          b: t.harga_30h,
          y: t.harga_1th,
          aktif: t.is_aktif,
          seri: tren.mingguan.harga[String(p.id)] ?? [],
          cakupan: meta.cakupan_nasional?.find((c) => c.jenis_pasar_id === p.id),
        },
      ];
    }),
  };
}

export function dataPeta(): DataPeta {
  const meta = getMeta();
  const doc = getPeta("pasar_tradisional");
  const map = komoditasMap(meta);
  const nasional = terkiniNasional();
  const urut = [...meta.kategori.flatMap((k) => k.komoditas), ...meta.kategori.map((k) => k.id)];
  return {
    acuan: meta.tanggal_acuan,
    bahan: urut.flatMap((id) => {
      const k = map.get(id);
      if (!k) return [];
      const t = nasional.get(id);
      return [
        {
          id,
          nama: k.level === 1 ? `${namaBahan(k.nama)} (rata-rata)` : namaBahan(k.nama),
          satuan: k.satuan,
          nas: t?.is_aktif ? t.harga : null,
          tanggal: t?.tanggal ?? meta.tanggal_acuan,
          prov: (doc.komoditas[id] ?? [])
            .filter((r) => r.is_aktif && r.kode_bps)
            .map((r) => [r.kode_bps!, r.kode_wilayah, namaWilayah(r.nama), r.harga, r.tanggal, r.perubahan_pct_7h, r.selisih_pct_nasional] as const),
        },
      ];
    }),
  };
}
