import asyncio
import sqlite3
import os
import time
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command, ChatMemberUpdatedFilter, IS_NOT_MEMBER, IS_MEMBER
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# --- НАСТРОЙКИ ---
BOT_TOKEN = os.getenv("BOT_TOKEN", "ТВОЙ_ТОКЕН_ЗДЕСЬ")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

# --- СОСТОЯНИЯ ---
class ListStates(StatesGroup):
    waiting_for_count = State()

# --- БАЗА ДАННЫХ ---
def init_db():
    conn = sqlite3.connect("activity.db")
    cur = conn.cursor()
    # Общая таблица пользователей
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            chat_id INTEGER,
            user_id INTEGER,
            username TEXT,
            first_name TEXT,
            msg_count INTEGER DEFAULT 0,
            join_count INTEGER DEFAULT 0,
            hello_count INTEGER DEFAULT 0,
            last_used INTEGER DEFAULT 0,
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    conn.commit()
    conn.close()

def update_user(chat_id, user_id, username, first_name, action):
    conn = sqlite3.connect("activity.db")
    cur = conn.cursor()
    
    # Проверяем, есть ли пользователь
    cur.execute("SELECT user_id FROM users WHERE chat_id = ? AND user_id = ?", (chat_id, user_id))
    if not cur.fetchone():
        cur.execute("INSERT INTO users (chat_id, user_id, username, first_name) VALUES (?, ?, ?, ?)", 
                    (chat_id, user_id, username, first_name))
    
    if action == "msg":
        cur.execute("UPDATE users SET msg_count = msg_count + 1, username = ?, first_name = ? WHERE chat_id = ? AND user_id = ?", 
                    (username, first_name, chat_id, user_id))
    elif action == "join":
        cur.execute("UPDATE users SET join_count = join_count + 1, username = ?, first_name = ? WHERE chat_id = ? AND user_id = ?", 
                    (username, first_name, chat_id, user_id))
    elif action == "hello":
        cur.execute("UPDATE users SET hello_count = hello_count + 1, username = ?, first_name = ? WHERE chat_id = ? AND user_id = ?", 
                    (username, first_name, chat_id, user_id))
    
    conn.commit()
    conn.close()

def get_list_for_issue(chat_id, list_type, limit):
    conn = sqlite3.connect("activity.db")
    cur = conn.cursor()
    
    # Берем тех, кого не выдавали последние 30 дней (30 * 24 * 60 * 60 = 2592000 секунд)
    month_ago = int(time.time()) - 2592000
    
    order_by = "msg_count DESC"
    where_clause = "msg_count > 0"
    
    if list_type == "joins":
        order_by = "join_count DESC"
        where_clause = "join_count > 0"
    elif list_type == "hello":
        order_by = "hello_count DESC"
        where_clause = "hello_count > 0"
        
    cur.execute(f"""
        SELECT user_id, username, first_name FROM users 
        WHERE chat_id = ? AND {where_clause} AND last_used < ?
        ORDER BY {order_by} LIMIT ?
    """, (chat_id, month_ago, limit))
    
    rows = cur.fetchall()
    
    # Помечаем их как выданных (обновляем время)
    current_time = int(time.time())
    for row in rows:
        cur.execute("UPDATE users SET last_used = ? WHERE chat_id = ? AND user_id = ?", 
                    (current_time, chat_id, row[0]))
    
    conn.commit()
    conn.close()
    return rows

# --- КЛАВИАТУРЫ ---
def main_menu():
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Активные", callback_data="list_msgs")],
        [InlineKeyboardButton(text="🚪 Зашедшие", callback_data="list_joins")],
        [InlineKeyboardButton(text="👋 Написали Привет", callback_data="list_hello")]
    ])
    return kb

def count_menu(list_type):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="25 человек", callback_data=f"count_25_{list_type}")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_main")]
    ])
    return kb

# --- ФОРМАТИРОВАНИЕ (2 в ряд) ---
def format_pairs(rows):
    if not rows:
        return "Нет новых пользователей для этого списка (или все уже выдавались за последний месяц)."
    
    text = ""
    pair_num = 1
    for i in range(0, len(rows), 2):
        user1 = rows[i]
        name1 = f"@{user1[1]}" if user1[1] else user1[2]
        
        if i + 1 < len(rows):
            user2 = rows[i+1]
            name2 = f"@{user2[1]}" if user2[1] else user2[2]
            text += f"{pair_num}. {name1} - {name2}\n"
        else:
            text += f"{pair_num}. {name1}\n"
        pair_num += 1
    return text

# --- ХЕНДЛЕРЫ ---
@dp.message(Command("start"))
async def start(message: Message):
    await message.answer("Привет! Выбери, какой список ты хочешь получить:", reply_markup=main_menu())

@dp.message(Command("menu"))
async def menu_cmd(message: Message):
    await message.answer("Главное меню:", reply_markup=main_menu())

@dp.callback_query(F.data.startswith("list_"))
async def cb_list_type(callback: CallbackQuery, state: FSMContext):
    list_type = callback.data.split("_")[1]
    await state.update_data(list_type=list_type)
    
    text = "На сколько человек нужен список? Напиши число или нажми кнопку:"
    await callback.message.edit_text(text, reply_markup=count_menu(list_type))
    await state.set_state(ListStates.waiting_for_count)
    await callback.answer()

@dp.callback_query(F.data.startswith("count_25_"))
async def cb_count_25(callback: CallbackQuery, state: FSMContext):
    list_type = callback.data.split("_")[2]
    await state.clear()
    await send_list(callback.message, callback.from_user.id, list_type, 25)

@dp.message(ListStates.waiting_for_count)
async def process_count(message: Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Пожалуйста, напиши число (например, 23).")
        return
        
    count = int(message.text)
    if count > 100: count = 100
        
    data = await state.get_data()
    list_type = data.get("list_type", "msgs")
    await state.clear()
    
    await send_list(message, message.from_user.id, list_type, count)

async def send_list(message: Message, user_id: int, list_type: str, count: int):
    rows = get_list_for_issue(message.chat.id, list_type, count)
    
    titles = {
        "msgs": "📊 **Список активных:**\n\n",
        "joins": "🚪 **Список зашедших:**\n\n",
        "hello": "👋 **Список написавших 'всем привет':**\n\n"
    }
    
    text = titles.get(list_type, "Список:\n\n") + format_pairs(rows)
    await message.answer(text, parse_mode="Markdown", reply_markup=main_menu())

@dp.callback_query(F.data == "back_main")
async def cb_back(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Главное меню:", reply_markup=main_menu())

# Счетчик входов
@dp.chat_member(ChatMemberUpdatedFilter(member_status_changed=IS_NOT_MEMBER >> IS_MEMBER))
async def on_user_join(event):
    user = event.new_chat_member.user
    if user.is_bot: return
    update_user(event.chat.id, user.id, user.username, user.first_name, "join")

# Счетчик сообщений и приветствий
@dp.message(F.text)
async def track_message(message: Message):
    if message.text.startswith("/") or message.chat.type == "private": return
    if await is_admin(message.chat.id, message.from_user.id): return
    
    user = message.from_user
    text_lower = message.text.lower().strip()
    
    # Проверяем на "всем привет" (игнорируем регистр и знаки препинания по краям)
    if "всем привет" in text_lower:
        update_user(message.chat.id, user.id, user.username, user.first_name, "hello")
    else:
        update_user(message.chat.id, user.id, user.username, user.first_name, "msg")

async def is_admin(chat_id, user_id):
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False

async def main():
    init_db()
    print("Бот запущен.")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
