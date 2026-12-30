#!/usr/bin/env bash
# Extract mingguan PIHPS -> R2 dari VPS Jakarta, dipanggil cron (setup.sh). Lihat README.md.
# Tanpa argumen: 31 hari terakhir. Argumen diteruskan ke pihps.extract, mis.
#   bash ops/vps-extract/run.sh --start 2026-12-01 --end 2026-12-31
# Diblokir BI = berhenti; jangan ditambah percobaan ulang (docs/PLAN.md, Log keputusan).
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
ENV_FILE=${PIHPS_ENV_FILE:-$HOME/.config/pihps-extract.env}
MANIFEST="$REPO/extract_manifest.json"

log() { echo "$(TZ=Asia/Jakarta date '+%F %T') $*"; }

# Token lewat stdin agar tidak terlihat di daftar proses.
alert() {
  log "PERINGATAN: ${*//$'\n'/ }"
  if [[ -z ${TELEGRAM_BOT_TOKEN:-} || -z ${TELEGRAM_CHAT_ID:-} ]]; then return 0; fi
  printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TELEGRAM_BOT_TOKEN" |
    curl -fsS -m 20 -o /dev/null -K - --data-urlencode "chat_id=$TELEGRAM_CHAT_ID" \
      --data-urlencode 'parse_mode=HTML' --data-urlencode "text=$*" || log 'Telegram gagal terkirim'
}

# Extractor mengirim pesannya sendiri bila gagal; bila berhasil, kabar mingguan dikirim setelah
# situs terbit (pihps.kabar). Ini jaring pengaman untuk kegagalan sebelum manifest akhir ditulis: git, uv, kredensial, timeout.
on_exit() {
  local code=$?
  if ((code != 0)) && [[ ! -f $MANIFEST ]]; then
    alert "<b>❌ Pengambilan harga terhenti</b>

<b>Berhenti di:</b> VPS, sebelum pengambilan selesai (kode $code)
<b>Dampak:</b> harga di situs tidak berubah
<b>Yang perlu Anda lakukan:</b> masuk ke VPS, lihat ~/pihps-extract.log"
  fi
  log "selesai, kode $code"
}

main() {
  exec 9>"$REPO/.git/pihps-extract.lock"
  flock -n 9 || { log 'run lain masih berjalan'; exit 0; }
  cd "$REPO"
  rm -f "$MANIFEST"
  trap on_exit EXIT

  if [[ ! -f $ENV_FILE ]]; then log "tidak ada $ENV_FILE"; exit 1; fi
  set -a
  # shellcheck source=/dev/null
  source "$ENV_FILE"
  set +a
  export PYTHONUTF8=1

  # Kode mengikuti main; hanya fast-forward, jadi clone yang diubah tangan gagal, bukan ditimpa.
  git pull --quiet --ff-only origin main
  uv sync --quiet --frozen --no-default-groups

  local args=("$@")
  if ((${#args[@]} == 0)); then args=(--days 31); fi
  timeout 3h uv run --no-sync python -m pihps.extract --notify failure "${args[@]}"
}

# Seluruh skrip dibaca dulu sebelum jalan, karena `git pull` bisa mengganti file ini.
main "$@"
exit
