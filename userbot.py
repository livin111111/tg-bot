import asyncio
import sqlite3
import os
from datetime import datetime, timedelta
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import ChannelParticipantsAdmins

# --- НАСТРОЙКИ ---
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
SESSION_STR = os.getenv("STRING_SESSION")

AUTO_REPORT_INTERVAL = 86400 
DAYS_FOR_TOP = 30

if not API_ID or not API_HASH or not SESSION_STR:
    print("ОШИБКА: Не найдены API_ID, API_HASH или STRING_SESSION!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)

# Кэш админов
admin_cache = {}
CACHE_TIMEOUT = 600 

# --- БАЗА ДАННЫХ ---
def init_db():
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stats (
            chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0,
            last_msg_date TEXT DEFAULT '2000-01-01',
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS joins (
            chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, 
            join_count INTEGER DEFAULT 0, last_join_date TEXT DEFAULT '2000-01-01',
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    conn.commit()
    conn.close()

def add_message(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO stats (chat_id, user_id, username, first_name, msg_count, last_msg_date)
        VALUES (?, ?, ?, ?, 1, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
        msg_count = msg_count + 1, 
        username = excluded.username, 
        first_name = excluded.first_name,
        last_msg_date = excluded.last_msg_date
    """, (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()

def add_join(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO joins (chat_id, user_id, username, first_name, join_count, last_join_date)
        VALUES (?, ?, ?, ?, 1, ?)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
        join_count = join_count + 1, 
        username = excluded.username, 
        first_name = excluded.first_name,
        last_join_date = excluded.last_join_date
    """, (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()

# ... (функции get_top_messages, get_top_joins, format_pairs остаются без изменений) ...
# Я опущу их для краткости, они точно такие же, как в прошлом коде.

# --- ПРОВЕРКА НА АДМИНА ---
async def is_admin(chat_id, user_id):
    now = datetime.now().timestamp()
    if chat_id in admin_cache and (now - admin_cache[chat_id]['time']) < CACHE_TIMEOUT:
        return user_id in admin_cache[chat_id]['admins']
    
    try:
        admins = []
        async for user in client.iter_participants(chat_id, filter=ChannelParticipantsAdmins):
            admins.append(user.id)
        admin_cache[chat_id] = {'admins': admins, 'time': now}
        return user_id in admins
    except Exception:
        return False 

# --- ОБРАБОТКА СООБЩЕНИЙ ---
@client.on(events.NewMessage)
async def handler(event):
    if event.is_private or event.out:
        return
    
    sender = await event.get_sender()
    if not hasattr(sender, 'id') or getattr(sender, 'bot', False):
        return
    
    if await is_admin(event.chat_id, sender.id):
        return
        
    username = getattr(sender, 'username', None)
    first_name = getattr(sender, 'first_name', 'Без имени')
    add_message(event.chat_id, sender.id, username, first_name)

# --- ОБРАБОТКА ВХОДОВ В ЧАТ ---
@client.on(events.ChatAction)
async def chat_action_handler(event):
    if event.user_joined or event.user_added:
        user = await event.get_user()
        if user and not getattr(user, 'bot', False):
            username = getattr(user, 'username', None)
            first_name = getattr(user, 'first_name', 'Без имени')
            add_join(event.chat_id, user.id, username, first_name)

# --- ОБРАБОТКА УДАЛЕННЫХ СООБЩЕНИЙ (ДЛЯ ЛОГОВ) ---
@client.on(events.MessageDeleted)
async def deleted_handler(event):
    # Юзербот не удаляет статистику при удалении сообщения.
    # Эта функция нужна только чтобы вывести в логи, что удаление поймано.
    print(f"[LOG] Зафиксировано удаление сообщений в чате {event.chat_id}. Статистика сохранена.")

# --- УЛУЧШЕННАЯ КОМАНДА .топ ---
@client.on(events.NewMessage(pattern=r'(?i)^\.топ$'))
async def top_command(event):
    print(f"[LOG] Получена команда .топ в чате {event.chat_id} от {event.sender_id}")
    
    me = await client.get_me()
    if event.sender_id != me.id:
        return

    chat_id = event.chat_id
    msg_rows = get_top_messages(chat_id, limit=25)
    join_rows = get_top_joins(chat_id, limit=25)
    
    if not msg_rows and not join_rows:
        await event.reply("Пока нет данных за последний месяц.")
        return
        
    text = "📊 **Статистика чата**\n\n"
    
    if msg_rows:
        text += "🗣 **Топ по сообщениям:**\n"
        text += format_pairs(msg_rows)
        text += "\n"
        
    if join_rows:
        text += "🚪 **Топ по входам:**\n"
        text += format_pairs(join_rows)

    await client.send_message(me.id, text, parse_mode='md')
    await event.reply("✅ Статистика отправлена в Избранное!")

# ... (auto_report и main остаются без изменений) ...
