// Baca tanggal & harga di grafik: kursor, sentuhan, atau papan ketik. Memakai delegasi supaya
// tetap bekerja setelah grafik dirender ulang.
type Data = [number, number, string, string];

const cache = new WeakMap<HTMLElement, Data[]>();

function data(el: HTMLElement): Data[] {
  let d = cache.get(el);
  if (!d) cache.set(el, (d = JSON.parse(el.dataset["titik"] ?? "[]") as Data[]));
  return d;
}

function tampil(el: HTMLElement, i: number) {
  const d = data(el);
  const t = d[i];
  const baca = el.querySelector<HTMLElement>(".baca");
  if (!t || !baca) return;
  const [x, y, harga, kapan] = t;
  el.classList.add("dibaca");
  baca.hidden = false;
  const garis = baca.querySelector<HTMLElement>(".garis")!;
  const titik = baca.querySelector<HTMLElement>(".noktah")!;
  const p = baca.querySelector<HTMLElement>("p")!;
  garis.style.left = titik.style.left = `${x / 10}%`;
  titik.style.top = `${y}px`;
  p.innerHTML = "";
  const b = document.createElement("b");
  b.textContent = harga;
  p.append(b, `, ${kapan}`);
  const lebar = el.clientWidth;
  const kiri = Math.max(8, Math.min(lebar - p.offsetWidth - 8, (x / 1000) * lebar - p.offsetWidth / 2));
  p.style.left = `${kiri}px`;
  const satuan = el.dataset["satuan"];
  el.setAttribute("aria-valuenow", String(i));
  el.setAttribute("aria-valuetext", `${kapan}, Rp${harga}${satuan ? ` per ${satuan}` : ""}`);
}

function tutup(el: HTMLElement) {
  el.classList.remove("dibaca");
  const baca = el.querySelector<HTMLElement>(".baca");
  if (baca) baca.hidden = true;
}

const kurva = (e: Event) => (e.target instanceof Element ? e.target.closest<HTMLElement>(".kurva") : null);

export function pasangBaca() {
  const dariKursor = (e: PointerEvent) => {
    const el = kurva(e);
    if (!el) return;
    const r = el.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * 1000;
    const d = data(el);
    let i = 0;
    for (let j = 1; j < d.length; j++) if (Math.abs(d[j]![0] - x) < Math.abs(d[i]![0] - x)) i = j;
    tampil(el, i);
  };
  document.addEventListener("pointermove", dariKursor);
  document.addEventListener("pointerdown", dariKursor);
  document.addEventListener("pointerout", (e) => {
    const el = kurva(e);
    // Sentuhan: pembacaan dibiarkan tampil sampai fokus pindah.
    if (el && e.pointerType === "mouse" && !el.contains(e.relatedTarget as Node | null)) tutup(el);
  });
  document.addEventListener("focusout", (e) => {
    const el = kurva(e);
    if (el) tutup(el);
  });
  document.addEventListener("keydown", (e) => {
    const el = kurva(e);
    if (!el) return;
    const n = data(el).length;
    const i = Number(el.getAttribute("aria-valuenow") ?? n - 1);
    const lompat: Record<string, number> = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: n - 1, PageDown: i - 4, PageUp: i + 4 };
    const j = lompat[e.key];
    if (j == null) {
      if (e.key === "Escape") tutup(el);
      return;
    }
    e.preventDefault();
    tampil(el, Math.max(0, Math.min(n - 1, j)));
  });
}
