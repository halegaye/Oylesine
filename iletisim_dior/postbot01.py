import asyncio
import copy
import logging
import os
import re
import uuid
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultCachedPhoto,
    InlineQueryResultCachedSticker,
    Message,
    MessageEntity,
)

# ---------------- AYARLAR ----------------
# BotFather'dan aldığın YENİ token'ı buraya yaz (ya da BOT_TOKEN ortam değişkeni kullan)
BOT_TOKEN = os.getenv("BOT_TOKEN", "9213144409:AAGtDk6mqk2wzQ89tlBOXQgPL0igGS6iw_o")

ALLOWED_GROUP_ID = -1005628514764
TARGET_CHANNEL = "@denemeselkanka"  # Ana kanalının adını yaz. Bot kanalda admin olmalı

VALID_BUTTON_STYLES = {"primary", "success", "danger"}

DEFAULT_BUTTONS_TEMPLATE = [
    [
        {
            "text": "🔗 Güncel Giriş Adresi",
            "url": "https://www.diorlink.com/links/?btag=1882524",
            "emoji_id": None,
            "style": "primary",
        }
    ],
    [
        {
            "text": "📲 Bize Ulaşın!",
            "url": "https://iletisimdior.com",
            "emoji_id": None,
            "style": "success",
        },
        {
            "text": "🎁 Deneme Bonusu",
            "url": "https://t.me/Casinodiordenemebonusbot",
            "emoji_id": None,
            "style": "success",
        },
    ],
]
# ----------------------------------------

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

posts_database = {}
draft_database = {}


class AnnouncementFlow(StatesGroup):
    waiting_for_buttons = State()
    waiting_for_default_template = State()


def clean_label(text: str) -> str:
    unwanted_chars = "⚡️⚡️🔗🎁🔥💎🟢🟩💚💖✨🚀👉📌 "
    cleaned = text.strip()
    for char in unwanted_chars:
        cleaned = cleaned.replace(char, "")
    return cleaned.strip() or text.strip()


def extract_paren_links_to_entities(caption: str, existing_entities: list[MessageEntity]) -> tuple[str, list[MessageEntity]]:
    """Metindeki 'Metin (https://...)' kalıplarını temizleyip text_link entity'sine çevirir."""
    if not caption:
        return caption, existing_entities

    pattern = re.compile(r"([^\n(]+?)\s*\((https?://[^\s)]+)\)")
    new_text = ""
    last_idx = 0
    link_entities = []

    for m in pattern.finditer(caption):
        new_text += caption[last_idx:m.start()]

        label = m.group(1).strip()
        url = m.group(2).strip()
        offset_u16 = len(new_text.encode("utf-16-le")) // 2
        length_u16 = len(label.encode("utf-16-le")) // 2

        new_text += label
        link_entities.append(
            MessageEntity(type="text_link", offset=offset_u16, length=length_u16, url=url)
        )
        last_idx = m.end()

    new_text += caption[last_idx:]

    # Link dönüşümü yoksa mevcut entity'ler aynen kalır
    merged = link_entities if link_entities else list(existing_entities)
    return new_text, merged


