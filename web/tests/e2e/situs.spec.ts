import { expect, test, type Page } from "@playwright/test";
import type { Meta, PetaDoc, TrenDoc, WilayahDoc } from "../../src/lib/types";

/** Kumpulkan galat JS & console.error selama tes; harus kosong. */
function pantauGalat(page: Page): string[] {
  const errs: string[] = [];
  page.on("pageerror", (e) => errs.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errs.push(m.text()));
  return errs;
}

async function tanpaLuberHorizontal(page: Page) {
  const { sw, cw } = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    cw: document.documentElement.clientWidth,
  }));
  expect(sw, `${page.url()} tidak boleh bisa digeser ke samping`).toBeLessThanOrEqual(cw);
}

const ambil = async <T>(page: Page, path: string) => (await (await page.request.get(`./data/serving/${path}`)).json()) as T;

const judul = (page: Page) => page.getByRole("heading", { level: 1 });

// Satu-satunya e2e yang menahan deploy (web.yml): halaman utama terbuka, berisi harga, tanpa
// galat JS. Jangan bergantung pada isi data tertentu di sini.
test("halaman utama terbuka dan berisi harga @smoke", async ({ page }) => {
  const errs = pantauGalat(page);
  const meta = await ambil<Meta>(page, "meta.json");
  const wilayah = meta.wilayah.find((w) => w.is_aktif && w.kode !== "nasional")!.kode;
  for (const path of ["./", "./peta/", `./komoditas/${meta.komoditas[0]!.id}/`, `./wilayah/${wilayah}/`]) {
    await page.goto(path);
    await expect(judul(page), path).toBeVisible();
    await expect(page.locator("main"), path).toContainText(/Rp\s?\d/);
  }
  await page.goto("./jelajahi/");
  await expect(judul(page)).toBeVisible();
  expect(errs).toEqual([]);
});

test("beranda: bahan dengan perubahan terbesar, semua bahan, dan grafik terbaca", async ({ page }) => {
  const errs = pantauGalat(page);
  const meta = await ambil<Meta>(page, "meta.json");
  const nas = await ambil<WilayahDoc>(page, "wilayah/nasional.json");
  const level2 = meta.komoditas.filter((k) => k.level === 2).map((k) => k.id as string);
  const skor = nas.pasar
    .find((p) => p.jenis_pasar_id === 1)!
    .terkini.filter((t) => level2.includes(t.komoditas_id) && t.is_aktif && t.harga_7h)
    .map((t) => ({ id: t.komoditas_id, p: Math.abs(Math.round(t.harga) - Math.round(t.harga_7h!)) / Math.round(t.harga_7h!) }))
    .sort((a, b) => b.p - a.p);

  await page.goto("./");
  const baris = page.locator("#semua-bahan a.baris");
  await expect(baris).toHaveCount(level2.length);
  const terpilih = page.locator("#semua-bahan a[aria-current]");
  await expect(terpilih).toHaveCount(1);
  if (skor[0] && skor[0].p !== skor[1]?.p) await expect(terpilih).toHaveAttribute("data-id", skor[0].id);
  await expect(judul(page)).toHaveText((await terpilih.locator("> span").innerText()).split("\n")[0]!.replace(/\s+\d+ \w{3}$/, ""));
  await expect(page.locator("#puncak .raksasa .sr")).toHaveText(/^Rp[\d.]+ per \S+$/);
  await expect(page.locator("#puncak .ubah")).toContainText(/Naik|Turun|Tetap|Belum ada pembanding/);
  await expect(page.locator("footer")).toContainText("PIHPS Nasional – Bank Indonesia");
  await expect(page.locator("footer")).toContainText("tidak berafiliasi");
  await expect(page.locator("#puncak")).toContainText("Grafik tidak dimulai dari nol");

  const grafik = page.locator("#puncak .kurva:visible");
  await expect(grafik).toHaveCount(1);
  await grafik.focus();
  const akhir = await grafik.getAttribute("aria-valuetext");
  await page.keyboard.press("ArrowLeft");
  await expect(grafik).not.toHaveAttribute("aria-valuetext", akhir!);
  await expect(grafik.locator(".baca p")).toContainText(/\d/);
  await grafik.blur();
  await expect(grafik.locator(".baca")).toBeHidden();
  const kotak = (await grafik.boundingBox())!;
  await grafik.click({ position: { x: kotak.width / 2, y: kotak.height - 20 } });
  await expect(grafik.locator(".baca p")).toContainText("minggu");
  await tanpaLuberHorizontal(page);
  expect(errs).toEqual([]);
});

