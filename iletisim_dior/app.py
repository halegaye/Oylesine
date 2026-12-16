import html
import os
import re
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__)

ALLOWED_CATEGORIES = {"Yatırım", "Çekim", "Bonus", "Acil Durum"}
RATE_LIMIT_WINDOW_SEC = 60
RATE_LIMIT_MAX_REQUESTS = 5
_rate_limit_store: dict[str, list[float]] = defaultdict(list)

DEFAULT_LINKS = {
    "login": "https://www.diorlink.com/links/?btag=2755132",
    "telegram": "https://t.me/diorsupportt",
    "telegram_kanal": "https://t.me/diorresminew",
    "deneme_bonus": "https://t.me/diorbonus_bot",
    "instagram": "https://www.instagram.com/dior.resmi/",
    "x": "https://x.com/Diorofficall",
    "youtube": "https://www.youtube.com/@dior.resmii",
    "facebook": "https://www.facebook.com/profile.php?id=61595227356499",
    "pinterest": "https://www.pinterest.com/casinodiorresmi/",
    "tumblr": "https://www.tumblr.com/diorresmihesabi",
    "tiktok": "https://www.tiktok.com/@diorglobalsayfasi",
    "threads": "https://www.threads.com/@dior.resmi1",
    "medium": "https://medium.com/@diorresmi",
}


def _normalize_phone(phone: str) -> str:
    """Keep digits only and strip leading Turkey country/trunk prefixes for comparison."""
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("90") and len(digits) > 10:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return digits


def _get_banned_phones() -> set[str]:
    """Read comma-separated banned phone numbers from BANNED_PHONES."""
    raw = os.getenv("BANNED_PHONES", "")
    return {_normalize_phone(p) for p in raw.split(",") if _normalize_phone(p)}


def _is_rate_limited(client_ip: str) -> bool:
    """Allow up to RATE_LIMIT_MAX_REQUESTS per IP inside the sliding window."""
    now = time.monotonic()
    cutoff = now - RATE_LIMIT_WINDOW_SEC
    recent = [ts for ts in _rate_limit_store[client_ip] if ts > cutoff]
    if len(recent) >= RATE_LIMIT_MAX_REQUESTS:
        _rate_limit_store[client_ip] = recent
        return True
    recent.append(now)
    _rate_limit_store[client_ip] = recent
    return False


def _format_timestamp() -> str:
    """Return current Turkey time formatted for Telegram messages."""
    try:
        now = datetime.now(ZoneInfo("Europe/Istanbul"))
    except Exception:
        now = datetime.now()
    return now.strftime("%d.%m.%Y %H:%M:%S")


@app.get("/")
def index():
    """Serve the React host HTML page."""
    return send_from_directory(BASE_DIR, "iletisimdior.html")


@app.get("/assets/<path:filename>")
def serve_assets(filename: str):
    """Serve frontend JS/CSS assets with explicit JS MIME type for module scripts."""
    kwargs = {"mimetype": "application/javascript"} if filename.endswith(".js") else {}
    return send_from_directory(BASE_DIR / "assets", filename, **kwargs)


@app.get("/img/<path:filename>")
def serve_image(filename: str):
    """Serve images from img/, falling back from .png to .webp when only .webp exists."""
    img_dir = (BASE_DIR / "img").resolve()
    target = (img_dir / filename).resolve()
    if img_dir not in target.parents:
        abort(404)

    if target.is_file():
        return send_from_directory(img_dir, filename)

    if filename.lower().endswith(".png"):
        webp_rel = f"{filename[:-4]}.webp"
        if (img_dir / webp_rel).is_file():
            return send_from_directory(img_dir, webp_rel, mimetype="image/webp")

    abort(404)


@app.get("/api/config")
def get_config():
    """Return dynamic link configuration expected by the React frontend."""
    return jsonify({"links": DEFAULT_LINKS})


@app.post("/api/call-request")
def submit_call_request():
    """Validate callback form input, check banned phones, and forward to Telegram."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "banned": False, "error": "Geçersiz istek verisi."}), 400

    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    category = str(data.get("category", "")).strip()
    message = str(data.get("message", "")).strip()

    if not name or len(name) > 100:
        return jsonify({"ok": False, "banned": False, "error": "Lütfen geçerli bir ad girin."}), 400
    if not phone or len(phone) > 30:
        return jsonify({"ok": False, "banned": False, "error": "Lütfen geçerli bir telefon numarası girin."}), 400
    if category not in ALLOWED_CATEGORIES:
        return jsonify({"ok": False, "banned": False, "error": "Geçersiz kategori seçimi."}), 400
    if len(message) > 1000:
        return jsonify({"ok": False, "banned": False, "error": "Mesaj en fazla 1000 karakter olabilir."}), 400

    normalized_phone = _normalize_phone(phone)
    if normalized_phone and normalized_phone in _get_banned_phones():
        return jsonify({"ok": False, "banned": True})

    client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    if _is_rate_limited(client_ip):
        return jsonify({"ok": False, "banned": False, "error": "Çok fazla talep gönderildi."}), 429

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or token == "BOT_TOKEN_BURAYA" or not chat_id or chat_id == "CHAT_ID_BURAYA":
        return jsonify({"ok": False, "banned": False, "error": "Telegram ayarları yapılmamış."}), 500

    safe_name = html.escape(name)
    safe_phone = html.escape(phone)
    safe_category = html.escape(category)
    safe_message = html.escape(message) if message else "<i>Belirtilmedi</i>"
    timestamp = html.escape(_format_timestamp())

    telegram_text = "\n".join(
        [
            "📞 <b>Yeni Arama Talebi</b>",
            "",
            f"👤 <b>Ad:</b> {safe_name}",
            f"📱 <b>Telefon:</b> {safe_phone}",
            f"🏷️ <b>Kategori:</b> {safe_category}",
            f"💬 <b>Mesaj:</b> {safe_message}",
            f"🕒 <b>Tarih:</b> {timestamp}",
        ]
    )

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": telegram_text,
                "parse_mode": "HTML",
            },
            timeout=10,
        )
        payload = resp.json()
        if not resp.ok or not payload.get("ok"):
            return jsonify({"ok": False, "banned": False, "error": "Mesaj Telegram'a iletilemedi."}), 502
    except requests.RequestException:
        return jsonify({"ok": False, "banned": False, "error": "Telegram sunucusuna bağlanılamadı."}), 502

    return jsonify({"ok": True, "banned": False})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
