// Pencarian bahan & wilayah dalam <dialog>. Tanpa JS, tombol-tombolnya tetap tautan biasa ke
// daftar bahan/wilayah.
import { html, type Raw } from "../html";
import { rp } from "../tampil/komponen";

export interface DataCari {
  bahan: { id: string; nama: string; harga: number | null }[];
  wilayah: { kode: string; nama: string; provinsi: string | null; lama: boolean }[];
}

type Jenis = "semua" | "bahan" | "wilayah";

const JUDUL: Record<Jenis, string> = { semua: "Cari bahan atau wilayah", bahan: "Cari bahan", wilayah: "Cari wilayah" };

export function hasilCari(data: DataCari, jenis: Jenis, q: string, base: string, aktif: string): Raw {
  const s = q.trim().toLowerCase();
  const cocok = (n: string) => n.toLowerCase().includes(s);
  const bahan = jenis === "wilayah" ? [] : data.bahan.filter((b) => cocok(b.nama));
  const wilayah = jenis === "bahan" ? [] : data.wilayah.filter((w) => cocok(`${w.nama} ${w.provinsi ?? ""}`));
  if (!bahan.length && !wilayah.length) return html`<p class="nihil">Tidak ada yang cocok dengan “${q}”.</p>`;
  const item = (url: string, on: boolean, nama: string, ket: string | Raw, id?: string) =>
    html`<li><a class="baris${on ? " on" : ""}" href="${url}"${id ? html` data-id="${id}"` : ""}><span>${nama}</span>${typeof ket === "string" ? (ket ? html`<small>${ket}</small>` : "") : ket}</a></li>`;
  return html`${
    bahan.length
      ? html`<h2>${jenis === "bahan" ? "Harga terbaru di pasar tradisional" : "Bahan"}</h2><ul>${bahan.map((b) =>
          item(`${base}komoditas/${b.id}/`, b.id === aktif, b.nama, b.harga == null ? "" : html`<b>${rp(b.harga)}</b>`, b.id),
        )}</ul>`
      : ""
  }${
    wilayah.length
      ? html`<h2>Wilayah</h2><ul>${wilayah.map((w) =>
          item(
            w.kode === "nasional" ? base : `${base}wilayah/${w.kode}/`,
            w.kode === aktif,
            w.nama,
            [w.provinsi, w.lama ? "data lama" : ""].filter(Boolean).join(" · "),
          ),
        )}</ul>`
      : ""
  }`;
}

export function pasangCari() {
  const dlg = document.getElementById("pencari") as HTMLDialogElement | null;
  if (!dlg) return;
  const base = document.body.dataset["base"]!;
  const input = dlg.querySelector("input")!;
  const temu = dlg.querySelector<HTMLElement>(".temu")!;
  let data: Promise<DataCari> | null = null;
  let jenis: Jenis = "semua";
  let pembuka: HTMLElement | null = null;

  const isi = async () => {
    try {
      data ??= fetch(`${base}cari.json`).then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<DataCari>;
      });
      const d = await data;
      temu.innerHTML = hasilCari(d, jenis, input.value, base, document.body.dataset["aktif"] ?? "").value;
    } catch {
      data = null;
      temu.innerHTML = html`<p class="nihil">Daftar gagal dimuat. Buka <a class="taut" href="${base}komoditas/">daftar bahan</a> atau <a class="taut" href="${base}wilayah/">daftar wilayah</a>.</p>`.value;
    }
  };

  document.querySelectorAll("[data-cari]").forEach((a) => a.setAttribute("role", "button"));
  const buka = (t: HTMLElement) => {
    pembuka = t;
    jenis = (t.dataset["cari"] as Jenis) || "semua";
    input.value = "";
    input.placeholder = JUDUL[jenis];
    input.setAttribute("aria-label", JUDUL[jenis]);
    dlg.classList.toggle("kanan", jenis === "semua");
    temu.innerHTML = "";
    dlg.showModal();
    input.focus();
    void isi();
  };

  document.addEventListener("click", (e) => {
    const t = e.target instanceof Element ? e.target.closest<HTMLElement>("[data-cari]") : null;
    if (!t || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    buka(t);
  });
  document.addEventListener("keydown", (e) => {
    const t = e.target instanceof HTMLElement && e.target.dataset["cari"] ? e.target : null;
    if (t && e.key === " ") {
      e.preventDefault();
      buka(t);
    }
  });
  input.addEventListener("input", () => void isi());
  dlg.querySelector("button")!.addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg) dlg.close();
    const a = e.target instanceof Element ? e.target.closest<HTMLAnchorElement>("a[data-id]") : null;
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
    // Halaman yang bisa mengganti bahan di tempat (beranda, peta) menangkap peristiwa ini.
    const lanjut = document.dispatchEvent(new CustomEvent("pilih-bahan", { detail: a.dataset["id"], cancelable: true }));
    if (!lanjut) {
      e.preventDefault();
      dlg.close();
    }
  });
  dlg.addEventListener("keydown", (e) => {
    const links = [...temu.querySelectorAll<HTMLAnchorElement>("a.baris")];
    const i = links.indexOf(document.activeElement as HTMLAnchorElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const j = i + (e.key === "ArrowDown" ? 1 : -1);
      if (j < 0) input.focus();
      else links[Math.min(j, links.length - 1)]?.focus();
    } else if (e.key === "Enter" && e.target === input) {
      e.preventDefault();
      links[0]?.click();
    }
  });
  dlg.addEventListener("close", () => {
    // "pilih-bahan" bisa merender ulang pembukanya; fokus pindah ke penggantinya.
    const balik = pembuka?.isConnected ? pembuka : document.querySelector<HTMLElement>(`main [data-cari="${jenis}"]`);
    balik?.focus();
  });
}