test("beranda: ganti bahan di tempat, tercatat di ?k=", async ({ page }) => {
  const errs = pantauGalat(page);
  await page.goto("./");
  const lain = page.locator("#semua-bahan a.baris:not(.on)").filter({ has: page.locator("b:not(.kosong)") }).first();
  const id = (await lain.getAttribute("data-id"))!;
  const harga = (await lain.locator("> b").textContent())!;
  await lain.click();
  await expect(page).toHaveURL(new RegExp(`\\?k=${id}$`));
  await expect(page.locator("#puncak .raksasa .sr")).toContainText(harga);
  await expect(page.locator(`#semua-bahan a[data-id="${id}"]`)).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("link", { name: "Lihat rincian" })).toHaveAttribute("href", new RegExp(`komoditas/${id}/$`));
  await page.reload();
  await expect(page.locator("#puncak .raksasa .sr")).toContainText(harga);

  // pemilih di judul mengganti bahan tanpa pindah halaman
  await judul(page).getByRole("button").click();
  await page.locator('#pencari a[data-id="com_1"]').click();
  await expect(page.locator("#pencari")).toBeHidden();
  await expect(page).toHaveURL(/\?k=com_1$/);
  await expect(judul(page).getByRole("button")).toBeFocused();
  expect(errs).toEqual([]);
});

test.describe("tanpa JavaScript", () => {
  test.use({ javaScriptEnabled: false });
  test("beranda tetap lengkap dan baris adalah tautan", async ({ page }) => {
    await page.goto("./");
    await expect(judul(page)).toBeVisible();
    await expect(page.locator("#puncak .raksasa")).toBeVisible();
    await expect(page.locator("#puncak .kurva:visible svg path")).toHaveCount(1);
    const baris = page.locator("#semua-bahan a.baris");
    expect(await baris.count()).toBeGreaterThanOrEqual(21);
    await baris.nth(1).click();
    await expect(page).toHaveURL(/komoditas\/com_\d+\/$/);
    await expect(judul(page)).toBeVisible();
    await page.getByRole("link", { name: "Cari bahan atau wilayah" }).click();
    await expect(page).toHaveURL(/komoditas\/$/);
  });
});

test("spanduk data lama muncul hanya bila harganya > 14 hari", async ({ page }) => {
  const spanduk = page.locator("#spanduk-basi");
  await page.goto("./");
  const acuan = Date.parse((await spanduk.getAttribute("data-acuan")) ?? "");
  await page.clock.setFixedTime(acuan + (14 * 24 - 1) * 3600_000);
  await page.reload();
  await expect(spanduk).toBeHidden();
  await page.clock.setFixedTime(acuan + (14 * 24 + 1) * 3600_000);
  await page.reload();
  await expect(spanduk).toBeVisible();
  await expect(spanduk).toContainText("belum diperbarui sejak");
  await tanpaLuberHorizontal(page);
});

test("pencarian: bisa dipakai dengan papan ketik, fokus kembali, Escape menutup", async ({ page }) => {
  const errs = pantauGalat(page);
  await page.goto("./tentang/");
  const pembuka = page.getByRole("button", { name: "Cari bahan atau wilayah" });
  await pembuka.focus();
  await page.keyboard.press("Enter");
  const dlg = page.getByRole("dialog");
  const isian = dlg.getByRole("textbox");
  await expect(isian).toBeFocused();
  await expect(dlg.locator("a.baris").first()).toBeVisible();
  await isian.fill("cabai rawit");
  await expect(dlg.locator("a.baris")).toHaveCount(2);
  await page.keyboard.press("ArrowDown");
  await expect(dlg.locator("a.baris").first()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dlg).toBeHidden();
  await expect(pembuka).toBeFocused();
  await page.keyboard.press("Enter");
  await isian.fill("zzzz");
  await expect(dlg).toContainText("Tidak ada yang cocok");
  await isian.fill("cabai rawit merah");
  await expect(dlg.locator("a.baris")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/komoditas\/com_16\/$/);
  expect(errs).toEqual([]);
});

