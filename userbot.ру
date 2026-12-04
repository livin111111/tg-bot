import asyncio
import sqlite3
import os
from telethon import TelegramClient, events

# --- НАСТРОЙКИ ---
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
PHONE_NUMBER = os.getenv("PHONE_NUMBER")
SESSION_NAME = "my_userbot_session"

if not API_ID or not API_HASH or not PHONE_NUMBER:
    print("ОШИБКА: Не найдены API_ID, API_HASH или PHONE_NUMBER в переменных!")
    exit(1)

client = TelegramClient(SESSION_NAME, int(API_ID), API_HASH)

# --- БАЗА ДАННЫХ ---
def init_db():
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stats (
            chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0,
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    conn.commit()
    conn.close()

def add_message(chat_id, user_id, username, first_name):
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO stats (chat_id, user_id, username, first_name, msg_count)
        VALUES (?, ?, ?, ?, 1)
        ON CONFLICT(chat_id, user_id) DO UPDATE SET
        msg_count = msg_count + 1, username = excluded.username, first_name = excluded.first_name
    """, (chat_id, user_id, username, first_name))
    conn.commit()
    conn.close()

def get_top(chat_id, limit=25):
    conn = sqlite3.connect("userbot_stats.db")
    cur = conn.cursor()
    cur.execute("SELECT username, first_name, msg_count FROM stats WHERE chat_id = ? ORDER BY msg_count DESC LIMIT ?", (chat_id, limit))
    rows = cur.fetchall()
    conn.close()
    return rows

# --- ОБРАБОТКА СООБЩЕНИЙ ---
@client.on(events.NewMessage)
async def handler(event):
    if event.is_private or event.out:
        return
    sender = await event.get_sender()
    if not hasattr(sender, 'id') or getattr(sender, 'bot', False):
        return
    username = getattr(sender, 'username', None)
    first_name = getattr(sender, 'first_name', 'Без имени')
    add_message(event.chat_id, sender.id, username, first_name)

# --- КОМАНДА .топ ---
@client.on(events.NewMessage(pattern=r'\.топ', outgoing=True))
async def top_command(event):
    rows = get_top(event.chat_id, limit=25)
    if not rows:
        await event.edit("Пока нет данных.")
        return
    text = "🏆 **Топ активных:**\n\n"
    pair_num = 1
    for i in range(0, len(rows), 2):
        user1 = rows[i]
        name1 = f"@{user1[0]}" if user1[0] else user1[1]
        if i + 1 < len(rows):
            user2 = rows[i+1]
            name2 = f"@{user2[0]}" if user2[0] else user2[1]
            text += f"{pair_num}. {name1} - {name2}\n"
        else:
            text += f"{pair_num}. {name1}\n"
        pair_num += 1
    await event.edit(text, parse_mode='md')

async def main():
    init_db()
    print("Юзербот запускается...")
    
    # Запуск с номером из переменной
    await client.start(phone=PHONE_NUMBER)
    
    print("Юзербот успешно запущен и слушает чаты!")
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
