// Grafik cakrawala sebagai SVG + label HTML: tampil tanpa JS, tajam di lebar berapa pun.
// Pembacaan titik (kursor, sentuh, papan ketik) ditambahkan oleh klien/baca.ts.
import { angka, bulanPendek, tanggalPendek, tanggalTipis } from "../format";
import { html, raw, type Raw } from "../html";
import { bentuk, sumbu, type Bidang, type Deret } from "../kurva";

export interface OpsiKurva {
  lebar: Bidang;
  sempit: Bidang;
  /** Penanda harga tertinggi & terendah. */
  rekor?: boolean;
  /** Tulisan "Setahun lalu …" di ujung kiri. */
  lalu?: number | null;
  /** Arti satu titik; menentukan keterangan waktu saat grafik dibaca. */
  skala?: "hari" | "minggu" | "bulan";
  label: string;
  /** Satuan untuk pembacaan ("kg"). */
  satuan: string | null;
  /** Tanggal harga terakhir ("23 Des"); bukan "hari ini" karena data bisa tertinggal beberapa hari. */
  akhir: string;
}

const pct = (x: number) => (x / 10).toFixed(2);

function varian(d: Deret, o: OpsiKurva, kelas: "l" | "s"): Raw {
  const b = kelas === "l" ? o.lebar : o.sempit;
  const { titik } = d;
  const g = bentuk(titik, b);
  const n = titik.length;
  const akhir = g.P[n - 1]!;
  const kapan = (i: number) => (i === n - 1 ? o.akhir : o.skala === "hari" ? tanggalTipis(titik[i]!.tanggal) : bulanPendek(titik[i]!.tanggal.slice(0, 7)));
  const v = titik.map((t) => t.v);
  const rekor = !o.rekor
    ? ""
    : (
        [
          [v.indexOf(Math.max(...v)), "Tertinggi", "atas"],
          [v.lastIndexOf(Math.min(...v)), "Terendah", "bawah"],
        ] as const
      ).map(([i, t, sisi]) => {
        const [x, y] = g.P[i]!;
        const rata = x < 200 ? "kiri" : x > 800 ? "kanan" : "tengah";
        return html`<i class="noktah kecil" style="left:clamp(5px,${pct(x)}%,100% - 5px);top:${y.toFixed(1)}px"></i><p class="rekor ${sisi} ${rata}" style="${rata === "tengah" ? `left:${pct(x)}%;` : ""}top:${y.toFixed(1)}px">${t} ${angka(v[i]!)}, ${kapan(i)}</p>`;
      });
  let lalu: Raw | string = "";
  if (o.lalu != null) {
    const puncak = Math.min(...g.P.filter((p) => p[0] < (kelas === "l" ? 190 : 520)).map((p) => p[1]), b.dasar);
    lalu = html`<p class="lalu" style="top:${(puncak - 34).toFixed(1)}px">Setahun lalu ${angka(o.lalu)}</p>`;
  }
  // Data pembacaan: [x, y, harga, keterangan waktu].
  const data = titik.map((t, i) => [
    Math.round(g.P[i]![0] * 10) / 10,
    Math.round(g.P[i]![1]),
    angka(t.v),
    i === n - 1 || (o.skala ?? "minggu") !== "minggu" ? kapan(i) : `minggu ${titik.length > 60 ? tanggalPendek(t.tanggal) : tanggalTipis(t.tanggal)}`,
  ]);
  // Tanggal bertahun ("24 Sep 2020") lebih panjang: label di dekatnya dibuang supaya tidak bertabrakan.
  const batas = o.akhir.length <= 6 ? 1000 : kelas === "s" ? 600 : 820;
  return html`<div class="kurva kurva-${kelas}" style="height:${b.H}px" tabindex="0" role="slider" aria-label="${o.label}. Geser atau tekan panah kiri dan kanan untuk membaca harga." aria-valuemin="0" aria-valuemax="${n - 1}" aria-valuenow="${n - 1}" aria-valuetext="${kapan(n - 1)}, Rp${angka(v[n - 1]!)}${o.satuan ? ` per ${o.satuan}` : ""}" data-titik="${JSON.stringify(data)}" data-satuan="${o.satuan ?? ""}">
<svg viewBox="0 0 1000 ${b.H}" preserveAspectRatio="none" aria-hidden="true"><path d="${raw(g.area)}"/></svg>
<div class="hiasan" aria-hidden="true">${lalu}${rekor}<i class="noktah" style="left:${pct(akhir[0])}%;top:${akhir[1].toFixed(1)}px"></i></div>
<div class="sumbu" aria-hidden="true">${sumbu(titik, b.ujung).filter((t) => t.x < batas).map(
    (t) => html`<span class="${t.jarang ? "jarang" : ""}${t.x < 80 ? " awal" : ""}" style="left:${pct(t.x)}%">${t.label}${t.tahun ? html`<span class="tahun"> ${t.tahun}</span>` : ""}</span>`,
  )}<span class="akhir">${o.akhir}</span></div>
<div class="baca" hidden><i class="garis"></i><i class="noktah kecil"></i><p></p></div></div>`;
}

export const kurva = (d: Deret, o: OpsiKurva): Raw => html`${varian(d, o, "l")}${varian(d, o, "s")}`;
