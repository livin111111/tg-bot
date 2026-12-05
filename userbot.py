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

admin_cache = {}
_me_cache = None

async def get_me_cached():
    global _me_cache
    if _me_cache is None:
        _me_cache = await client.get_me()
    return _me_cache

# --- GITHUB ---
g = Github(GITHUB_TOKEN)
repo = g.get_repo(GITHUB_REPO)

def download_db():
    try:
        contents = repo.get_contents(DB_FILE)
        with open(DB_FILE, "wb") as f:
            f.write(contents.decoded_content)
        return True
    except Exception:
        return False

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
    cur.execute("""CREATE TABLE IF NOT EXISTS top_history (chat_id INTEGER, user_id INTEGER, top_type TEXT DEFAULT 'msg', shown_date TEXT, PRIMARY KEY (chat_id, user_id, top_type))""")
    try:
        cur.execute("SELECT top_type FROM top_history LIMIT 1")
    except sqlite3.OperationalError:
        cur.execute("ALTER TABLE top_history ADD COLUMN top_type TEXT DEFAULT 'msg'")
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

def get_top_data(table_name, chat_id=None, limit=25):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")

    cur.execute("DELETE FROM top_history WHERE shown_date < ?", (month_ago,))

    if table_name == "msg":
        actual_table, count_col, date_col, top_type = "stats", "msg_count", "last_msg_date", "msg"
    elif table_name == "join":
        actual_table, count_col, date_col, top_type = "joins", "join_count", "last_join_date", "join"
    elif table_name == "greet":
        actual_table, count_col, date_col, top_type = "greetings", "greet_count", "last_greet_date", "greet"
    else:
        return []

    if chat_id:
        cur.execute("SELECT user_id FROM top_history WHERE chat_id = ? AND shown_date >= ? AND top_type = ?", (chat_id, month_ago, top_type))
    else:
        cur.execute("SELECT user_id FROM top_history WHERE shown_date >= ? AND top_type = ?", (month_ago, top_type))
    shown_users = set(row[0] for row in cur.fetchall())

    query = f"SELECT username, {count_col}, user_id, chat_id FROM {actual_table} WHERE {date_col} >= ? AND username IS NOT NULL AND username != ''"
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
        cur.execute("INSERT OR REPLACE INTO top_history (chat_id, user_id, top_type, shown_date) VALUES (?, ?, ?, ?)", (r[3], r[2], top_type, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))

    conn.commit()
    conn.close()
    return rows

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

def escape_md(s):
    if not s:
        return ""
    return s.replace('_', '\\_').replace('*', '\\*').replace('[', '\\[').replace('`', '\\`')

async def send_long_message(event_or_msg, text, is_edit=False, to_user_id=None):
    LIMIT = 4000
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

    if is_edit:
        await event_or_msg.edit(parts[0], parse_mode='md')
        for p in parts[1:]:
            await client.send_message(to_user_id, p, parse_mode='md')
    else:
        for p in parts:
            await client.send_message(to_user_id, p, parse_mode='md')

# --- АДМИНЫ ---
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
        print(f"⚠️ FloodWait в чате {chat_id}: {e.seconds} сек.")
        return False
    except Exception as e:
        print(f"⚠️ Ошибка проверки админа: {e}")
        return False

# --- ОБРАБОТЧИКИ ---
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
    if "всем привет" in event.raw_text.lower():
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

