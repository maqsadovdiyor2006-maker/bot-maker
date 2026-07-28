import asyncio
import logging
import os
import json
import ast
import sys
from datetime import datetime
from typing import Dict, Any, List, Optional

from aiogram import Bot, Dispatcher, F, html
from aiogram.types import (
    Message, ReplyKeyboardMarkup, KeyboardButton, 
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, 
    Document, FSInputFile
)
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.storage.memory import MemoryStorage

# ============================================================================
# ⚙️ GLOBAL SOZLAMALAR VA KONFIGURATSIYA
# ============================================================================
BOT_TOKEN = "8597412527:AAE-eGQ8maOyMI5WXOlCYHfZot7YgznG9EY"  # BotFather'dan olingan token
ADMIN_ID =8483353124                            # O'zingizning Telegram ID'ingiz

DATABASE_FILE = "system_database.json"
STORAGE_DIR = "stored_bot_codes"

os.makedirs(STORAGE_DIR, exist_ok=True)

# ============================================================================
# 📁 MA'LUMOTLAR BAZASI DRAYVERI (JSON ENGINE)
# ============================================================================
class DatabaseEngine:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._ensure_database()

    def _ensure_database(self):
        if not os.path.exists(self.db_path):
            initial_data = {
                "users": {},
                "bots": [],
                "tickets": [],
                "promocodes": {},
                "settings": {
                    "maintenance": False,
                    "max_free_bots": 3,
                    "max_vip_bots": 20
                },
                "stats": {
                    "total_uploads": 0,
                    "approved_bots": 0,
                    "rejected_bots": 0
                }
            }
            self.save(initial_data)

    def load(self) -> Dict[str, Any]:
        try:
            with open(self.db_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logging.error(f"Database load error: {e}")
            return {"users": {}, "bots": [], "tickets": [], "promocodes": {}, "settings": {}, "stats": {}}

    def save(self, data: Dict[str, Any]):
        try:
            with open(self.db_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
        except Exception as e:
            logging.error(f"Database save error: {e}")

db_engine = DatabaseEngine(DATABASE_FILE)

# ============================================================================
# 🔍 KOD ANALIZATORI VA SINTAKSIS TEKSHIRUVCHI (AST)
# ============================================================================
class CodeAnalyzer:
    @staticmethod
    def validate_syntax(file_path: str) -> tuple[bool, str]:
        """Python kodi sintaksisini ast orqali tekshiradi"""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
            ast.parse(content)
            return True, "Sintaksis to'g'ri."
        except SyntaxError as e:
            return False, f"Sintaktik xatolik (Qator {e.lineno}): {e.msg}"
        except Exception as e:
            return False, f"Faylni o'qishda xatolik: {str(e)}"

    @staticmethod
    def check_security_risks(file_path: str) -> List[str]:
        """Xavfli funksiyalar va modullarni aniqlaydi"""
        warnings = []
        dangerous_keywords = ["os.system", "subprocess.Popen", "shutil.rmtree", "eval(", "exec("]
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
            for idx, line in enumerate(lines, 1):
                for kw in dangerous_keywords:
                    if kw in line and not line.strip().startswith("#"):
                        warnings.append(f"Qator {idx}: `{kw}` buyrug'i topildi.")
        except Exception:
            pass
        return warnings

# ============================================================================
# 🚦 FSM (FINITE STATE MACHINE) HOLATLARI
# ============================================================================
class UserFlow(StatesGroup):
    waiting_for_code = State()
    waiting_for_ticket_text = State()
    waiting_for_promocode = State()

class AdminFlow(StatesGroup):
    waiting_for_description = State()
    waiting_for_rejection_reason = State()
    waiting_for_broadcast_content = State()
    waiting_for_user_search = State()
    waiting_for_promo_creation = State()
    waiting_for_ticket_reply = State()

# ============================================================================
# 🎛 KLAVIATURALAR VA TUGMALAR (REPLY & INLINE)
# ============================================================================
def build_user_main_keyboard(is_admin: bool = False) -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text="➕ Kod qo'shish (Yangi bot)")],
        [KeyboardButton(text="🗂 Mening botlarim"), KeyboardButton(text="👤 Profilim")],
        [KeyboardButton(text="📝 Tayyor Andoza Kodlar"), KeyboardButton(text="🎫 Qo'llab-quvvatlash")],
        [KeyboardButton(text="🎟 Promo-kod"), KeyboardButton(text="📜 Qoidalar va FAQ")]
    ]
    if is_admin:
        buttons.insert(0, [KeyboardButton(text="👨‍💻 Admin Panel")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def build_admin_main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📥 Kelgan Botlar"), KeyboardButton(text="📊 Statistika")],
            [KeyboardButton(text="👥 Foydalanuvchilar"), KeyboardButton(text="📢 Xabar Tarqatish")],
            [KeyboardButton(text="🎟 Promo Yaratish"), KeyboardButton(text="⚙️ Tizim Sozlamalari")],
            [KeyboardButton(text="💬 Chiptalar"), KeyboardButton(text="🔙 Asosiy Menyuga Qaytish")]
        ],
        resize_keyboard=True
    )