def parse_buttons_with_entities(message: Message) -> list:
    text = message.text or ""
    entities = message.entities or []
    custom_emojis = [ent for ent in entities if ent.type == "custom_emoji"]
    lines = text.split("\n")
    parsed_matrix = []
    current_utf16_offset = 0

    for line in lines:
        if not line.strip():
            current_utf16_offset += len((line + "\n").encode("utf-16-le")) // 2
            continue

        row_buttons = []
        in_bracket = False
        start_idx = 0

        for i, char in enumerate(line):
            if char == "[":
                in_bracket = True
                start_idx = i + 1
            elif char == "]" and in_bracket:
                in_bracket = False
                content = line[start_idx:i].strip()

                btn_start_u16 = current_utf16_offset + len(line[:start_idx].encode("utf-16-le")) // 2
                btn_end_u16 = current_utf16_offset + len(line[:i].encode("utf-16-le")) // 2

                found_emoji_id = None
                for ent in custom_emojis:
                    if btn_start_u16 <= ent.offset < btn_end_u16:
                        found_emoji_id = str(ent.custom_emoji_id)
                        break

                parts = [p.strip() for p in content.split("|")]
                style = None
                raw_label = None
                url = None

                if len(parts) >= 3 and parts[0].lower() in VALID_BUTTON_STYLES:
                    style = parts[0].lower()
                    raw_label = parts[1]
                    url = parts[-1]
                elif len(parts) >= 2:
                    raw_label = parts[0]
                    url = parts[-1]

                if raw_label and url:
                    final_label = clean_label(raw_label) if found_emoji_id else raw_label
                    row_buttons.append({
                        "text": final_label,
                        "url": url,
                        "emoji_id": found_emoji_id,
                        "style": style,
                    })

        if row_buttons:
            parsed_matrix.append(row_buttons)

        current_utf16_offset += len((line + "\n").encode("utf-16-le")) // 2

    return parsed_matrix


def build_keyboard(buttons_data: list) -> InlineKeyboardMarkup:
    inline_keyboard = []
    for row in buttons_data:
        keyboard_row = []
        for btn in row:
            kwargs = {"text": btn["text"], "url": btn["url"]}
            if btn.get("emoji_id"):
                kwargs["icon_custom_emoji_id"] = btn["emoji_id"]
            if btn.get("style") in VALID_BUTTON_STYLES:
                kwargs["style"] = btn["style"]
            keyboard_row.append(InlineKeyboardButton(**kwargs))
        inline_keyboard.append(keyboard_row)
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def build_review_keyboard(draft_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Direkt Hazırla ve Bas",
                    callback_data=f"draft:approve:{draft_id}",
                ),
                InlineKeyboardButton(
                    text="✏️ Butonları Değiştir",
                    callback_data=f"draft:edit:{draft_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="❌ İptal",
                    callback_data=f"draft:cancel:{draft_id}",
                )
            ],
        ]
    )


async def publish_post(message: Message, draft_data: dict, buttons_matrix: list):
    keyboard = build_keyboard(buttons_matrix)
    post_id = str(uuid.uuid4())[:6]
    original_entities = [MessageEntity(**ent) for ent in draft_data.get("entities", [])]

    posts_database[post_id] = {
        "type": "photo",
        "photo": draft_data["photo"],
        "caption": draft_data["caption"],
        "caption_entities": original_entities,
        "reply_markup": keyboard,
    }

    try:
        await bot.send_photo(
            chat_id=TARGET_CHANNEL,
            photo=draft_data["photo"],
            caption=draft_data["caption"] or None,
            caption_entities=original_entities or None,
            parse_mode=None,
            reply_markup=keyboard,
        )
    except Exception as exc:
        logging.exception("KANAL PAYLAŞIM HATASI: %s", exc)
        await message.answer(
            f"Kanala gönderilemedi ({exc}). Botun {TARGET_CHANNEL} kanalında admin ve paylaşım yetkisi olduğundan emin ol."
        )
        return

    bot_info = await bot.get_me()
    await message.answer(
        f"Paylaşıldı! Kanal: {TARGET_CHANNEL} | Post ID: {post_id}\n"
        f"Inline yedek: @{bot_info.username} {post_id}"
    )


async def publish_sticker_post(message: Message, draft_data: dict, buttons_matrix: list):
    keyboard = build_keyboard(buttons_matrix)
    post_id = str(uuid.uuid4())[:6]

    posts_database[post_id] = {
        "type": "sticker",
        "sticker": draft_data["sticker"],
        "reply_markup": keyboard,
    }

    try:
        await bot.send_sticker(
            chat_id=TARGET_CHANNEL,
            sticker=draft_data["sticker"],
            reply_markup=keyboard,
        )
    except Exception as exc:
        logging.exception("STICKER KANAL PAYLAŞIM HATASI: %s", exc)
        await message.answer(
            f"Sticker kanala gönderilemedi ({exc}). Kanalda sticker/mesaj yetkisini kontrol et."
        )
        return

    await message.answer(f"Sticker paylaşıldı! Kanal: {TARGET_CHANNEL} | Post ID: {post_id}")


