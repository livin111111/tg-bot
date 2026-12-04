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

# Интервал авто-отчета (в секундах). 86400 = раз в сутки (24 часа)
AUTO_REPORT_INTERVAL = 86400 
# Сколько дней держать человека в статистике (30 = месяц)
DAYS_FOR_TOP = 30

if not API_ID or not API_HASH or not SESSION_STR:
    print("ОШИБКА: Не найдены API_ID, API_HASH или STRING_SESSION!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)

# Кэш админов (чтобы не спамить запросами)
admin_cache = {}
CACHE_TIMEOUT = 600 

# --- БАЗА ДАННЫХ ---
def init_db():
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    # Таблица для сообщений
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stats (
            chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0,
            last_msg_date TEXT DEFAULT '2000-01-01',
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    # Таблица для входов в чат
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

def get_top_messages(chat_id, limit=25):
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    cur.execute("""
        SELECT username, first_name, msg_count 
        FROM stats 
        WHERE chat_id = ? AND last_msg_date >= ? 
        ORDER BY msg_count DESC LIMIT ?
    """, (chat_id, month_ago, limit))
    rows = cur.fetchall()
    conn.close()
    return rows

def get_top_joins(chat_id, limit=25):
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    cur.execute("""
        SELECT username, first_name, join_count 
        FROM joins 
        WHERE chat_id = ? AND last_join_date >= ? 
        ORDER BY join_count DESC LIMIT ?
    """, (chat_id, month_ago, limit))
    rows = cur.fetchall()
    conn.close()
    return rows

# --- ФУНКЦИЯ ФОРМАТИРОВАНИЯ ПАР ---
def format_pairs(rows):
    text = ""
    pair_num = 1
    for i in range(0, len(rows), 2):
        u1 = rows[i]
        n1 = f"@{u1[0]}" if u1[0] else u1[1]
        if i + 1 < len(rows):
            u2 = rows[i+1]
            n2 = f"@{u2[0]}" if u2[0] else u2[1]
            text += f"{pair_num}. {n1} - {n2}\n"
        else:
            text += f"{pair_num}. {n1}\n"
        pair_num += 1
    return text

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
            # Исключаем админов из статистики входов
            if await is_admin(event.chat_id, user.id):
                return
            username = getattr(user, 'username', None)
            first_name = getattr(user, 'first_name', 'Без имени')
            add_join(event.chat_id, user.id, username, first_name)

# --- ОБРАБОТКА УДАЛЕННЫХ СООБЩЕНИЙ ---
@client.on(events.MessageDeleted)
async def deleted_handler(event):
    # Просто выводим в логи, что удаление поймано (статистика не сбрасывается)
    print(f"[LOG] Зафиксировано удаление сообщений в чате {event.chat_id}. Данные сохранены.")

# --- КОМАНДА .топ1 (ВХОДЫ) ---
@client.on(events.NewMessage(pattern=r'(?i)^\.топ1$'))
async def top1_command(event):
    print(f"[LOG] Получена команда .топ1 в чате {event.chat_id}")
    me = await client.get_me()
    if event.sender_id != me.id:
        return

    chat_id = event.chat_id
    join_rows = get_top_joins(chat_id, limit=25)
    
    if not join_rows:
        await event.reply("Пока нет данных о входах за последний месяц.")
        return
        
    text = "🚪 **Топ по входам в чат:**\n\n"
    text += format_pairs(join_rows)

    await client.send_message(me.id, text, parse_mode='md')
    await event.reply("✅ Статистика входов отправлена в Избранное!")

# --- КОМАНДА .топ2 (СООБЩЕНИЯ) ---
@client.on(events.NewMessage(pattern=r'(?i)^\.топ2$'))
async def top2_command(event):
    print(f"[LOG] Получена команда .топ2 в чате {event.chat_id}")
    me = await client.get_me()
    if event.sender_id != me.id:
        return

    chat_id = event.chat_id
    msg_rows = get_top_messages(chat_id, limit=25)
    
    if not msg_rows:
        await event.reply("Пока нет данных о сообщениях за последний месяц.")
        return
        
    text = "🗣 **Топ по сообщениям:**\n\n"
    text += format_pairs(msg_rows)

    await client.send_message(me.id, text, parse_mode='md')
    await event.reply("✅ Статистика сообщений отправлена в Избранное!")

# --- АВТОМАТИЧЕСКИЙ ОТЧЕТ ---
async def auto_report():
    while True:
        await asyncio.sleep(AUTO_REPORT_INTERVAL)
        print(f"[{datetime.now()}] Запуск авто-отчета...")
        
        conn = sqlite3.connect("userbot_stats.db")
        cur = conn.cursor()
        month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("SELECT DISTINCT chat_id FROM stats WHERE last_msg_date >= ?", (month_ago,))
        chats = [r[0] for r in cur.fetchall()]
        conn.close()
        
        if not chats:
            continue
            
        me = await client.get_me()
        summary = f"📊 **Автоматический отчет** ({datetime.now().strftime('%d.%m %H:%M')})\n\n"
        
        for chat_id in chats:
            try:
                chat = await client.get_entity(chat_id)
                chat_name = chat.title
            except:
                chat_name = f"Чат ID: {chat_id}"
                
            msg_rows = get_top_messages(chat_id, limit=10)
            join_rows = get_top_joins(chat_id, limit=10)
            
            if msg_rows or join_rows:
                summary += f"**{chat_name}:**\n"
                if msg_rows:
                    summary += "🗣 Активность:\n" + format_pairs(msg_rows) + "\n"
                if join_rows:
                    summary += "🚪 Входы:\n" + format_pairs(join_rows) + "\n"
        
        await client.send_message(me.id, summary, parse_mode='md')
        print(f"[{datetime.now()}] Отчет отправлен в Избранное.")

async def main():
    init_db()
    print("Юзербот запускается...")
    
    await client.start()
    
    print("Юзербот успешно запущен! Ожидание событий...")
    
    asyncio.create_task(auto_report())
    
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