def build_bot_action_inline(bot_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Tasdiqlash va Ta'rif yozish", callback_callback=f"approve_bot:{bot_id}"),
                InlineKeyboardButton(text="❌ Rad etish", callback_data=f"reject_bot:{bot_id}")
            ],
            [
                InlineKeyboardButton(text="🔍 Kodni Ko'rib chiqish", callback_data=f"view_code:{bot_id}")
            ]
        ]
    )

def build_template_selector_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🤖 Echo Bot Template", callback_data="tpl:echo")],
            [InlineKeyboardButton(text="🛡 Moderator Bot Template", callback_data="tpl:moderator")],
            [InlineKeyboardButton(text="📩 Feedback Bot Template", callback_data="tpl:feedback")],
            [InlineKeyboardButton(text="📊 Quiz/Test Bot Template", callback_data="tpl:quiz")]
        ]
    )

# ============================================================================
# 🚀 BOT INIZIALIZATSIYASI
# ============================================================================
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# Vaqtinchalik sessiya xotirasi
session_cache: Dict[str, Any] = {}

# ============================================================================
# 🛠 YORDAMCHI FUNKSIYALAR
# ============================================================================
def register_or_update_user(user_id: int, full_name: str, username: Optional[str]):
    db = db_engine.load()
    uid_str = str(user_id)
    if uid_str not in db["users"]:
        db["users"][uid_str] = {
            "full_name": full_name,
            "username": username,
            "is_vip": False,
            "is_banned": False,
            "joined_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "bot_slots": db["settings"].get("max_free_bots", 3),
            "created_bots_count": 0
        }
    else:
        db["users"][uid_str]["full_name"] = full_name
        db["users"][uid_str]["username"] = username
    db_engine.save(db)

def is_user_banned(user_id: int) -> bool:
    db = db_engine.load()
    user = db["users"].get(str(user_id))
    return user.get("is_banned", False) if user else False

# ============================================================================
# 👤 FOYDALANUVCHI HANDLERLARI
# ============================================================================

@dp.message(Command("start"))
async def handle_start(message: Message, state: FSMContext):
    await state.clear()
    if is_user_banned(message.from_user.id):
        await message.answer("❌ Siz tizimdan bloklangansiz!")
        return

    register_or_update_user(
        message.from_user.id, 
        message.from_user.full_name, 
        message.from_user.username
    )
    
    is_admin = (message.from_user.id == ADMIN_ID)
    welcome_text = (
        f"Assalomu alaykum, {html.bold(message.from_user.full_name)}! 👋\n\n"
        f"<b>Telegram Bot Builder & Code Manager</b> platformasiga xush kelibsiz.\n\n"
        f"Bu yerda siz o'zingiz yaratgan Python bot kodingizni (`bot.py`) saqlashingiz, "
        f"sintaksisini tekshirtirishingiz va admin tasdig'idan o'tkazib bazaga joylashingiz mumkin.\n\n"
        f"👇 Kerakli bo'limni tanlang:"
    )
    await message.answer(welcome_text, reply_markup=build_user_main_keyboard(is_admin), parse_mode="HTML")