test("cari wilayah membuka halaman provinsi dengan perbandingan nasional", async ({ page }) => {
  await page.goto("./");
  // Provinsi pertama yang punya pembanding di data: satu provinsi bisa saja kosong di sumber.
  const peta = await ambil<PetaDoc>(page, "peta/pasar_tradisional.json");
  const kode = Object.entries(peta.komoditas)
    .filter(([id]) => id.startsWith("com_"))
    .flatMap(([, rows]) => rows)
    .find((r) => r.is_aktif && r.selisih_pct_nasional != null)?.kode_wilayah;
  expect(kode, "minimal satu provinsi punya pembanding nasional").toBeTruthy();
  const meta = await ambil<Meta>(page, "meta.json");
  const nama = meta.wilayah.find((w) => w.kode === kode)!.nama.replace("Kepulauan Bangka", "Bangka");
  await page.getByRole("button", { name: "Cari bahan atau wilayah" }).click();
  await page.getByRole("dialog").getByRole("textbox").fill(nama);
  await page.locator(`#pencari a[href$="/wilayah/${kode}/"]`).click();
  await expect(page).toHaveURL(new RegExp(`/wilayah/${kode}/$`));
  await expect(judul(page)).toHaveText(nama);
  await expect(page.locator(".wilayah-puncak")).toContainText(/dari \d+ bahan .*rata-rata nasional/);
  await expect(page.getByRole("heading", { name: /(Lebih murah|Lebih mahal|Sama) (dari|dengan) nasional/ }).first()).toBeVisible();
  await expect(page.locator(".titik")).toBeVisible();
  await tanpaLuberHorizontal(page);
});

