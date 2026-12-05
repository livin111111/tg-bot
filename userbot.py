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
CACHE_TIMEOUT = 3600

if not API_ID or not API_HASH or not SESSION_STR or not GITHUB_TOKEN or not GITHUB_REPO:
    print("ОШИБКА: Не хватает переменных окружения!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)

# Кэш админов
admin_cache = {}

# --- GITHUB ---
g = Github(GITHUB_TOKEN)
repo = g.get_repo(GITHUB_REPO)

def download_db():
    try:
        contents = repo.get_contents(DB_FILE)
        with open(DB_FILE, "wb") as f:
            f.write(contents.decoded_content)
    except Exception:
        pass

def upload_db():
    try:
        with open(DB_FILE, "rb") as f:
            content = f.read()
        try:
            contents = repo.get_contents(DB_FILE)
            repo.update_file(contents.path, "Auto-update stats", content, contents.sha)
        except Exception:
            repo.create_file(DB_FILE, "Create stats db", content)
    except Exception as e:
        print(f"Ошибка загрузки базы: {e}")

# --- БАЗА ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS stats (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0, last_msg_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS joins (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, join_count INTEGER DEFAULT 0, last_join_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS greetings (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, greet_count INTEGER DEFAULT 0, last_greet_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS chat_menu (user_id INTEGER, list_index INTEGER, chat_id INTEGER, PRIMARY KEY (user_id, list_index))""")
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

def add_greeting(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO greetings (chat_id, user_id, username, first_name, greet_count, last_greet_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET greet_count = greet_count + 1, username = excluded.username, first_name = excluded.first_name, last_greet_date = excluded.last_greet_date""", (chat_id, user_id, username, first_name, now_str))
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

# --- ИСХОДНАЯ ФУНКЦИЯ СБОРА ТОПА ---
def get_top_data(table_name, chat_id=None, limit=25):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
    
    if chat_id:
        cur.execute("SELECT user_id FROM top_history WHERE chat_id = ? AND shown_date >= ?", (chat_id, month_ago))
    else:
        cur.execute("SELECT user_id FROM top_history WHERE shown_date >= ?", (month_ago,))
    shown_users = set(row[0] for row in cur.fetchall())
    
    if table_name == "msg":
        actual_table = "stats"
        count_col = "msg_count"
        date_col = "last_msg_date"
    elif table_name == "join":
        actual_table = "joins"
        count_col = "join_count"
        date_col = "last_join_date"
    elif table_name == "greet":
        actual_table = "greetings"
        count_col = "greet_count"
        date_col = "last_greet_date"
    else:
        return []

    query = f"SELECT username, first_name, {count_col}, user_id, chat_id FROM {actual_table} WHERE {date_col} >= ? AND username IS NOT NULL AND username != ''"
    params = [month_ago]
    
    if chat_id:
        query += " AND chat_id = ?"
        params.append(chat_id)
    if shown_users:
        placeholders = ','.join('?' * len(shown_users))
        query += f" AND user_id NOT IN ({placeholders})"
        params.extend(shown_users)
        
    query += f" ORDER BY {count_col} DESC LIMIT ?"
    params.append(limit)
    
    cur.execute(query, params)
    rows = cur.fetchall()
    
    for r in rows:
        cur.execute("INSERT OR REPLACE INTO top_history (chat_id, user_id, shown_date) VALUES (?, ?, ?)", (r[4], r[3], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    
    conn.commit()
    conn.close()
    return rows

# --- ФОРМАТИРОВАНИЕ ЮЗЕРОВ (ТОЛЬКО @username) ---
def format_pairs(rows):
    text = ""
    pair_num = 1
    seen = set()
    unique_usernames = []
    for r in rows:
        username = r[0]
        if username and username not in seen:
            seen.add(username)
            unique_usernames.append(username)
    for i in range(0, len(unique_usernames), 2):
        u1 = f"@{unique_usernames[i]}"
        if i + 1 < len(unique_usernames):
            u2 = f"@{unique_usernames[i+1]}"
            text += f"{pair_num}. {u1} - {u2}\n"
        else:
            text += f"{pair_num}. {u1}\n"
        pair_num += 1
    return text

# --- ФУНКЦИЯ ДЛЯ РАЗБИВКИ ДЛИННЫХ СООБЩЕНИЙ ---
async def send_long_message(msg, text, to_user_id):
    LIMIT = 4000
    if len(text) <= LIMIT:
        await msg.edit(text, parse_mode='md')
        return
    
    parts = []
    current = ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > LIMIT:
            parts.append(current)
            current = line + "\n"
        else:
            current += line + "\n"
    if current:
        parts.append(current)
        
    await msg.edit(parts[0], parse_mode='md')
    for part in parts[1:]:
        await client.send_message(to_user_id, part, parse_mode='md')
        await asyncio.sleep(0.5)

# --- УМНАЯ ПРОВЕРКА АДМИНОВ ---
async def is_admin(chat_id, user_id):
    now = datetime.now().timestamp()
    
    if chat_id in admin_cache and (now - admin_cache[chat_id]['time']) < CACHE_TIMEOUT:
        return user_id in admin_cache[chat_id]['admins']
    
    try:
        admins = []
        async for admin in client.iter_participants(chat_id, filter=ChannelParticipantsAdmins):
            admins.append(admin.id)
        admin_cache[chat_id] = {'admins': admins, 'time': now}
        return user_id in admins
    except FloodWaitError as e:
        print(f"⚠️ FloodWait в чате {chat_id}: {e.seconds} сек. Пропускаем проверку.")
        return False 
    except Exception as e:
        print(f"⚠️ Ошибка проверки админа: {e}")
        return False

# --- ОБРАБОТЧИКИ СОБЫТИЙ ---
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
    
    text = event.raw_text.lower()
    if "всем привет" in text:
        add_greeting(event.chat_id, sender.id, username, first_name)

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

# --- КОМАНДЫ !стата ---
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
        text += "\nНапиши: `!стата номер`\nИли `!стата все` — юзеры по всем чатам"
        await send_long_message(status_msg, text, me.id)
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

        msg_rows = get_top_data("msg", chat_id, limit=25)
        join_rows = get_top_data("join", chat_id, limit=25)
        
        try:
            chat = await client.get_entity(chat_id)
            title = chat.title
        except:
            title = f"Чат ID: {chat_id}"
            
        text = f"📊 **Статистика: {title}**\n\n"
        if msg_rows:
            text += "🗣 **Топ по сообщениям:**\n" + format_pairs(msg_rows) + "\n"
        else:
            text += "🗣 Больше нет активных пользователей.\n\n"
        if join_rows:
            text += "🚪 **Топ по входам:**\n" + format_pairs(join_rows)
        else:
            text += "🚪 Больше нет активных входов.\n"
        await send_long_message(status_msg, text, me.id)
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+все$'))
async def stats_all(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Собираю статистику по всем чатам (это может занять время)...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return

        text = "📊 **Статистика по всем чатам:**\n"
        has_data = False

        for chat_id in chats:
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except:
                title = f"Чат ID: {chat_id}"

            msg_rows = get_top_data("msg", chat_id, limit=25)
            join_rows = get_top_data("join", chat_id, limit=25)

            if not msg_rows and not join_rows:
                continue

            has_data = True
            text += f"\n**{title}**\n"
            
            if msg_rows:
                text += "🗣 **Сообщения:**\n" + format_pairs(msg_rows) + "\n"
            if join_rows:
                text += "🚪 **Входы:**\n" + format_pairs(join_rows) + "\n"

        if not has_data:
            await status_msg.edit("😕 Нет данных (или все юзеры уже показаны за этот месяц).")
            return

        await send_long_message(status_msg, text, me.id)
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

# --- КОМАНДЫ !привет ---
@client.on(events.NewMessage(pattern=r'(?i)^\!привет$'))
async def greeting_menu(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    text = (
        "👋 **Меню приветствий**\n\n"
        "Напиши:\n"
        "`!привет все` — собрать всех, кто писал «всем привет» во всех чатах\n"
        "`!привет группы` — выбрать конкретный чат"
    )
    await event.reply(text)

@client.on(events.NewMessage(pattern=r'(?i)^\!привет все$'))
async def greeting_all(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Собираю всех...")
    try:
        rows = get_top_data("greet", chat_id=None, limit=25)
        if not rows:
            await status_msg.edit("😕 Ничего не найдено (или все уже показаны в этом месяце).")
            return
        text = "👋 **Все, кто писал «всем привет»:**\n\n" + format_pairs(rows)
        await send_long_message(status_msg, text, me.id)
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!привет группы$'))
async def greeting_groups(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Ищу чаты...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return
        text = "📊 **Выбери чат:**\n\n"
        for idx, chat_id in enumerate(chats, start=1):
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except:
                title = f"Чат ID: {chat_id}"
            text += f"{idx}. {title}\n"
        save_chat_menu(me.id, chats)
        text += "\nНапиши: `!привет [номер]`"
        await send_long_message(status_msg, text, me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!привет\s+(\d+)$'))
async def greeting_by_number(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    num = int(event.pattern_match.group(1))
    status_msg = await event.reply("⏳ Собираю...")
    try:
        chat_id = get_chat_by_index(me.id, num)
        if not chat_id:
            await status_msg.edit("❌ Неверный номер. Напиши `!привет группы` заново.")
            return
        
        rows = get_top_data("greet", chat_id=chat_id, limit=25)
        if not rows:
            await status_msg.edit("😕 В этом чате пока нет данных о приветствиях (или все уже показаны).")
            return
        text = "👋 **Все, кто писал «всем привет» в этом чате:**\n\n" + format_pairs(rows)
        await send_long_message(status_msg, text, me.id)
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

# --- ТЕСТОВАЯ КОМАНДА ---
@client.on(events.NewMessage(pattern=r'(?i)^\!тест привет$'))
async def test_greeting(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    try:
        fake_chat_id = -1001234567890
        fake_user_id = 123456789
        add_greeting(fake_chat_id, fake_user_id, "test_user", "Тестовый Вася")
        await event.reply("✅ Тестовые данные добавлены! Теперь напиши `!привет все`, чтобы увидеть результат.")
    except Exception as e:
        await event.reply(f"❌ Ошибка: {e}")

async def main():
    download_db()
    init_db()
    print("Юзербот запускается...")
    await client.start()
    print("Юзербот успешно запущен! Ожидание событий...")
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