@dp.message(F.text == "👤 Profilim")
async def handle_profile(message: Message):
    if is_user_banned(message.from_user.id): return
    db = db_engine.load()
    user_data = db["users"].get(str(message.from_user.id), {})

    status_str = "⭐ VIP Foydalanuvchi" if user_data.get("is_vip") else "👤 Oddiy Foydalanuvchi"
    bots_count = user_data.get("created_bots_count", 0)
    slots = user_data.get("bot_slots", 3)
    joined_at = user_data.get("joined_at", "Noma'lum")

    profile_text = (
        f"👤 <b>Foydalanuvchi Profili:</b>\n\n"
        f"🆔 Telegram ID: <code>{message.from_user.id}</code>\n"
        f"👤 Ism: {html.bold(message.from_user.full_name)}\n"
        f"USERNAME: @{message.from_user.username or 'Mavjud emas'}\n"
        f"Mavqei: <b>{status_str}</b>\n"
        f"Qo'shilgan sana: <i>{joined_at}</i>\n"
        f"───────────────\n"
        f"🤖 Tasdiqlangan botlar: <b>{bots_count} / {slots} ta</b>\n"
    )
    await message.answer(profile_text, parse_mode="HTML")

@dp.message(F.text == "📜 Qoidalar va FAQ")
async def handle_rules(message: Message):
    rules_text = (
        "📜 <b>Tizimdan foydalanish qoidalari va ko'p beriladigan savollar:</b>\n\n"
        "<b>1. Kod topshirish tartibi:</b>\n"
        "• Fayl nomi qat'iyan <code>bot.py</code> bo'lishi kerak.\n"
        "• Fayl hajmi 10 MB dan oshmasligi lozim.\n"
        "• Kodda sintaktik xatolar bo'lmasligi shart.\n\n"
        "<b>2. Tekshirish va Saqlash jarayoni:</b>\n"
        "• Siz yuborgan kod avval AST analizatori orqali avtomatik tekshiriladi.\n"
        "• So'ngra adminga yuboriladi. Admin kodni ko'rib chiqib, ung'a ta'rif beradi va tasdiqlaydi.\n\n"
        "<b>3. Taqiqlangan holatlar:</b>\n"
        "• Zararli (malware), ma'lumot o'g'irlovchi yoki virusli kod yuborish taqiqlanadi.\n"
        "• Qoidani buzgandagilarga avtomatik ban beriladi."
    )
    await message.answer(rules_text, parse_mode="HTML")

@dp.message(F.text == "📝 Tayyor Andoza Kodlar")
async def handle_templates(message: Message):
    text = (
        "📝 <b>Tayyor Bot Andoza (Template) kodi yuklab olish:</b>\n\n"
        "Quyidagi tayyor bot andozalaridan birini tanlang. "
        "Ushbu kodlarni yuklab olib, o'zingizga moslab o'zgartirishingiz mumkin:"
    )
    await message.answer(text, reply_markup=build_template_selector_inline(), parse_mode="HTML")

@dp.callback_query(F.data.startswith("tpl:"))
async def process_template_download(callback: CallbackQuery):
    tpl_type = callback.data.split(":")[1]
    
    templates = {
        "echo": (
            "# --- ECHO BOT TEMPLATE ---\n"
            "import asyncio\nfrom aiogram import Bot, Dispatcher, F\nfrom aiogram.types import Message\n\n"
            "bot = Bot(token='YOUR_TOKEN')\ndp = Dispatcher()\n\n"
            "@dp.message(F.text)\nasync def echo(m: Message):\n    await m.answer(m.text)\n\n"
            "async def main():\n    await dp.start_polling(bot)\n\n"
            "if __name__ == '__main__':\n    asyncio.run(main())\n"
        ),
        "moderator": (
            "# --- MODERATOR BOT TEMPLATE ---\n"
            "import asyncio\nfrom aiogram import Bot, Dispatcher, F\nfrom aiogram.types import Message\n\n"
            "bot = Bot(token='YOUR_TOKEN')\ndp = Dispatcher()\nBAD_WORDS = ['badword1', 'badword2']\n\n"
            "@dp.message(F.text)\nasync def filter_msg(m: Message):\n"
            "    if any(w in m.text.lower() for w in BAD_WORDS):\n"
            "        await m.delete()\n"
            "        await m.answer('⚠️ Guruhda so'kinish taqiqlangan!')\n\n"
            "async def main():\n    await dp.start_polling(bot)\n\n"
            "if __name__ == '__main__':\n    asyncio.run(main())\n"
        ),
        "feedback": (
            "# --- FEEDBACK BOT TEMPLATE ---\n"
            "import asyncio\nfrom aiogram import Bot, Dispatcher, F\nfrom aiogram.types import Message\n\n"
            "bot = Bot(token='YOUR_TOKEN')\ndp = Dispatcher()\nADMIN = 123456789\n\n"
            "@dp.message()\nasync def forward_to_admin(m: Message):\n"
            "    await m.forward(ADMIN)\n"
            "    await m.answer('Rahmat! Xabaringiz adminga yetkazildi.')\n\n"
            "async def main():\n    await dp.start_polling(bot)\n\n"
            "if __name__ == '__main__':\n    asyncio.run(main())\n"
        ),
        "quiz": (
            "# --- QUIZ BOT TEMPLATE ---\n"
            "import asyncio\nfrom aiogram import Bot, Dispatcher, F\nfrom aiogram.types import Message\n\n"
            "bot = Bot(token='YOUR_TOKEN')\ndp = Dispatcher()\n\n"
            "@dp.message(F.text == '/quiz')\nasync def send_quiz(m: Message):\n"
            "    await m.answer_poll('Python qachon yaratilgan?', ['1991', '1995', '2000'], is_anonymous=False, correct_option_id=0, type='quiz')\n\n"
            "async def main():\n    await dp.start_polling(bot)\n\n"
            "if __name__ == '__main__':\n    asyncio.run(main())\n"
        )
    }

    code_content = templates.get(tpl_type, "# Empty Template")
    temp_filename = f"template_{tpl_type}.py"
    with open(temp_filename, "w", encoding="utf-8") as f:
        f.write(code_content)

    await callback.message.answer_document(
        FSInputFile(temp_filename), 
        caption=f"📂 <b>{tpl_type.upper()} Bot Andoza kodi</b>", 
        parse_mode="HTML"
    )
    os.remove(temp_filename)
    await callback.answer()

