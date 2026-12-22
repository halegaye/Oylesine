import asyncio
import logging
import uuid
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultCachedPhoto,
    InlineQuery,
    Message,
    MessageEntity
)

# ---------------- AYARLAR ----------------
BOT_TOKEN = "9222005492:AAGvUi3y26Ql52Gk7ti7g8_6WM9yiOr4MJo"

ADMIN_IDS = [
5695472914,
]
# ----------------------------------------

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# PostBot gibi taslakları ID ile saklayacağımız hafıza
posts_database = {}


class AnnouncementFlow(StatesGroup):
    waiting_for_media = State()
    waiting_for_buttons = State()


def clean_label(text: str) -> str:
    unwanted_chars = "⚡️⚡️🔗🎁🔥💎🟢🟩💚💖✨🚀👉📌 "
    cleaned = text.strip()
    for char in unwanted_chars:
        cleaned = cleaned.replace(char, "")
    return cleaned.strip() or text.strip()


def parse_buttons_with_entities(message: Message) -> list:
    text = message.text or ""
    entities = message.entities or []
    
    custom_emojis = [ent for ent in entities if ent.type == "custom_emoji"]
    lines = text.split("\n")
    parsed_matrix = []
    current_utf16_offset = 0

    for line in lines:
        if not line.strip():
            current_utf16_offset += len("\n".encode("utf-16-le")) // 2
            continue

        row_buttons = []
        in_bracket = False
        start_idx = 0
        
        for i, char in enumerate(line):
            if char == '[':
                in_bracket = True
                start_idx = i + 1
            elif char == ']' and in_bracket:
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
                if len(parts) >= 2:
                    raw_label = parts[0]
                    url = parts[-1]
                    
                    if found_emoji_id:
                        final_label = clean_label(raw_label)
                    else:
                        final_label = raw_label
                    
                    row_buttons.append({
                        "text": final_label,
                        "url": url,
                        "emoji_id": found_emoji_id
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
            keyboard_row.append(InlineKeyboardButton(**kwargs))
        inline_keyboard.append(keyboard_row)
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


# --- 1. ADIM: DUYURU BAŞLAT ---
@dp.message(Command("duyuru"), F.from_user.id.in_(ADMIN_IDS))
async def cmd_start(message: Message, state: FSMContext):
    await message.answer("📸 <b>1. Adım:</b> Görseli ve altındaki Premium metni gönderin:", parse_mode="HTML")
    await state.set_state(AnnouncementFlow.waiting_for_media)

# --- 2. ADIM: MEDYAYI AL ---
@dp.message(AnnouncementFlow.waiting_for_media, F.photo, F.from_user.id.in_(ADMIN_IDS))
async def process_media(message: Message, state: FSMContext):
    photo_file_id = message.photo[-1].file_id
    caption = message.caption or ""
    entities_raw = [ent.model_dump() for ent in message.caption_entities] if message.caption_entities else []

    await state.update_data(
        photo=photo_file_id,
        caption=caption,
        entities=entities_raw,
        source_chat_id=message.chat.id,
        source_msg_id=message.message_id
    )

    await message.answer(
        "🔘 <b>2. Adım:</b> Şimdi butonları düz metin olarak gönderin:\n\n"
        "<code>[⚡️ SİTEYE GİT | https://site.com]</code>\n"
        "<code>[💚 Bonus | https://link1.com][🔗 Giriş | https://link2.com]</code>",
        parse_mode="HTML"
    )
    await state.set_state(AnnouncementFlow.waiting_for_buttons)


# --- 3. ADIM: BUTONLARI AL & POSTBOT GİBİ ID ÜRET ---
@dp.message(AnnouncementFlow.waiting_for_buttons, F.from_user.id.in_(ADMIN_IDS))
async def process_buttons(message: Message, state: FSMContext):
    global posts_database
    parsed_buttons = parse_buttons_with_entities(message)
    
    if not parsed_buttons:
        await message.answer("❌ Buton algılanamadı. Lütfen düz metin formatında gönderin.", parse_mode="HTML")
        return

    data = await state.get_data()
    keyboard = build_keyboard(parsed_buttons)

    # PostBot gibi 6 haneli benzersiz taslak ID'si üretiyoruz
    post_id = str(uuid.uuid4())[:6]

    original_entities = [MessageEntity(**ent) for ent in data.get("entities", [])]

    posts_database[post_id] = {
        "photo": data["photo"],
        "caption": data["caption"],
        "caption_entities": original_entities,
        "reply_markup": keyboard
    }

    # Özel sohbette önizleme basıyoruz
    await message.answer("👁 <b>--- ÖNİZLEME ---</b>", parse_mode="HTML")
    await bot.copy_message(
        chat_id=message.chat.id,
        from_chat_id=data["source_chat_id"],
        message_id=data["source_msg_id"],
        reply_markup=keyboard
    )

    bot_info = await bot.get_me()
    guide = (
            f"Gonderi Hazirlandi! (Post ID: {post_id})\n\n"
            f"Kanala Gondermek Icin:\n"
            f"@{bot_info.username} {post_id}\n\n"
            f"Kanalin mesaj yazma yerine bunu yapistir ve acilan kutucuga dokun."
        )
    await message.answer(guide)
    await state.clear()


# --- INLINE QUERY (POSTBOT MANTIĞI) ---
@dp.inline_query()
async def inline_query_handler(query: InlineQuery):
    logging.info("INLINE QUERY GELDİ: from=%s text=%r", query.from_user.id, query.query)
    global posts_database
    query_text = query.query.strip()

    # Eğer belirli bir post_id girildiyse onu getir, yoksa en sonuncuyu getir
    post_data = posts_database.get(query_text)
    
    if not post_data and posts_database:
        # Kod yazılmadıysa en son oluşturulan postu al
        latest_id = list(posts_database.keys())[-1]
        post_data = posts_database[latest_id]

    if not post_data:
        return

    result = InlineQueryResultCachedPhoto(
        id=str(uuid.uuid4()),
        photo_file_id=post_data["photo"],
        title="📢 Gönderiyi Kanala Bas",
        description="Premium butonlu duyuruyu göndermek için tıklayın",
        caption=post_data["caption"],
        caption_entities=post_data["caption_entities"],
        reply_markup=post_data["reply_markup"]
    )

    await query.answer(
        results=[result],
        cache_time=1,
        is_personal=True
    )


async def main():
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())