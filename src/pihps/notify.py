"""Notifikasi Telegram."""

from __future__ import annotations

import html
import logging
import re
from typing import Any

import httpx

from pihps.config import TelegramConfig

log = logging.getLogger(__name__)


def send_telegram(
    text: str,
    cfg: TelegramConfig | None = None,
    *,
    tombol: list[tuple[str, str]] | None = None,
) -> bool:
    """Kirim pesan HTML. `tombol` = [(label, url)], ditampilkan sebaris di bawah pesan."""
    cfg = cfg or TelegramConfig.from_env()
    if cfg is None:
        log.warning("TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID tidak di-set, notifikasi dilewati")
        return False
    payload: dict[str, Any] = {
        "chat_id": cfg.chat_id,
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if tombol:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": t, "url": u} for t, u in tombol]]}
    url = f"https://api.telegram.org/bot{cfg.bot_token}/sendMessage"
    resp = httpx.post(url, json=payload, timeout=20)
    if resp.status_code == 400 and "parse" in resp.text:
        # Format rusak tidak boleh membuat alarm hilang: kirim ulang sebagai teks polos.
        log.error("HTML pesan ditolak Telegram, dikirim sebagai teks: %s", resp.text[:200])
        del payload["parse_mode"]
        payload["text"] = html.unescape(re.sub(r"<[^>]+>", "", text))[:4000]
        resp = httpx.post(url, json=payload, timeout=20)
    if resp.status_code != 200:
        log.error("Telegram gagal: HTTP %s %s", resp.status_code, resp.text[:200])
        return False
    return True