# ============================================================================
# 📤 KOD YUKLASH VA TEKSHIRISH TIZIMI (USER SIDE)
# ============================================================================

@dp.message(F.text == "➕ Kod qo'shish (Yangi bot)")
async def start_code_upload(message: Message, state: FSMContext):
    if is_user_banned(message.from_user.id): return
    
    db = db_engine.load()
    if db["settings"].get("maintenance", False) and message.from_user.id != ADMIN_ID:
        await message.answer("🚧 Tizimda texnik profilaktika ishlari olib borilmoqda. Birozdan so'ng urinib ko'ring.")
        return

    user_info = db["users"].get(str(message.from_user.id), {})
    current_bots = user_info.get("created_bots_count", 0)
    max_slots = user_info.get("bot_slots", 3)

    if current_bots >= max_slots:
        await message.answer(
            f"❌ Siz ajratilgan slot limitiga etdingiz ({current_bots}/{max_slots} ta).\n"
            f"Ko'proq bot qo'shish uchun promo-kod ishlatishingiz yoki VIP darajasini olishingiz kerak."
        )
        return

    text = (
        "🚀 <b>Yangi Bot Kodini topshirish:</b>\n\n"
        "Iltimos, kodingiz joylashgan faylni yuboring.\n"
        "⚠️ <b>Talablar:</b>\n"
        "1. Fayl nomi aniq <code>bot.py</code> bo'lishi shart!\n"
        "2. Faylni Telegram'ga <b>Document (Fayl)</b> ko'rinishida yuboring.\n\n"
        "Jarayonni bekor qilish uchun /cancel deb yozing."
    )
    await message.answer(text, parse_mode="HTML")
    await state.set_state(UserFlow.waiting_for_code)

