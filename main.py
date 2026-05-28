import asyncio
import logging
import re
import sqlite3
import sys  # <-- Добавили системный импорт для Windows
from datetime import datetime
from typing import List, Dict, Any

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ==========================================
# НАСТРОЙКИ КОНФИГУРАЦИИ (Данные из скриншотов)
# ==========================================
BOT_TOKEN = "8801932272:AAFQBRSHvpAqqV-gk677UDPhzosnMD2eIxI"
ADMIN_CHAT_ID = 868157185  

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()

# ==========================================
# ИНИЦИАЛИЗАЦИЯ БАЗЫ ДАННЫХ (SQLite)
# ==========================================
def init_db():
    conn = sqlite3.connect("trademark_bot.db")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            user_tag TEXT
        )
    """)
    conn.commit()
    conn.close()

def save_user_tag(user_id: int, username: str, first_name: str, tag: str):
    conn = sqlite3.connect("trademark_bot.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO users (user_id, username, first_name, user_tag)
        VALUES (?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username,
            first_name=excluded.first_name,
            user_tag=excluded.user_tag
    """, (user_id, username, first_name, tag))
    conn.commit()
    conn.close()

def get_user_tag(user_id: int) -> str:
    conn = sqlite3.connect("trademark_bot.db")
    cursor = conn.cursor()
    cursor.execute("SELECT user_tag FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else "other"

# ==========================================
# FSM (МАШИНА СОСТОЯНИЙ)
# ==========================================
class BotStates(StatesGroup):
    waiting_for_role = State()
    waiting_for_mktu = State()
    waiting_for_custom_mktu = State()
    waiting_for_names = State()
    checking_process = State()

# ==========================================
# ИМИТАЦИЯ ПОИСКОВОГО API (ЗАГЛУШКА)
# ==========================================
def normalize_name(name: str) -> str:
    text = name.lower()
    text = text.replace("ё", "е")
    text = re.sub(r"[-'\"`«»\s]", "", text)
    return text

def mock_api_search(name: str, mktu_class: str) -> Dict[str, Any]:
    norm = normalize_name(name)
    if len(norm) % 2 == 0:
        return {
            "exact_found": True,
            "classes": f"{mktu_class}, 35",
            "link": f"https://wipo.int/branddb/ru/?q={name}"
        }
    else:
        return {
            "exact_found": False,
            "similars": [
                {"name": f"{name.upper()}A", "classes": f"{mktu_class}, 35", "link": "https://example.com/1"},
                {"name": f"{name.upper()}IA", "classes": mktu_class, "link": "https://example.com/2"}
            ]
        }

# ==========================================
# ХЕНДЛЕРЫ И ЛОГИКА ВЗАИМОДЕЙСТВИЯ
# ==========================================

@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="Дизайнер", callback_data="tag_designer"))
    builder.add(InlineKeyboardButton(text="Неймер", callback_data="tag_namer"))
    builder.add(InlineKeyboardButton(text="Предприниматель", callback_data="tag_business_owner"))
    builder.add(InlineKeyboardButton(text="Другое", callback_data="tag_other"))
    builder.adjust(1)
    
    await message.answer(
        "👋 Привет! Кто вы? Выберите вариант, чтобы мы настроили бот под ваши задачи:",
        reply_markup=builder.as_markup()
    )
    await state.set_state(BotStates.waiting_for_role)

@router.callback_query(F.data.startswith("tag_"), BotStates.waiting_for_role)
async def process_role_tag(callback: CallbackQuery, state: FSMContext):
    tag = callback.data.split("_")[1]
    save_user_tag(
        user_id=callback.from_user.id,
        username=callback.from_user.username or "нет",
        first_name=callback.from_user.first_name,
        tag=tag
    )
    await callback.answer()
    await show_mktu_selection(callback.message, state)

async def show_mktu_selection(message: Message, state: FSMContext):
    builder = InlineKeyboardBuilder()
    popular_classes = [
        ("25 — одежда, обувь", "mktu_25"),
        ("35 — продажи, реклама", "mktu_35"),
        ("30 — еда, кофе", "mktu_30"),
        ("43 — кафе, рестораны", "mktu_43"),
        ("09 — приложения, софт", "mktu_09"),
        ("41 — обучение, курсы", "mktu_41"),
        ("42 — IT, разработка", "mktu_42"),
    ]
    for text, data in popular_classes:
        builder.add(InlineKeyboardButton(text=text, callback_data=data))
    
    builder.add(InlineKeyboardButton(text="⌨️ Ввести номер вручную", callback_data="mktu_manual"))
    builder.adjust(1)
    
    await message.answer("🎯 Выберите **один основной класс МКТУ**:", reply_markup=builder.as_markup(), parse_mode="Markdown")
    await state.set_state(BotStates.waiting_for_mktu)

@router.callback_query(F.data.startswith("mktu_"), BotStates.waiting_for_mktu)
async def process_mktu_selection(callback: CallbackQuery, state: FSMContext):
    choice = callback.data.split("_")[1]
    if choice == "manual":
        await callback.message.answer("Введите номер класса МКТУ вручную (число от 1 до 45):")
        await state.set_state(BotStates.waiting_for_custom_mktu)
    else:
        await state.update_data(chosen_mktu=choice)
        await ask_for_names(callback.message)
    await callback.answer()

