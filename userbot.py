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
UPLOAD_INTERVAL = 300  # секунд между загрузками базы на GitHub

if not API_ID or not API_HASH or not SESSION_STR or not GITHUB_TOKEN or not GITHUB_REPO:
    print("ОШИБКА: Не хватает переменных окружения!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)

admin_cache = {}

# --- GITHUB ---
g = Github(GITHUB_TOKEN)
repo = g.get_repo(GITHUB_REPO)

_db_dirty = False
_last_upload = 0.0


def download_db():
    """Скачиваем базу с GitHub только если локальной нет или она старше."""
    try:
        contents = repo.get_contents(DB_FILE)
        remote_ts = contents.last_modified.timestamp() if contents.last_modified else 0
        if not os.path.exists(DB_FILE) or os.path.getmtime(DB_FILE) < remote_ts:
            with open(DB_FILE, "wb") as f:
                f.write(contents.decoded_content)
            print("База скачана с GitHub.")
        else:
            print("Локальная база новее — оставляем как есть.")
    except Exception as e:
        print(f"download_db: {e}")


def upload_db():
    global _db_dirty, _last_upload
    try:
        with open(DB_FILE, "rb") as f:
            content = f.read()
        try:
            contents = repo.get_contents(DB_FILE)
            repo.update_file(contents.path, "Auto-update stats", content, contents.sha)
        except Exception:
            repo.create_file(DB_FILE, "Create stats db", content)
        _db_dirty = False
        _last_upload = datetime.now().timestamp()
        print("База загружена на GitHub.")
    except Exception as e:
        print(f"Ошибка загрузки базы: {e}")


def mark_db_dirty():
    global _db_dirty
    _db_dirty = True


async def uploader_loop():
    """Фоновая загрузка базы раз в UPLOAD_INTERVAL секунд, если были изменения."""
    while True:
        await asyncio.sleep(UPLOAD_INTERVAL)
        if _db_dirty:
            try:
                upload_db()
            except Exception as e:
                print(f"uploader_loop: {e}")


# --- БАЗА ---
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS stats (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, msg_count INTEGER DEFAULT 0, last_msg_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS joins (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, join_count INTEGER DEFAULT 0, last_join_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS greetings (chat_id INTEGER, user_id INTEGER, username TEXT, first_name TEXT, greet_count INTEGER DEFAULT 0, last_greet_date TEXT DEFAULT '2000-01-01', PRIMARY KEY (chat_id, user_id))""")
    cur.execute("""CREATE TABLE IF NOT EXISTS chat_menu (user_id INTEGER, list_index INTEGER, chat_id INTEGER, PRIMARY KEY (user_id, list_index))""")
    conn.commit()
    conn.close()


def add_message(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO stats (chat_id, user_id, username, first_name, msg_count, last_msg_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET msg_count = msg_count + 1, username = excluded.username, first_name = excluded.first_name, last_msg_date = excluded.last_msg_date""", (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()
    mark_db_dirty()


def add_greeting(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO greetings (chat_id, user_id, username, first_name, greet_count, last_greet_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET greet_count = greet_count + 1, username = excluded.username, first_name = excluded.first_name, last_greet_date = excluded.last_greet_date""", (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()
    mark_db_dirty()


def add_join(chat_id, user_id, username, first_name):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""INSERT INTO joins (chat_id, user_id, username, first_name, join_count, last_join_date) VALUES (?, ?, ?, ?, 1, ?) ON CONFLICT(chat_id, user_id) DO UPDATE SET join_count = join_count + 1, username = excluded.username, first_name = excluded.first_name, last_join_date = excluded.last_join_date""", (chat_id, user_id, username, first_name, now_str))
    conn.commit()
    conn.close()
    mark_db_dirty()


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


def get_top_data(table_name, chat_id=None):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    month_ago = (datetime.now() - timedelta(days=DAYS_FOR_TOP)).strftime("%Y-%m-%d %H:%M:%S")

    if table_name == "msg":
        actual_table, count_col, date_col = "stats", "msg_count", "last_msg_date"
    elif table_name == "join":
        actual_table, count_col, date_col = "joins", "join_count", "last_join_date"
    elif table_name == "greet":
        actual_table, count_col, date_col = "greetings", "greet_count", "last_greet_date"
    else:
        return []

    query = f"SELECT username, first_name, {count_col}, user_id, chat_id FROM {actual_table} WHERE {date_col} >= ? AND username IS NOT NULL AND username != ''"
    params = [month_ago]

    if chat_id:
        query += " AND chat_id = ?"
        params.append(chat_id)

    query += f" ORDER BY {count_col} DESC"
    cur.execute(query, params)
    rows = cur.fetchall()
    conn.close()
    return rows


# --- ФОРМАТИРОВАНИЕ ---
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


async def send_long_message(msg, text, to_user_id):
    LIMIT = 4000
    if len(text) <= LIMIT:
        await msg.edit(text, parse_mode=None)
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

    await msg.edit(parts[0], parse_mode=None)
    for part in parts[1:]:
        await asyncio.sleep(0.5)
        await client.send_message(to_user_id, part, parse_mode=None)


# --- ПРОВЕРКА АДМИНОВ ---
async def is_admin(chat_id, user_id):
    """True — админ, False — не админ, None — не смогли проверить (FloodWait/ошибка)."""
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
        return None
    except Exception as e:
        print(f"⚠️ Ошибка проверки админа: {e}")
        return None


# --- ОБРАБОТЧИКИ ---
@client.on(events.NewMessage)
async def handler(event):
    if event.is_private or event.out:
        return

    sender = await event.get_sender()
    if not hasattr(sender, 'id') or getattr(sender, 'bot', False):
        return

    admin = await is_admin(event.chat_id, sender.id)
    if admin is None:
        return  # не смогли проверить — не пишем, чтобы не загрязнять
    if admin:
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
            admin = await is_admin(event.chat_id, user.id)
            if admin is None:
                return
            if admin:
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
        text = "📊 Список чатов:\n\n"
        for idx, chat_id in enumerate(chats, start=1):
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except Exception:
                title = f"Чат ID: {chat_id}"
            text += f"{idx}. {title}\n"
        save_chat_menu(me.id, chats)
        text += "\nНапиши: !стата номер\nИли !стата все — юзеры по всем чатам"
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
            await status_msg.edit("❌ Неверный номер. Напиши !стата заново.")
            return

        msg_rows = get_top_data("msg", chat_id)
        join_rows = get_top_data("join", chat_id)

        try:
            chat = await client.get_entity(chat_id)
            title = chat.title
        except Exception:
            title = f"Чат ID: {chat_id}"

        text = f"📊 Статистика: {title}\n\n"
        if msg_rows:
            text += "🗣 Топ по сообщениям:\n" + format_pairs(msg_rows) + "\n"
        else:
            text += "🗣 Больше нет активных пользователей.\n\n"
        if join_rows:
            text += "🚪 Топ по входам:\n" + format_pairs(join_rows)
        else:
            text += "🚪 Больше нет активных входов.\n"
        await send_long_message(status_msg, text, me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")


@client.on(events.NewMessage(pattern=r'(?i)^\!стата\s+все$'))
async def stats_all(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Собираю статистику по всем чатам...")
    try:
        chats = get_all_chats()
        if not chats:
            await status_msg.edit("В базе пока нет чатов.")
            return

        text = "📊 Статистика по всем чатам:\n"
        has_data = False

        for chat_id in chats:
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except Exception:
                title = f"Чат ID: {chat_id}"

            msg_rows = get_top_data("msg", chat_id)
            join_rows = get_top_data("join", chat_id)

            if not msg_rows and not join_rows:
                continue

            has_data = True
            text += f"\n{title}\n"
            if msg_rows:
                text += "🗣 Сообщения:\n" + format_pairs(msg_rows) + "\n"
            if join_rows:
                text += "🚪 Входы:\n" + format_pairs(join_rows) + "\n"

        if not has_data:
            await status_msg.edit("😕 Нет данных.")
            return

        await send_long_message(status_msg, text, me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")


# --- КОМАНДЫ !привет ---
@client.on(events.NewMessage(pattern=r'(?i)^\!привет$'))
async def greeting_menu(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    text = (
        "👋 Меню приветствий\n\n"
        "Напиши:\n"
        "!привет все — собрать всех, кто писал «всем привет» во всех чатах\n"
        "!привет группы — выбрать конкретный чат"
    )
    await event.reply(text)


@client.on(events.NewMessage(pattern=r'(?i)^\!привет все$'))
async def greeting_all(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Собираю всех...")
    try:
        rows = get_top_data("greet", chat_id=None)
        if not rows:
            await status_msg.edit("😕 Ничего не найдено.")
            return
        text = "👋 Все, кто писал «всем привет»:\n\n" + format_pairs(rows)
        await send_long_message(status_msg, text, me.id)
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
        text = "📊 Выбери чат:\n\n"
        for idx, chat_id in enumerate(chats, start=1):
            try:
                chat = await client.get_entity(chat_id)
                title = chat.title
            except Exception:
                title = f"Чат ID: {chat_id}"
            text += f"{idx}. {title}\n"
        save_chat_menu(me.id, chats)
        text += "\nНапиши: !привет [номер]"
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
            await status_msg.edit("❌ Неверный номер. Напиши !привет группы заново.")
            return

        rows = get_top_data("greet", chat_id=chat_id)
        if not rows:
            await status_msg.edit("😕 В этом чате пока нет данных о приветствиях.")
            return
        text = "👋 Все, кто писал «всем привет» в этом чате:\n\n" + format_pairs(rows)
        await send_long_message(status_msg, text, me.id)
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")


# --- MAIN ---
async def main():
    download_db()
    init_db()
    print("Юзербот запускается...")
    try:
        await client.start()
    except Exception as e:
        print(f"❌ Не удалось запустить клиент: {e}")
        return
    print("Юзербот успешно запущен! Ожидание событий...")
    asyncio.create_task(uploader_loop())
    await client.run_until_disconnected()


if __name__ == "__main__":
    asyncio.run(main())