@dp.message(Command("cancel"), StateFilter(UserFlow))
async def cancel_user_flow(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Jarayon bekor qilindi.", reply_markup=build_user_main_keyboard(message.from_user.id == ADMIN_ID))

@dp.message(StateFilter(UserFlow.waiting_for_code), F.document)
async def process_user_code_file(message: Message, state: FSMContext):
    doc: Document = message.document

    if doc.file_name != "bot.py":
        await message.answer(
            "❌ <b>Xatolik!</b> Fayl nomi <code>bot.py</code> bo'lishi shart.\n"
            "Iltimos, fayl nomini to'g'rilab qaytadan yuboring:",
            parse_mode="HTML"
        )
        return

    # Faylni vaqtincha saqlash
    temp_dir = f"temp_{message.from_user.id}"
    os.makedirs(temp_dir, exist_ok=True)
    temp_file_path = os.path.join(temp_dir, "bot.py")

    file_info = await bot.get_file(doc.file_id)
    await bot.download_file(file_info.file_path, temp_file_path)

    # 1. AST Sintaksis tekshiruvi
    is_valid_syntax, syntax_msg = CodeAnalyzer.validate_syntax(temp_file_path)
    if not is_valid_syntax:
        await message.answer(
            f"❌ <b>Kodingizda sintaktik xatolik aniqlandi!</b>\n\n"
            f"🔍 <i>Tahlil:</i> <code>{syntax_msg}</code>\n\n"
            f"Iltimos, kodingizni kompyuteringizda tekshirib, to'g'rilab qayta yuboring.",
            parse_mode="HTML"
        )
        os.remove(temp_file_path)
        os.rmdir(temp_dir)
        return

    # 2. Xavfsizlik xatarlarini tekshirish
    security_warnings = CodeAnalyzer.check_security_risks(temp_file_path)
    sec_text = ""
    if security_warnings:
        sec_text = "\n⚠️ <b>Ogohlantirish (Xavfsizlik xatarlari):</b>\n" + "\n".join(security_warnings)

    # Faylni doimiy saqlash papkasiga o'tkazish
    user_storage = os.path.join(STORAGE_DIR, str(message.from_user.id))
    os.makedirs(user_storage, exist_ok=True)
    bot_id = f"bot_{int(datetime.now().timestamp())}"
    final_file_path = os.path.join(user_storage, f"{bot_id}.py")
    
    os.rename(temp_file_path, final_file_path)
    os.rmdir(temp_dir)

    # Sessiyada vaqtincha saqlab turamiz
    session_cache[bot_id] = {
        "bot_id": bot_id,
        "owner_id": message.from_user.id,
        "owner_name": message.from_user.full_name,
        "file_path": final_file_path,
        "submitted_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    # Foydalanuvchiga xabar
    await message.answer(
        f"✅ <b>Kodingiz sintaktik tekshiruvdan muvaffaqiyatli o'tdi!</b>{sec_text}\n\n"
        f"📩 Fayl ko'rib chiqish va tasdiqlash uchun adminga yuborildi. "
        f"Admin javobini kutishingizni so'raymiz.",
        reply_markup=build_user_main_keyboard(message.from_user.id == ADMIN_ID),
        parse_mode="HTML"
    )
    await state.clear()

    # Adminga yuborish
    admin_notification = (
        f"🔔 <b>Yangi Bot Kodi Kelib Tushdi!</b>\n\n"
        f"👤 Yuboruvchi: {html.bold(message.from_user.full_name)} (@{message.from_user.username or 'yoq'})\n"
        f"🆔 ID: <code>{message.from_user.id}</code>\n"
        f"⏱ Vaqt: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"📂 Fayl: <code>bot.py</code>{sec_text}\n\n"
        f"👇 Amallardan birini tanlang:"
    )

    await bot.send_document(
        chat_id=ADMIN_ID,
        document=FSInputFile(final_file_path),
        caption=admin_notification,
        reply_markup=build_bot_action_inline(bot_id),
        parse_mode="HTML"
    )

@dp.message(F.text == "🗂 Mening botlarim")
async def handle_my_bots(message: Message):
    if is_user_banned(message.from_user.id): return
    db = db_engine.load()
    user_bots = [b for b in db["bots"] if b["owner_id"] == message.from_user.id]

    if not user_bots:
        await message.answer("🗂 Sizda hali tasdiqlangan botlar mavjud emas.")
        return

    text = f"🗂 <b>Sizning tasdiqlangan botlaringiz ({len(user_bots)} ta):</b>\n\n"
    for idx, b in enumerate(user_bots, 1):
        text += (
            f"<b>{idx}. {b['description']}</b>\n"
            f"🆔 Bot ID: <code>{b['bot_id']}</code>\n"
            f"📅 Saqlangan: <i>{b['approved_at']}</i>\n"
            f"───────────────\n"
        )
    await message.answer(text, parse_mode="HTML")

# ============================================================================
# 💬 CHIPTA (TICKET) VA PROMO-KOD TIZIMI
# ============================================================================

@dp.message(F.text == "🎫 Qo'llab-quvvatlash")
async def handle_support(message: Message, state: FSMContext):
    await message.answer(
        "💬 Admin bilan bog'lanish uchun murojaatingiz yoki savolingizni yozib yuboring:\n"
        "Bekor qilish uchun /cancel bosing."
    )
    await state.set_state(UserFlow.waiting_for_ticket_text)

@dp.message(StateFilter(UserFlow.waiting_for_ticket_text))
async def process_ticket(message: Message, state: FSMContext):
    ticket_id = f"tk_{int(datetime.now().timestamp())}"
    db = db_engine.load()
    
    ticket_data = {
        "ticket_id": ticket_id,
        "user_id": message.from_user.id,
        "user_name": message.from_user.full_name,
        "text": message.text,
        "status": "open",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }
    
    db["tickets"].append(ticket_data)
    db_engine.save(db)

    await message.answer("✅ Murojaatingiz adminga yetkazildi. Tez orada javob olasiz.")
    await state.clear()

    # Adminga yuborish
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(text="✍️ Javob berish", callback_data=f"reply_ticket:{ticket_id}")
        ]]
    )
    await bot.send_message(
        ADMIN_ID,
        f"🎫 <b>Yangi Murojaat (#{ticket_id}):</b>\n\n"
        f"👤 Kimdan: {message.from_user.full_name} (ID: <code>{message.from_user.id}</code>)\n"
        f"💬 Matn: {message.text}",
        reply_markup=keyboard,
        parse_mode="HTML"
    )