@router.message(BotStates.waiting_for_custom_mktu)
async def process_custom_mktu(message: Message, state: FSMContext):
    text = message.text.strip()
    if text.isdigit() and 1 <= int(text) <= 45:
        await state.update_data(chosen_mktu=text)
        await ask_for_names(message)
    else:
        await message.answer("❌ Введите число от 1 до 45.")

async def ask_for_names(message: Message, state: FSMContext = None):
    if state:
        await state.set_state(BotStates.waiting_for_names)
    await message.answer(
        "📝 **Отправьте до 20 названий одним сообщением.**\nКаждое название — с новой строки.",
        parse_mode="Markdown"
    )

@router.message(BotStates.waiting_for_names)
async def process_names_input(message: Message, state: FSMContext):
    text = message.text
    lines = text.split("\n")
    cleaned_names = [line.strip() for line in lines if line.strip()]
            
    if not cleaned_names:
        await message.answer("Я не нашёл названий. Попробуйте ещё раз.")
        return

    final_names = cleaned_names[:20]
    data = await state.get_data()
    mktu = data.get("chosen_mktu")
    
    await state.update_data(names_to_check=final_names)
    
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="🚀 Запустить базовую проверку", callback_data="start_search_action"))
    
    await message.answer(
        f"📋 Найдено {len(final_names)} названий.\nКласс МКТУ: **{mktu}**.\nЗапустить проверку?",
        reply_markup=builder.as_markup(),
        parse_mode="Markdown"
    )

@router.callback_query(F.data == "start_search_action")
async def execute_search(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    data = await state.get_data()
    names = data.get("names_to_check", [])
    mktu = data.get("chosen_mktu")
    
    await callback.message.edit_text("⏳ Выполняю автоматический поиск по базам...")
    
    results_list = []
    total_exacts = 0
    
    for name in names:
        api_res = mock_api_search(name, mktu)
        if api_res["exact_found"]:
            total_exacts += 1
            block = f"<b>{name.upper()}</b>\n❌ Найден тождественный знак\nКлассы: {api_res['classes']}\n"
            results_list.append({"name": name, "text": block})
        else:
            similars_text = ""
            for idx, sim in enumerate(api_res["similars"], 1):
                similars_text += f"{idx}. {sim['name']} — классы {sim['classes']}\n"
            block = f"<b>{name.upper()}</b>\nТождественный знак не найден\nПохожие:\n{similars_text}"
            results_list.append({"name": name, "text": block})
            
    await state.update_data(last_results=results_list, total_exacts=total_exacts)
    
    final_message = f"📋 <b>Проверка завершена. Класс МКТУ: {mktu}</b>\n\n"
    for r in results_list:
        final_message += r["text"] + "\n"
        
    builder = InlineKeyboardBuilder()
    builder.add(InlineKeyboardButton(text="🟢 Отправить юристу на проверку", callback_data="send_to_lawyer"))
    builder.adjust(1)
    
    await callback.message.delete()
    await callback.message.answer(final_message, reply_markup=builder.as_markup(), parse_mode="HTML", disable_web_page_preview=True)
    await send_admin_report(callback.from_user, mktu, names, results_list, total_exacts, pressed_button=False)

@router.callback_query(F.data == "send_to_lawyer")
async def process_send_to_lawyer(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await send_admin_report(callback.from_user, data.get("chosen_mktu"), data.get("names_to_check", []), data.get("last_results", []), data.get("total_exacts", 0), pressed_button=True)
    await callback.answer("✅ Отправлено юристу!")
    await callback.message.answer("🎉 Спасибо! Данные переданы юристу, скоро свяжемся.")

async def send_admin_report(user, mktu, names, results_list, total_exacts, pressed_button: bool):
    tag = get_user_tag(user.id)
    status_str = "🟢 ДА" if pressed_button else "⚪ НЕТ (авто-лог)"
    
    admin_msg = (
        f"🔔 <b>Новый лид!</b>\nКлик по кнопке: {status_str}\n\n"
        f"<b>Клиент:</b> {user.first_name} | ID: <code>{user.id}</code> | @{user.username or 'нет'} | Тег: {tag}\n"
        f"МКТУ: {mktu} | Всего имен: {len(names)} | Тождеств: {total_exacts}\n\n"
        f"<b>Лог проверки:</b>\n"
    )
    for r in results_list:
        admin_msg += f"- {r['text']}\n"
        
    try:
        await bot.send_message(chat_id=ADMIN_CHAT_ID, text=admin_msg[:4000], parse_mode="HTML", disable_web_page_preview=True)
    except Exception as e:
        logging.error(f"Ошибка админ-лога: {e}")

# ==========================================
# МОДИФИЦИРОВАННАЯ ТОЧКА ВХОДА С ЗАПЛАТКАМИ
# ==========================================
async def main():
    init_db()
    dp.include_router(router)
    print("Бот успешно запущен и готов к работе!")
    
    # ЗАПЛАТКА №1: Бесконечный цикл автоматического переподключения при сбое интернета
    while True:
        try:
            await dp.start_polling(bot)
        except Exception as e:
            logging.error(f"Сетевой сбой: {e}. Повтор через 5 секунд...")
            await asyncio.sleep(5)

if __name__ == "__main__":
    # ЗАПЛАТКА №2: Переключаем движок asyncio на стабильный режим Selector для Windows
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        
    asyncio.run(main())