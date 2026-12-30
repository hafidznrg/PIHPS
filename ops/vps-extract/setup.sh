#!/usr/bin/env bash
# Periksa kredensial, lalu pasang/perbarui cron extract PIHPS di VPS. Tidak menghubungi BI.
# Aman dijalankan ulang: baris cron lama diganti, baris milik program lain tidak disentuh.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
RUN="$REPO/ops/vps-extract/run.sh"
ENV_FILE="$HOME/.config/pihps-extract.env"
LOG="$HOME/pihps-extract.log"
MARK='# pihps-extract'
SLOT=15:23 # WIB, hari Minggu; JISDOR di VPS yang sama hanya jalan pada hari kerja

for bin in git uv flock curl crontab timeout; do
  command -v "$bin" >/dev/null || { echo "Belum terpasang: $bin" >&2; exit 1; }
done
[[ -f $ENV_FILE ]] || { echo "Belum ada $ENV_FILE, lihat README.md" >&2; exit 1; }
if [[ $(stat -c %a "$ENV_FILE") != 600 ]]; then
  echo "Izin $ENV_FILE harus 600: chmod 600 $ENV_FILE" >&2
  exit 1
fi

cd "$REPO"
uv sync --quiet --frozen --no-default-groups
set -a
# shellcheck source=/dev/null
source "$ENV_FILE"
set +a
for v in R2_ENDPOINT R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID; do
  [[ -n ${!v:-} ]] || { echo "$v kosong di $ENV_FILE" >&2; exit 1; }
done
PYTHONUTF8=1 uv run --no-sync python - <<'PY'
import sys
from datetime import UTC, datetime

from pihps.config import R2Config
from pihps.notify import send_telegram
from pihps.storage import R2Storage

key = "monitoring/vps-extract.json"
r2 = R2Storage(R2Config.from_env())
r2.put_json(key, {"diperiksa_pada": datetime.now(UTC).isoformat()})
r2.get_json(key)
print(f"R2: baca dan tulis berhasil ({key})")
if not send_telegram("✅ <b>VPS siap mengambil harga</b>\nPenyimpanan dan Telegram berfungsi."):
    sys.exit("Telegram gagal, periksa token dan chat id")
print("Telegram: pesan uji terkirim")
PY

# Cron memakai zona waktu server, jadi jam WIB diterjemahkan lebih dulu.
at="TZ=\"Asia/Jakarta\" 2026-01-04 $SLOT" # Minggu
line="$(date -d "$at" '+%-M %-H * * %w') PATH=$(dirname "$(command -v uv)"):/usr/bin:/bin bash \"$RUN\" >>\"$LOG\" 2>&1 $MARK"
current=$(crontab -l 2>/dev/null | grep -vF "$MARK" || true)
printf '%s\n' "${current:+$current$'\n'}$line" | crontab -
echo "Cron terpasang (zona waktu server: $(date +%Z)):"
crontab -l | grep -F "$MARK"