@dp.message(F.text == "🎟 Promo-kod")
async def handle_promocode(message: Message, state: FSMContext):
    await message.answer("🎟 Promo-kodni kiriting:")
    await state.set_state(UserFlow.waiting_for_promocode)

@dp.message(StateFilter(UserFlow.waiting_for_promocode))
async def process_promocode(message: Message, state: FSMContext):
    code = message.text.strip().upper()
    db = db_engine.load()

    if code in db["promocodes"]:
        promo = db["promocodes"][code]
        if promo["uses_left"] > 0:
            user_id_str = str(message.from_user.id)
            db["users"][user_id_str]["bot_slots"] += promo["bonus_slots"]
            if promo["give_vip"]:
                db["users"][user_id_str]["is_vip"] = True
            
            promo["uses_left"] -= 1
            db_engine.save(db)

            await message.answer(
                f"🎉 <b>Promo-kod muvaffaqiyatli aktivlashtirildi!</b>\n\n"
                f"➕ Qo'shimcha bot slotlari: +{promo['bonus_slots']}\n"
                f"⭐ VIP daraja: {'Aktivlashtirildi' if promo['give_vip'] else 'O''artirilmadi'}",
                parse_mode="HTML"
            )
        else:
            await message.answer("❌ Ushbu promo-kodning ishlatish limiti tugagan.")
    else:
        await message.answer("❌ Noto'g'ri promo-kod.")
    await state.clear()

# ============================================================================
# 👨‍💻 ADMIN PANEL HANDLERLARI (ADMIN ONLY)
# ============================================================================

@dp.message(F.text == "👨‍💻 Admin Panel")
@dp.message(Command("admin"))
async def handle_admin_panel(message: Message, state: FSMContext):
    await state.clear()
    if message.from_user.id != ADMIN_ID:
        await message.answer("⚠️ Kechirasiz, siz admin emassiz!")
        return

    await message.answer(
        "👨‍💻 <b>Boshqaruv Paneliga xush kelibsiz!</b>\n"
        "Quyidagi bo'limlardan birini tanlang:",
        reply_markup=build_admin_main_keyboard(),
        parse_mode="HTML"
    )

@dp.message(F.text == "🔙 Asosiy Menyuga Qaytish")
async def handle_back_to_main(message: Message, state: FSMContext):
    await handle_start(message, state)

@dp.message(F.text == "📊 Statistika")
async def handle_admin_stats(message: Message):
    if message.from_user.id != ADMIN_ID: return
    db = db_engine.load()

    total_users = len(db["users"])
    banned_users = sum(1 for u in db["users"].values() if u.get("is_banned"))
    vip_users = sum(1 for u in db["users"].values() if u.get("is_vip"))
    total_bots = len(db["bots"])
    open_tickets = sum(1 for t in db["tickets"] if t.get("status") == "open")

    stats_text = (
        f"📊 <b>Tizim Statistikasi:</b>\n\n"
        f"👥 Jami foydalanuvchilar: <b>{total_users} ta</b>\n"
        f"⭐ VIP a'zolar: <b>{vip_users} ta</b>\n"
        f"🚫 Bloklanganlar: <b>{banned_users} ta</b>\n"
        f"───────────────\n"
        f"🤖 Tasdiqlangan botlar: <b>{total_bots} ta</b>\n"
        f"💬 Ochiq murojaatlar: <b>{open_tickets} ta</b>\n"
    )
    await message.answer(stats_text, parse_mode="HTML")

