// Daftar untuk pencarian, diambil peramban saat dialog pertama kali dibuka.
import type { APIRoute } from "astro";
import { getMeta } from "../lib/data";
import type { DataCari } from "../lib/klien/cari";
import { daftarBahan, terkiniNasional } from "../lib/muat";
import { namaBahan, namaWilayah } from "../lib/nama";

export const GET: APIRoute = () => {
  const harga = terkiniNasional();
  const wilayah = getMeta().wilayah;
  const urutan = { nasional: 0, provinsi: 1, kabkota: 2 };
  const data: DataCari = {
    bahan: daftarBahan().map((k) => ({ id: k.id, nama: namaBahan(k.nama), harga: harga.get(k.id)?.harga ?? null })),
    wilayah: [...wilayah]
      .sort((a, b) => urutan[a.level] - urutan[b.level] || a.nama.localeCompare(b.nama, "id"))
      .map((w) => ({
        kode: w.kode,
        nama: namaWilayah(w.nama),
        provinsi: w.level === "kabkota" && w.nama_provinsi ? namaWilayah(w.nama_provinsi) : null,
        lama: !w.is_aktif,
      })),
  };
  return new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } });
};
