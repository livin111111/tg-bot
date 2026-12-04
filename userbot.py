import asyncio
import sqlite3
import os
from datetime import datetime, timedelta
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import ChannelParticipantsAdmins
from telethon.errors import FloodWaitError
from github import Github

# --- НАСТРОЙКИ ---
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
SESSION_STR = os.getenv("SESSION_STR") or os.getenv("STRING_SESSION")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_REPO = os.getenv("GITHUB_REPO")

DAYS_FOR_TOP = 30
DB_FILE = "userbot_stats.db"

if not API_ID or not API_HASH or not SESSION_STR or not GITHUB_TOKEN or not GITHUB_REPO:
    print("ОШИБКА: Не хватает переменных окружения!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)

# --- GITHUB ---
g = Github(GITHUB_TOKEN)
repo = g.get_repo(GITHUB_REPO)

def download_db():
    try:
        contents = repo.get_contents(DB_FILE)
        with open(DB_FILE, "wb") as f:
            f.write(contents.decoded_content)
        print("База данных скачана с GitHub.")
    except Exception:
        print("База данных не найдена. Будет создана новая.")

def upload_db():
    try:
        with open(DB_FILE, "rb") as f:
            content = f.read()
        try:
            contents = repo.get_contents(DB_FILE)
            repo.update_file(contents.path, "Auto-update stats", content, contents.sha)
        except Exception:
            repo.create_file(DB_FILE, "Create stats db", content)
        print("База данных сохранена на GitHub.")
    except Exception as e:
        print(f"Ошибка загрузки базы: {e}")

# --- БАЗА ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS stats (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0, last_msg_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS joins (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, join_count INTEGER DEFAULT 0, last_join_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS chat_menu (user_id INTEGER, list_index INTEGER, chat_id INTEGER, PRIMARY KEY (user_id, list_index))""")
    # НОВАЯ ТАБЛИЦА: Запоминает, кого уже показывали в топе
    cur.execute("""CREATE TABLE IF NOT EXISTS top_history (chat_id INTEGER, user_id INTEGER, shown_date TEXT, PRIMARY KEY (chat_id, user_id))""")
    conn.commit()
    conn.close()

def add_message(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO stats (chat_id, user_id, username, first_name, msg_count, last_msg_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET msg_count = msg_count + 1, username = excluded.username, first_name = excluded.first_name, last_msg_date = excluded.last_msg_date""", (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()

def add_join(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO joins (chat_id, user_id, username, first_name, join_count, last_join_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET join_count = join_count + 1, username = excluded.username, first_name = excluded.first_name, last_join_date = excluded.last_join_date""", (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()

def get_all_chats():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    cur.execute("""SELECT DISTINCT chat_id FROM stats WHERE last_msg_date >= ? UNION SELECT DISTINCT chat_id FROM joins WHERE last_join_date >= ?""", (month_ago, month_ago))
    chats = [r[0] for r in cur.fetchall()]
    conn.close()
    return chats

def save_chat_menu(user_id, chats):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("DELETE FROM chat_menu WHERE user_id = ?", (user_id,))
    for idx, chat_id in enumerate(chats, start=1):
        cur.execute("INSERT INTO chat_menu (user_id, list_index, chat_id) VALUES (?, ?, ?)", (user_id, idx, chat_id))
    conn.commit()
    conn.close()

def get_chat_by_index(user_id, idx):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT chat_id FROM chat_menu WHERE user_id = ? AND list_index = ?", (user_id, idx))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None

def get_top_messages(chat_id, limit=25):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    
    # Берем список тех, кого уже показывали за последние 30 дней
    cur.execute("SELECT user_id FROM top_history WHERE chat_id = ? AND shown_date >= ?", (chat_id, month_ago))
    shown_users = set(row[0] for row in cur.fetchall())
    
    # Запрашиваем топ, исключая тех, кто уже был показан
    if shown_users:
        placeholders = ','.join('?' * len(shown_users))
        query = f"SELECT username, first_name, msg_count, user_id FROM stats WHERE chat_id = ? AND last_msg_date >= ? AND username IS NOT NULL AND username != '' AND user_id NOT IN ({placeholders}) ORDER BY msg_count DESC LIMIT ?"
        cur.execute(query, (chat_id, month_ago, *shown_users, limit))
    else:
        cur.execute("SELECT username, first_name, msg_count, user_id FROM stats WHERE chat_id = ? AND last_msg_date >= ? AND username IS NOT NULL AND username != '' ORDER BY msg_count DESC LIMIT ?", (chat_id, month_ago, limit))
    
    rows = cur.fetchall()
    
    # Запоминаем, кого мы только что показали
    for r in rows:
        cur.execute("INSERT OR REPLACE INTO top_history (chat_id, user_id, shown_date) VALUES (?, ?, ?)", (chat_id, r[3], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    
    conn.commit()
    conn.close()
    return rows

def get_top_joins(chat_id, limit=25):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    
    cur.execute("SELECT user_id FROM top_history WHERE chat_id = ? AND shown_date >= ?", (chat_id, month_ago))
    shown_users = set(row[0] for row in cur.fetchall())
    
    if shown_users:
        placeholders = ','.join('?' * len(shown_users))
        query = f"SELECT username, first_name, join_count, user_id FROM joins WHERE chat_id = ? AND last_join_date >= ? AND username IS NOT NULL AND username != '' AND user_id NOT IN ({placeholders}) ORDER BY join_count DESC LIMIT ?"
        cur.execute(query, (chat_id, month_ago, *shown_users, limit))
    else:
        cur.execute("SELECT username, first_name, join_count, user_id FROM joins WHERE chat_id = ? AND last_join_date >= ? AND username IS NOT NULL AND username != '' ORDER BY join_count DESC LIMIT ?", (chat_id, month_ago, limit))
    
    rows = cur.fetchall()
    
    for r in rows:
        cur.execute("INSERT OR REPLACE INTO top_history (chat_id, user_id, shown_date) VALUES (?, ?, ?)", (chat_id, r[3], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    
    conn.commit()
    conn.close()
    return rows

def format_pairs(rows):
    text = ""
    pair_num = 1
    seen = set()
    unique_rows = []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            unique_rows.append(r)
    for i in range(0, len(unique_rows), 2):
        u1 = unique_rows[i]
        n1 = f"@{u1[0]}"
        if i + 1 < len(unique_rows):
            u2 = unique_rows[i+1]
            n2 = f"@{u2[0]}"
            text += f"{pair_num}. {n1} - {n2}\n"
        else:
            text += f"{pair_num}. {n1}\n"
        pair_num += 1
    return text

async def is_admin(chat_id, user_id):
    try:
        async for admin in client.iter_participants(chat_id, filter=ChannelParticipantsAdmins):
            if admin.id == user_id:
                return True
        return False
    except FloodWaitError:
        return False 
    except Exception:
        return False 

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

@client.on(events.ChatAction)
async def chat_action_handler(event):
    if event.user_joined or event.user_added:
        user = await event.get_user()
        if user and not getattr(user, 'bot', False):
            if await is_admin(event.chat_id, user.id):
                return
            username = getattr(user, 'username', None)
            first_name = getattr(user, 'first_name', 'Без имени')
            add_join(event.chat_id, user.id, username, first_name)

@client.on(events.NewMessage(pattern=r'(?i)^\!стата$'))
async def stats_menu(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Ищу чаты...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return
        text = "📊 **Список чатов:**\n\n"
        for idx, chat_id in enumerate(chats, start=1):
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except:
                title = f"Чат ID: {chat_id}"
            text += f"{idx}. {title}\n"
        save_chat_menu(me.id, chats)
        text += "\nНапиши: `!стата номер`"
        await status_msg.edit(text)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+(\d+)$'))
async def stats_by_number(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    num = int(event.pattern_match.group(1))
    status_msg = await event.reply("⏳ Собираю...")
    try:
        chat_id = get_chat_by_index(me.id, num)
        if not chat_id:
            await status_msg.edit("❌ Неверный номер. Напиши `!стата` заново.")
            return

        msg_rows = get_top_messages(chat_id, limit=25)
        join_rows = get_top_joins(chat_id, limit=25)
        
        try:
            chat = await client.get_entity(chat_id)
            title = chat.title
        except:
            title = f"Чат ID: {chat_id}"
            
        text = f"📊 **Статистика: {title}**\n\n"
        if msg_rows:
            text += "🗣 **Топ по сообщениям:**\n" + format_pairs(msg_rows) + "\n"
        else:
            text += "🗣 Больше нет активных пользователей (или все уже показаны в этом месяце).\n\n"
        if join_rows:
            text += "🚪 **Топ по входам:**\n" + format_pairs(join_rows)
        else:
            text += "🚪 Больше нет активных входов.\n"
            
        await status_msg.edit(text, parse_mode='md')
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

async def main():
    download_db()
    init_db()
    print("Юзербот запускается...")
    await client.start()
    print("Юзербот успешно запущен! Ожидание событий...")
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