# --- BOT TASDIQLASH VA TA'RIF YOZISH FLOW ---

@dp.callback_query(F.data.startswith("approve_bot:"))
async def start_bot_approval(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID: return
    bot_id = callback.data.split(":")[1]

    if bot_id not in session_cache:
        await callback.answer("❌ Ushbu bot sessiya keshidan topilmadi.", show_alert=True)
        return

    await state.update_data(current_bot_id=bot_id)
    await callback.message.answer(
        f"✍️ <b>Admin, bu qanday bot ekanligiga ta'rif yozing:</b>\n"
        f"<i>(Masalan: 'Abonentlar uchun Telegram Moderator Boti')</i>",
        parse_mode="HTML"
    )
    await state.set_state(AdminFlow.waiting_for_description)
    await callback.answer()

@dp.message(StateFilter(AdminFlow.waiting_for_description))
async def finalize_bot_approval(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    data = await state.get_data()
    bot_id = data.get("current_bot_id")

    bot_info = session_cache.get(bot_id)
    if not bot_info:
        await message.answer("❌ Xatolik yuz berdi. Bot ma'lumotlari yo'qolgan.")
        await state.clear()
        return

    description = message.text
    db = db_engine.load()

    approved_bot_entry = {
        "bot_id": bot_id,
        "owner_id": bot_info["owner_id"],
        "owner_name": bot_info["owner_name"],
        "file_path": bot_info["file_path"],
        "description": description,
        "approved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

    db["bots"].append(approved_bot_entry)
    
    # User stat
    uid_str = str(bot_info["owner_id"])
    if uid_str in db["users"]:
        db["users"][uid_str]["created_bots_count"] += 1

    db["stats"]["approved_bots"] += 1
    db_engine.save(db)

    await message.answer(f"✅ Bot ta'rifi bilan saqlandi: <b>{description}</b>", parse_mode="HTML")

    # Foydalanuvchini xabardor qilish
    try:
        user_msg = (
            f"🎉 <b>Ajoyib yangilik!</b>\n\n"
            f"Siz topshirgan kodingiz admin tomonidan tekshirildi va tasdiqlandi!\n\n"
            f"📌 <b>Bot ta'rifi:</b> {description}\n"
            f"🆔 <b>Bot ID:</b> <code>{bot_id}</code>\n\n"
            f"Kodingiz bazamizga xavfsiz joylashtirildi. 🚀"
        )
        await bot.send_message(bot_info["owner_id"], user_msg, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Failed to notify user: {e}")

    session_cache.pop(bot_id, None)
    await state.clear()

@dp.callback_query(F.data.startswith("reject_bot:"))
async def process_bot_rejection(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    bot_id = callback.data.split(":")[1]
    bot_info = session_cache.get(bot_id)

    if bot_info:
        try:
            os.remove(bot_info["file_path"])
        except Exception:
            pass
        
        try:
            await bot.send_message(
                bot_info["owner_id"], 
                "❌ Affsuski, siz topshirgan bot kodi admin tomonidan rad etildi."
            )
        except Exception:
            pass
            
        session_cache.pop(bot_id, None)

    await callback.message.edit_caption(caption="❌ Bot rad etildi va o'chirildi.")
    await callback.answer()

@dp.callback_query(F.data.startswith("view_code:"))
async def view_bot_code(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    bot_id = callback.data.split(":")[1]
    bot_info = session_cache.get(bot_id)

    if bot_info and os.path.exists(bot_info["file_path"]):
        with open(bot_info["file_path"], "r", encoding="utf-8") as f:
            code_text = f.read()
        
        if len(code_text) > 3000:
            code_text = code_text[:3000] + "\n... (kod juda uzun)"

        await callback.message.answer(f"📖 <b>Kod ko'rinishi:</b>\n\n<code>{html.quote(code_text)}</code>", parse_mode="HTML")
    else:
        await callback.answer("Fayl topilmadi.", show_alert=True)
    await callback.answer()

# --- CHIPTALARGA JAVOB BERISH ---

@dp.callback_query(F.data.startswith("reply_ticket:"))
async def start_ticket_reply(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID: return
    ticket_id = callback.data.split(":")[1]
    await state.update_data(reply_ticket_id=ticket_id)
    await callback.message.answer(f"✍️ Murojaat #{ticket_id} uchun javob matnini kiriting:")
    await state.set_state(AdminFlow.waiting_for_ticket_reply)
    await callback.answer()

@dp.message(StateFilter(AdminFlow.waiting_for_ticket_reply))
async def send_ticket_reply(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    data = await state.get_data()
    ticket_id = data.get("reply_ticket_id")

    db = db_engine.load()
    ticket = next((t for t in db["tickets"] if t["ticket_id"] == ticket_id), None)

    if ticket:
        ticket["status"] = "closed"
        db_engine.save(db)
        
        try:
            await bot.send_message(
                ticket["user_id"],
                f"💬 <b>Sizning murojaatingizga admin javobi:</b>\n\n{message.text}",
                parse_mode="HTML"
            )
            await message.answer("✅ Javob yuborildi va murojaat yopildi.")
        except Exception as e:
            await message.answer(f"❌ Javob yuborishda xatolik: {e}")
    else:
        await message.answer("❌ Murojaat topilmadi.")

    await state.clear()

# --- XABAR TARQATISH (BROADCAST) ---

@dp.message(F.text == "📢 Xabar Tarqatish")
async def start_broadcast(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await message.answer("📢 Barcha foydalanuvchilarga yuboriladigan xabarni kiriting (Matn, Rasm, va h.k.):\nBekor qilish uchun /cancel bosing.")
    await state.set_state(AdminFlow.waiting_for_broadcast_content)

@dp.message(StateFilter(AdminFlow.waiting_for_broadcast_content))
async def execute_broadcast(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    db = db_engine.load()
    users = db["users"].keys()

    count = 0
    await message.answer("🚀 Xabar tarqatish boshlandi...")

    for uid in users:
        try:
            await message.copy_to(chat_id=int(uid))
            count += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass

    await message.answer(f"✅ Xabar muvaffaqiyatli {count} ta foydalanuvchiga yetkazildi!")
    await state.clear()

# --- PROMO-KOD YARATISH ---

@dp.message(F.text == "🎟 Promo Yaratish")
async def create_promo_start(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    await message.answer("Promo-kod parametrlarini kiriting:\nFormati: <code>KOD SLOT_SONI MAX_FOYDALANISH VIP(1/0)</code>\nMisol: <code>VIPBOT 5 10 1</code>", parse_mode="HTML")
    await state.set_state(AdminFlow.waiting_for_promo_creation)

@dp.message(StateFilter(AdminFlow.waiting_for_promo_creation))
async def process_promo_creation(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    try:
        parts = message.text.split()
        code = parts[0].upper()
        bonus_slots = int(parts[1])
        uses_left = int(parts[2])
        give_vip = bool(int(parts[3]))

        db = db_engine.load()
        db["promocodes"][code] = {
            "bonus_slots": bonus_slots,
            "uses_left": uses_left,
            "give_vip": give_vip
        }
        db_engine.save(db)

        await message.answer(f"✅ Promo-kod yaratildi: <b>{code}</b>", parse_mode="HTML")
    except Exception as e:
        await message.answer(f"❌ Noto'g'ri format. Xatolik: {e}")
    await state.clear()

# --- TIZIM SOZLAMALARI ---

@dp.message(F.text == "⚙️ Tizim Sozlamalari")
async def handle_system_settings(message: Message):
    if message.from_user.id != ADMIN_ID: return
    db = db_engine.load()
    m_state = db["settings"].get("maintenance", False)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text=f"Texnik rejim: {'ON 🟢' if m_state else 'OFF 🔴'}", 
                callback_data="toggle_maintenance"
            )
        ]]
    )
    await message.answer("⚙️ <b>Tizim Sozlamalari:</b>", reply_markup=keyboard, parse_mode="HTML")

@dp.callback_query(F.data == "toggle_maintenance")
async def toggle_maintenance(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID: return
    db = db_engine.load()
    current = db["settings"].get("maintenance", False)
    db["settings"]["maintenance"] = not current
    db_engine.save(db)

    await callback.message.edit_text(
        f"⚙️ Tizim Sozlamalari:\nTexnik rejim o'zgartirildi: <b>{'ON 🟢' if not current else 'OFF 🔴'}</b>",
        parse_mode="HTML"
    )
    await callback.answer()

# ============================================================================
# 🏁 PROGRAMMANI ISHGA TUSHIRISH (ENTRY POINT)
# ============================================================================

async def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
    )
    print("==================================================")
    print("🚀 Telegram Bot Builder & Code Manager ishga tushdi!")
    print("==================================================")
    
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Bot to'xtatildi.")