async def publish_draft(message: Message, draft_data: dict, buttons_matrix: list):
    """Taslağın türüne göre doğru paylaşım fonksiyonunu çağırır."""
    if draft_data.get("type") == "sticker":
        await publish_sticker_post(message, draft_data, buttons_matrix)
    else:
        await publish_post(message, draft_data, buttons_matrix)


@dp.message(F.chat.id == ALLOWED_GROUP_ID, F.sticker)
async def auto_draft_from_sticker(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return

    draft_id = str(uuid.uuid4())[:8]
    sticker_id = message.sticker.file_id
    draft_database[draft_id] = {"type": "sticker", "sticker": sticker_id}

    await bot.send_sticker(
        chat_id=message.chat.id,
        sticker=sticker_id,
        reply_markup=build_keyboard(DEFAULT_BUTTONS_TEMPLATE),
    )
    await message.answer(
        f"Sticker taslağı hazır ({TARGET_CHANNEL}). Bu butonlarla basılsın mı?",
        reply_markup=build_review_keyboard(draft_id),
    )


# --- VARSAYILAN BUTON ŞABLONUNU GÜNCELLE ---
@dp.message(Command("butonlar"), F.chat.id == ALLOWED_GROUP_ID)
async def cmd_set_default_buttons(message: Message, state: FSMContext):
    await message.answer(
        "Yeni varsayılan buton şablonunu düz metin olarak gönder:\n\n"
        "[primary | 🔗 Güncel Giriş Adresi | https://www.diorlink.com/links/?btag=1882524]\n"
        "[success | 📲 Bize Ulaşın! | https://iletisimdior.com][success | 🎁 Deneme Bonusu | https://t.me/Casinodiordenemebonusbot]"
    )
    await state.set_state(AnnouncementFlow.waiting_for_default_template)


@dp.message(AnnouncementFlow.waiting_for_default_template, F.chat.id == ALLOWED_GROUP_ID)
async def save_default_buttons(message: Message, state: FSMContext):
    global DEFAULT_BUTTONS_TEMPLATE
    parsed = parse_buttons_with_entities(message)
    if not parsed:
        await message.answer("Buton algılanamadı. Formatı kontrol edip tekrar gönder.")
        return
    DEFAULT_BUTTONS_TEMPLATE = parsed
    await state.clear()
    await message.answer("Varsayılan buton şablonu güncellendi.")


# --- KOMUTSUZ: GRUBA FOTOĞRAF + METİN DÜŞÜNCE OTOMATİK ÖNİZLEME ---
@dp.message(F.chat.id == ALLOWED_GROUP_ID, F.photo)
async def auto_draft_from_photo(message: Message, state: FSMContext):
    if await state.get_state() is not None:
        return

    draft_id = str(uuid.uuid4())[:8]
    raw_caption = message.caption or ""
    raw_entities = list(message.caption_entities) if message.caption_entities else []

    # Metinde custom_emoji yoksa ve (https://...) kalıbı varsa text_link'e çevir
    has_custom_emoji = any(e.type == "custom_emoji" for e in raw_entities)
    if not has_custom_emoji and "(" in raw_caption:
        final_caption, final_entities = extract_paren_links_to_entities(raw_caption, raw_entities)
    else:
        final_caption, final_entities = raw_caption, raw_entities

    draft_data = {
        "type": "photo",
        "photo": message.photo[-1].file_id,
        "caption": final_caption,
        "entities": [ent.model_dump() for ent in final_entities],
    }
    draft_database[draft_id] = draft_data

    await bot.send_photo(
        chat_id=message.chat.id,
        photo=draft_data["photo"],
        caption=draft_data["caption"] or None,
        caption_entities=final_entities or None,
        reply_markup=build_keyboard(DEFAULT_BUTTONS_TEMPLATE),
    )
    await message.answer(
        f"Taslak hazır ({TARGET_CHANNEL}). Bu butonlarla basılsın mı?",
        reply_markup=build_review_keyboard(draft_id),
    )


# --- BUTON TEPKİLERİ ---
@dp.callback_query(F.data.startswith("draft:"), F.message.chat.id == ALLOWED_GROUP_ID)
async def handle_draft_callback(callback: CallbackQuery, state: FSMContext):
    _, action, draft_id = callback.data.split(":", 2)
    draft_data = draft_database.get(draft_id)

    if not draft_data:
        await callback.answer("Taslak bulunamadı veya süresi doldu.", show_alert=True)
        return

    if action == "approve":
        await callback.answer("Kanala gönderiliyor...")
        await callback.message.edit_reply_markup(reply_markup=None)
        await publish_draft(callback.message, draft_data, copy.deepcopy(DEFAULT_BUTTONS_TEMPLATE))
        draft_database.pop(draft_id, None)

    elif action == "edit":
        await callback.answer()
        await callback.message.edit_reply_markup(reply_markup=None)
        await state.update_data(active_draft_id=draft_id)
        await callback.message.answer(
            "Yeni buton satırlarını gönder:\n"
            "[primary | 🔗 Güncel Giriş Adresi | https://www.diorlink.com/links/?btag=1882524]\n"
            "[success | 📲 Bize Ulaşın! | https://iletisimdior.com][success | 🎁 Deneme Bonusu | https://t.me/Casinodiordenemebonusbot]"
        )
        await state.set_state(AnnouncementFlow.waiting_for_buttons)

    elif action == "cancel":
        draft_database.pop(draft_id, None)
        await callback.answer("İptal edildi.")
        await callback.message.edit_text("Taslak iptal edildi.")


# --- ÖZEL BUTON GİRİŞİ ---
@dp.message(AnnouncementFlow.waiting_for_buttons, F.chat.id == ALLOWED_GROUP_ID)
async def process_custom_buttons(message: Message, state: FSMContext):
    parsed_buttons = parse_buttons_with_entities(message)
    if not parsed_buttons:
        await message.answer("Buton algılanamadı. Formatı kontrol edip tekrar gönder.")
        return

    data = await state.get_data()
    draft_data = draft_database.pop(data.get("active_draft_id"), None)

    if not draft_data:
        await message.answer("Taslak bulunamadı, yeni görsel veya sticker gönder.")
        await state.clear()
        return

    await publish_draft(message, draft_data, parsed_buttons)
    await state.clear()


# --- INLINE YEDEK ---
@dp.inline_query()
async def inline_query_handler(query: InlineQuery):
    post_data = posts_database.get(query.query.strip())
    if not post_data and posts_database:
        post_data = posts_database[list(posts_database.keys())[-1]]
    if not post_data:
        return

    if post_data["type"] == "sticker":
        result = InlineQueryResultCachedSticker(
            id=str(uuid.uuid4()),
            sticker_file_id=post_data["sticker"],
            reply_markup=post_data["reply_markup"],
        )
    else:
        result = InlineQueryResultCachedPhoto(
            id=str(uuid.uuid4()),
            photo_file_id=post_data["photo"],
            title="📢 Gönderiyi Kanala Bas",
            description="Butonlu duyuruyu göndermek için tıkla",
            caption=post_data["caption"],
            caption_entities=post_data["caption_entities"],
            reply_markup=post_data["reply_markup"],
        )

    try:
        await query.answer(results=[result], cache_time=1, is_personal=True)
    except Exception as exc:
        logging.exception("INLINE QUERY HATA: %s", exc)


async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())