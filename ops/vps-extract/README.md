# vps-extract — extract PIHPS dari VPS Jakarta

bi.go.id menolak runner GitHub sejak 28 Des 2026, tetapi menerima VPS Jakarta milik pemilik
(diuji 30 Des 2026). Cron di VPS menjalankan `run.sh` setiap **Minggu 15.23 WIB**: 31 hari
terakhir, 127 request, langsung ke R2 `raw/`. Transformasi, situs, dan alarm tetap di GitHub
Actions; workflow `transform` berjalan Minggu 18.17 WIB.

VPS hanya mengunduh dan menyimpan, jadi tidak perlu akses tulis ke repo. Bukan self-hosted runner,
karena repo ini publik dan pull request orang lain bisa menjalankan kode di server.

## Pasang (sekali, di VPS)

1. **uv** (memasang Python 3.12 sendiri). Lewati bila `uv --version` sudah berhasil.

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   source ~/.local/bin/env
   ```

2. **Clone** khusus untuk cron. Jangan dipakai untuk mengedit: `run.sh` berhenti bila `main` lokal
   tidak bisa di-fast-forward.

   ```bash
   git clone https://github.com/hafidznrg/PIHPS.git ~/pihps
   ```

3. **Kunci R2 khusus VPS.** Cloudflare → R2 → Manage API tokens → Create: izin **Object Read &
   Write**, hanya untuk bucket project ini. Jangan memakai ulang kunci GitHub, supaya masing-masing
   bisa dicabut sendiri.

4. **File kredensial**, hanya bisa dibaca akun Anda:

   ```bash
   mkdir -p ~/.config && install -m 600 /dev/null ~/.config/pihps-extract.env
   nano ~/.config/pihps-extract.env
   ```

   Isinya, dengan nilai di dalam tanda kutip tunggal:

   ```bash
   R2_ENDPOINT='https://<account_id>.r2.cloudflarestorage.com'
   R2_ACCESS_KEY_ID=''
   R2_SECRET_ACCESS_KEY=''
   R2_BUCKET=''
   TELEGRAM_BOT_TOKEN=''
   TELEGRAM_CHAT_ID=''
   ```

5. **Periksa dan pasang cron.** Menguji R2 dan Telegram tanpa menghubungi BI.

   ```bash
   bash ~/pihps/ops/vps-extract/setup.sh
   ```

6. **Run pertama** (beberapa menit; Telegram hanya berbunyi bila gagal):

   ```bash
   bash ~/pihps/ops/vps-extract/run.sh
   ```

   Lalu jalankan workflow `transform` di GitHub supaya data barunya langsung tayang, atau tunggu
   jadwal Minggu.

## Operasional

- Log: `~/pihps-extract.log`. Jadwal: `crontab -l`. Ulangi `setup.sh` bila lokasi `uv` berpindah.
- Rentang lain: `bash ops/vps-extract/run.sh --start 2026-12-01 --end 2026-12-31`.
- Kode mengikuti `main` di setiap run, jadi siapa pun yang bisa push ke `main` bisa menjalankan
  kode di VPS ini.
- Run yang berhasil tidak mengirim pesan; kabar harga dikirim dari GitHub setelah situs terbit
  (Minggu malam). Bila VPS mati, pesan malam itu berbunyi "Tidak ada pengambilan data minggu ini".
  Satu run yang terlewat tertutup oleh run berikutnya.
- **Bila VPS juga ditolak BI** ("⛔ BI menolak pengambilan data"), jangan diulang dan jangan mencari IP lain:
  tanyakan ke BI dengan Support ID di pesan itu. JISDOR memakai IP yang sama.
- Copot: hapus baris bertanda `pihps-extract` lewat `crontab -e`, lalu cabut kunci R2-nya.