test("wilayah: tren harga per bahan, lewat pilihan atau daftar", async ({ page }) => {
  const errs = pantauGalat(page);
  const meta = await ambil<Meta>(page, "meta.json");
  // Wilayah pertama yang dua bahannya punya riwayat penuh: wilayah tertentu bisa kosong di sumber.
  let kode = "";
  let dua: string[] = [];
  for (const w of meta.wilayah.filter((x) => x.is_aktif && x.level === "provinsi")) {
    const doc = await ambil<WilayahDoc>(page, `wilayah/${w.kode}.json`);
    const p = doc.pasar.find((x) => x.jenis_pasar_id === 1);
    const n = (s: (number | null)[] | undefined) => s?.filter((v) => v != null).length ?? 0;
    dua = p?.terkini.filter((t) => t.is_aktif && t.komoditas_id.startsWith("com_") && n(p.harian.harga[t.komoditas_id]) > 20 && n(p.bulanan.harga[t.komoditas_id]) > 24).map((t) => t.komoditas_id) ?? [];
    kode = w.kode;
    if (dua.length > 1) break;
  }
  expect(dua.length, "minimal satu provinsi punya dua bahan dengan riwayat").toBeGreaterThan(1);
  await page.goto(`./wilayah/${kode}/?k=${dua[0]}`);
  const pilih = page.getByRole("combobox", { name: "Pilih bahan" });
  await expect(pilih).toHaveValue(dua[0]!);
  const grafik = page.locator("#grafik .kurva:visible");
  const titik = async () => Number(await grafik.getAttribute("aria-valuemax"));
  const setahun = await titik();
  await page.getByRole("button", { name: /^Sejak \d{4}$/ }).click();
  await expect.poll(titik).toBeGreaterThan(setahun);
  await page.getByRole("button", { name: "3 bulan" }).click();
  await expect(page.locator("#bawah")).toContainText("harga harian");
  await grafik.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(grafik.locator(".baca p")).toBeVisible();
  // Memilih dari daftar mengganti grafik, tidak meninggalkan halaman, dan rentangnya tetap.
  await page.locator(`#semua-bahan a[data-id="${dua[1]}"]`).click();
  await expect(pilih).toHaveValue(dua[1]!);
  await expect(page).toHaveURL(new RegExp(`/wilayah/${kode}/`));
  await expect(page.getByRole("button", { name: "3 bulan" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#tren")).toBeInViewport();
  await tanpaLuberHorizontal(page);
  expect(errs).toEqual([]);
});

test("wilayah tanpa pasar tradisional menyebut jenis pasar yang tampil", async ({ page }) => {
  const meta = await ambil<Meta>(page, "meta.json");
  const w = meta.wilayah.find((x) => !x.jenis_pasar.includes(1));
  test.skip(!w, "semua wilayah di data ini punya pasar tradisional");
  await page.goto(`./wilayah/${w!.kode}/`);
  await expect(page.locator("main")).toContainText("Belum ada data pasar tradisional di sini. Yang tampil:");
  await expect(page.locator("main")).not.toContainText("0 dari 0");
  await tanpaLuberHorizontal(page);
});

test("rincian bahan: jenis pasar, rentang, rantai pasok, provinsi", async ({ page }) => {
  const errs = pantauGalat(page);
  const tren = await ambil<TrenDoc>(page, "tren/com_13.json");
  await page.goto("./komoditas/com_13/");
  await expect(judul(page)).toHaveText("Cabai merah besar");
  const angka = page.locator("#atas .besar .sr");
  const awal = (await angka.textContent())!;
  const pasar = page.getByRole("group", { name: "Jenis pasar" });
  await expect(pasar.getByRole("button")).toHaveCount(tren.nasional_terkini.length);
  const lain = tren.nasional_terkini.find((t) => t.jenis_pasar_id !== 1 && `Rp${Math.round(t.harga).toLocaleString("id-ID")} per kg` !== awal)!;
  const tombol = pasar.locator(`[data-pasar="${lain.jenis_pasar_id}"]`);
  await tombol.click();
  await expect(tombol).toHaveAttribute("aria-pressed", "true");
  await expect(tombol).toBeFocused();
  await expect(angka).not.toHaveText(awal);
  await expect(page.locator("#atas .ubah")).toContainText(` di ${(await tombol.textContent())!.toLowerCase()}`);
  await expect(page.locator("#judul-prov + p")).toContainText("pasar tradisional");

  const grafik = page.locator("#grafik .kurva:visible");
  const setahun = Number(await grafik.getAttribute("aria-valuemax"));
  await page.getByRole("button", { name: /^Sejak \d{4}$/ }).click();
  await expect.poll(async () => Number(await grafik.getAttribute("aria-valuemax"))).toBeGreaterThan(setahun);
  await expect(page.locator("#bawah")).toContainText("Grafik tidak dimulai dari nol");
  await expect(page.locator("#bawah .banding li")).toHaveCount(3);
  await expect(page.locator("#judul-jalur")).toBeVisible();
  const lihat = page.locator("#provinsi summary");
  if (await lihat.count()) {
    await lihat.click();
    await expect(page.locator("#provinsi a.baris")).toHaveCount(tren.provinsi_terkini.length);
  }
  await tanpaLuberHorizontal(page);
  expect(errs).toEqual([]);
});

test("peta: SVG tanpa distorsi, pilih provinsi, ganti bahan, ?k=", async ({ page }) => {
  const errs = pantauGalat(page);
  await page.goto("./peta/?k=com_1&p=pasar_modern");
  await expect(judul(page)).toHaveText("Beras bawah I");
  await expect(page.locator("#peta path.prov")).toHaveCount(34);
  for (const svg of await page.locator("#peta svg").all()) {
    const box = (await svg.boundingBox())!;
    const [, , w, h] = (await svg.getAttribute("viewBox"))!.split(" ").map(Number) as [number, number, number, number];
    expect(box.width / box.height / (w / h), "peta tidak direntang").toBeCloseTo(1, 1);
  }
  if (page.viewportSize()!.width >= 768) {
    const box = (await page.locator("#peta").boundingBox())!;
    expect(box.width / box.height, "rasio peta Indonesia ±2,7").toBeGreaterThan(2.5);
    expect(box.width / box.height).toBeLessThan(2.9);
  }
  await expect(page.locator("#ujung")).toContainText("paling murah");
  await expect(page.locator("#ujung")).toContainText("paling mahal");

  // papan ketik
  const jatim = page.locator('#peta path[data-bps="35"]');
  await jatim.focus();
  await page.keyboard.press("Enter");
  await expect(jatim).toHaveAttribute("aria-pressed", "true");
  await expect(jatim).toBeFocused();
  await expect(page.locator("#terpilih")).toContainText("Jawa Timur");
  await expect(page.locator("#terpilih")).toContainText(/Rp\d|Belum ada data/);
  // ketuk
  await page.locator('#peta path[data-bps="61"]').dispatchEvent("click");
  await expect(page.locator("#terpilih")).toContainText("Kalimantan Barat");
  await expect(page.locator('#peta path[aria-pressed="true"]')).toHaveCount(1);
  // garis penunjuk hanya di layar lebar, dan hanya bila provinsinya punya titik
  if (page.viewportSize()!.width >= 768) await expect(page.locator("#penunjuk path")).toHaveCount(await page.locator("#terpilih .titik i.on").count());

  await judul(page).getByRole("button").click();
  await page.locator('#pencari a[data-id="com_13"]').click();
  await expect(page).toHaveURL(/\?k=com_13$/);
  await expect(judul(page)).toHaveText("Cabai merah besar");
  await expect(page.locator("#terpilih")).toContainText("Kalimantan Barat");
  await tanpaLuberHorizontal(page);
  expect(errs).toEqual([]);
});

const HALAMAN = ["./", "./peta/", "./komoditas/", "./komoditas/cat_1/", "./wilayah/", "./tentang/", "./jelajahi/"];

test("halaman lain tidak meluber (juga di layar 320px) dan tanpa galat", async ({ page }) => {
  const errs = pantauGalat(page);
  for (const lebar of [page.viewportSize()!.width, 320, 900]) {
    await page.setViewportSize({ width: lebar, height: 800 });
    for (const path of HALAMAN) {
      await page.goto(path);
      await expect(judul(page)).toBeVisible();
      await tanpaLuberHorizontal(page);
    }
  }
  await page.goto("./tentang/#metode");
  await expect(page.locator("#metode")).toBeInViewport();
  expect(errs).toEqual([]);
});

test("target sentuh minimal 44px di ponsel", async ({ page, isMobile }) => {
  test.skip(!isMobile, "khusus layar sentuh");
  for (const path of [...HALAMAN, "./komoditas/com_13/"]) {
    await page.goto(path);
    const kecil = await page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>("a, button, summary")]
        // tautan di tengah kalimat dikecualikan (WCAG 2.5.8)
        .filter((e) => e.offsetParent && !e.closest("p:not(:has(> .sentuh:only-child)), .lewati") && !e.matches(".lewati"))
        .map((e) => ({ t: e.textContent!.trim().slice(0, 30), h: e.getBoundingClientRect().height }))
        .filter((e) => e.h < 43.5),
    );
    expect(kecil, path).toEqual([]);
  }
});

// Butuh akses ke jsDelivr & extensions.duckdb.org (jalur produksi). Lewati di lingkungan
// tanpa internet dengan E2E_OFFLINE=1.
test("jelajahi: DuckDB-WASM menjalankan SQL atas Parquet", async ({ page }) => {
  test.skip(!!process.env.E2E_OFFLINE, "butuh akses CDN DuckDB");
  test.setTimeout(120_000);
  const errs = pantauGalat(page);
  await page.goto("./jelajahi/");
  const jalankan = page.getByRole("button", { name: "Jalankan" });
  await jalankan.click();
  await expect(page.locator("#hasil table")).toBeVisible({ timeout: 90_000 });
  await expect(page.locator("#hasil table tbody tr").first()).toBeVisible();
  await page.getByRole("button", { name: "Cabai rawit merah per bulan" }).click();
  await expect(page.locator("#hasil h2")).toHaveText("Cabai rawit merah per bulan");
  await expect(page.locator("#hasil td.g i").first()).toBeVisible();
  const unduhan = page.waitForEvent("download");
  await page.getByRole("button", { name: "Unduh CSV" }).click();
  expect((await unduhan).suggestedFilename()).toBe("hasil-kueri-pihps.csv");
  await page.fill("#sql", "select count(*) as n from harga where is_outlier");
  await jalankan.click();
  await expect(page.locator("#hasil table td").first()).toHaveText(/^\d/);
  // contoh tidak menghilangkan kueri ketikan sendiri
  await page.getByRole("button", { name: "Cabai rawit merah per bulan" }).click();
  await page.getByRole("button", { name: "Kembalikan kueri saya" }).click();
  await expect(page.locator("#sql")).toHaveValue("select count(*) as n from harga where is_outlier");
  await expect(jalankan).toBeEnabled();
  await page.fill("#sql", "select * from tabel_tidak_ada");
  await jalankan.click();
  await expect(page.locator("#hasil [role=alert]")).toContainText("tabel_tidak_ada");
  expect(errs.filter((e) => !e.includes("tabel_tidak_ada"))).toEqual([]);
});