# --- !стата ---
@client.on(events.NewMessage(pattern=r'(?i)^\!стата$'))
async def stats_menu(event):
    me = await get_me_cached()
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
            except Exception:
                title = f"Чат ID: {chat_id}"
            text += f"{idx}. {title}\n"
        save_chat_menu(me.id, chats)
        text += "\nНапиши: `!стата номер`\nИли `!стата все` — сводка по всем чатам\nИли `!стата группу` — все группы с юзами"
        await send_long_message(status_msg, text, is_edit=True, to_user_id=me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+(\d+)$'))
async def stats_by_number(event):
    me = await get_me_cached()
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
            title = escape_md(chat.title)
        except Exception:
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
        await send_long_message(status_msg, text, is_edit=True, to_user_id=me.id)
        upload_db()
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+все$'))
async def stats_all(event):
    me = await get_me_cached()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Собираю статистику по всем чатам...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return

        month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
        chat_summary = []
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()
        for chat_id in chats:
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except Exception:
                title = f"Чат ID: {chat_id}"

            cur.execute("SELECT COUNT(*), COALESCE(SUM(msg_count),0) FROM stats WHERE chat_id=? AND last_msg_date>=?", (chat_id, month_ago))
            users_msg, sum_msg = cur.fetchone()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(join_count),0) FROM joins WHERE chat_id=? AND last_join_date>=?", (chat_id, month_ago))
            users_join, sum_join = cur.fetchone()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(greet_count),0) FROM greetings WHERE chat_id=? AND last_greet_date>=?", (chat_id, month_ago))
            users_greet, sum_greet = cur.fetchone()

            chat_summary.append({
                "title": title,
                "users_msg": users_msg, "sum_msg": sum_msg,
                "users_join": users_join, "sum_join": sum_join,
                "users_greet": users_greet, "sum_greet": sum_greet,
            })
        conn.close()

        chat_summary.sort(key=lambda x: x["sum_msg"], reverse=True)
        total_msg = sum(c["sum_msg"] for c in chat_summary)
        total_join = sum(c["sum_join"] for c in chat_summary)
        total_greet = sum(c["sum_greet"] for c in chat_summary)

        text = f"📊 **Статистика по всем чатам (за {DAYS_FOR_TOP} дн.):**\n\n"
        for idx, c in enumerate(chat_summary, start=1):
            text += f"**{idx}. {escape_md(c['title'])}**\n"
            text += f"🗣 Сообщений: {c['sum_msg']} (юзеров: {c['users_msg']})\n"
            if c["sum_join"]:
                text += f"🚪 Входов: {c['sum_join']} (юзеров: {c['users_join']})\n"
            if c["sum_greet"]:
                text += f"👋 Приветствий: {c['sum_greet']} (юзеров: {c['users_greet']})\n"
            text += "\n"

        text += "━━━━━━━━━━━━━━\n"
        text += "**ИТОГО:**\n"
        text += f"🗣 Сообщений: {total_msg}\n"
        text += f"🚪 Входов: {total_join}\n"
        text += f"👋 Приветствий: {total_greet}\n"

        await send_long_message(status_msg, text, is_edit=True, to_user_id=me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+группу$'))
async def stats_all_groups_with_users(event):
    me = await get_me_cached()
    if event.chat_id != me.id:
        return

    status_msg = await event.reply("⏳ Собираю статистику по всем группам...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return

        month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")
        conn = sqlite3.connect(DB_FILE)
        cur = conn.cursor()

        all_parts = []
        current_text = ""
        user_counter = 0
        MAX_USERS_PER_MSG = 50

        def flush_part():
            nonlocal current_text
            if current_text.strip():
                all_parts.append(current_text)
                current_text = ""

        for chat_id in chats:
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except Exception:
                title = f"Чат ID: {chat_id}"

            cur.execute(
                "SELECT username, msg_count FROM stats WHERE chat_id=? AND last_msg_date>=? AND username IS NOT NULL AND username != '' ORDER BY msg_count DESC",
                (chat_id, month_ago)
            )
            msg_rows = cur.fetchall()

            cur.execute(
                "SELECT username, join_count FROM joins WHERE chat_id=? AND last_join_date>=? AND username IS NOT NULL AND username != '' ORDER BY join_count DESC",
                (chat_id, month_ago)
            )
            join_rows = cur.fetchall()

            if not msg_rows and not join_rows:
                continue

            block = f"\n📊 **{escape_md(title)}**\n"

            seen_block = set()
            for u, _ in msg_rows:
                seen_block.add(u)
            for u, _ in join_rows:
                seen_block.add(u)
            block_users = len(seen_block)

            if user_counter + block_users > MAX_USERS_PER_MSG and current_text.strip():
                flush_part()
                user_counter = 0
                current_text = "📊 **Статистика групп (продолжение):**\n"

            current_text += block

            if msg_rows:
                current_text += "🗣 **Сообщения:**\n"
                pair_num = 1
                seen = set()
                unique = []
                for u, c in msg_rows:
                    if u not in seen:
                        seen.add(u)
                        unique.append(u)
                for i in range(0, len(unique), 2):
                    u1 = f"@{unique[i]}"
                    if i + 1 < len(unique):
                        u2 = f"@{unique[i+1]}"
                        current_text += f"{pair_num}. {u1} - {u2}\n"
                    else:
                        current_text += f"{pair_num}. {u1}\n"
                    pair_num += 1
                current_text += "\n"

            if join_rows:
                current_text += "🚪 **Входы:**\n"
                pair_num = 1
                seen = set()
                unique = []
                for u, c in join_rows:
                    if u not in seen:
                        seen.add(u)
                        unique.append(u)
                for i in range(0, len(unique), 2):
                    u1 = f"@{unique[i]}"
                    if i + 1 < len(unique):
                        u2 = f"@{unique[i+1]}"
                        current_text += f"{pair_num}. {u1} - {u2}\n"
                    else:
                        current_text += f"{pair_num}. {u1}\n"
                    pair_num += 1
                current_text += "\n"

            user_counter += block_users

        flush_part()
        conn.close()

        if not all_parts:
            await status_msg.edit("😕 Нет данных для отображения.")
            return

        first = all_parts[0]
        
