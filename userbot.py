import asyncio
import os
from datetime import datetime, timedelta
import asyncpg
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import ChannelParticipantsAdmins
from telethon.errors import FloodWaitError

# --- НАСТРОЙКИ ---
API_ID = os.getenv("API_ID")
API_HASH = os.getenv("API_HASH")
SESSION_STR = os.getenv("SESSION_STR") or os.getenv("STRING_SESSION")
DATABASE_URL = os.getenv("DATABASE_URL")

DAYS_FOR_TOP = 30

if not API_ID or not API_HASH or not SESSION_STR or not DATABASE_URL:
    print("ОШИБКА: Не найдены переменные окружения (API_ID, API_HASH, SESSION_STR или DATABASE_URL)!")
    exit(1)

client = TelegramClient(StringSession(SESSION_STR), int(API_ID), API_HASH)
db_pool = None

# --- ИНИЦИАЛИЗАЦИЯ БАЗЫ ДАННЫХ ---
async def init_db():
    global db_pool
    # Railway выдает строку, которая может начинаться с postgres://, asyncpg требует postgresql://
    if DATABASE_URL.startswith("postgres://"):
        db_url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    else:
        db_url = DATABASE_URL

    db_pool = await asyncpg.create_pool(db_url)
    async with db_pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS stats (
                chat_id BIGINT, user_id BIGINT, username TEXT, first_name TEXT, msg_count INT DEFAULT 0, last_msg_date TIMESTAMP,
                PRIMARY KEY (chat_id, user_id)
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS joins (
                chat_id BIGINT, user_id BIGINT, username TEXT, first_name TEXT, join_count INT DEFAULT 0, last_join_date TIMESTAMP,
                PRIMARY KEY (chat_id, user_id)
            )
        """)
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_menu (
                user_id BIGINT, list_index INT, chat_id BIGINT,
                PRIMARY KEY (user_id, list_index)
            )
        """)

async def add_message(chat_id, user_id, username, first_name):
    async with db_pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO stats (chat_id, user_id, username, first_name, msg_count, last_msg_date)
            VALUES ($1, $2, $3, $4, 1, $5)
            ON CONFLICT (chat_id, user_id) DO UPDATE SET
            msg_count = stats.msg_count + 1, username = EXCLUDED.username, first_name = EXCLUDED.first_name, last_msg_date = EXCLUDED.last_msg_date
        """, chat_id, user_id, username, first_name, datetime.now())

async def add_join(chat_id, user_id, username, first_name):
    async with db_pool.acquire() as conn:
        await conn.execute("""
            INSERT INTO joins (chat_id, user_id, username, first_name, join_count, last_join_date)
            VALUES ($1, $2, $3, $4, 1, $5)
            ON CONFLICT (chat_id, user_id) DO UPDATE SET
            join_count = joins.join_count + 1, username = EXCLUDED.username, first_name = EXCLUDED.first_name, last_join_date = EXCLUDED.last_join_date
        """, chat_id, user_id, username, first_name, datetime.now())

async def get_all_chats():
    async with db_pool.acquire() as conn:
        month_ago = datetime.now() - timedelta(days=DAYS_FOR_TOP)
        rows = await conn.fetch("""
            SELECT DISTINCT chat_id FROM stats WHERE last_msg_date >= $1 
            UNION SELECT DISTINCT chat_id FROM joins WHERE last_join_date >= $1
        """, month_ago)
        return [r['chat_id'] for r in rows]

async def save_chat_menu(user_id, chats):
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM chat_menu WHERE user_id = $1", user_id)
        for idx, chat_id in enumerate(chats, start=1):
            await conn.execute("INSERT INTO chat_menu (user_id, list_index, chat_id) VALUES ($1, $2, $3)", user_id, idx, chat_id)

async def get_chat_by_index(user_id, idx):
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT chat_id FROM chat_menu WHERE user_id = $1 AND list_index = $2", user_id, idx)
        return row['chat_id'] if row else None

async def get_top_messages(chat_id, limit=25):
    async with db_pool.acquire() as conn:
        month_ago = datetime.now() - timedelta(days=DAYS_FOR_TOP)
        rows = await conn.fetch("""
            SELECT username, first_name, msg_count FROM stats 
            WHERE chat_id = $1 AND last_msg_date >= $2 AND username IS NOT NULL AND username != '' 
            ORDER BY msg_count DESC LIMIT $3
        """, chat_id, month_ago, limit)
        return [(r['username'], r['first_name'], r['msg_count']) for r in rows]

async def get_top_joins(chat_id, limit=25):
    async with db_pool.acquire() as conn:
        month_ago = datetime.now() - timedelta(days=DAYS_FOR_TOP)
        rows = await conn.fetch("""
            SELECT username, first_name, join_count FROM joins 
            WHERE chat_id = $1 AND last_join_date >= $2 AND username IS NOT NULL AND username != '' 
            ORDER BY join_count DESC LIMIT $3
        """, chat_id, month_ago, limit)
        return [(r['username'], r['first_name'], r['join_count']) for r in rows]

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
    await add_message(event.chat_id, sender.id, username, first_name)

@client.on(events.ChatAction)
async def chat_action_handler(event):
    if event.user_joined or event.user_added:
        user = await event.get_user()
        if user and not getattr(user, 'bot', False):
            if await is_admin(event.chat_id, user.id):
                return
            username = getattr(user, 'username', None)
            first_name = getattr(user, 'first_name', 'Без имени')
            await add_join(event.chat_id, user.id, username, first_name)

@client.on(events.NewMessage(pattern=r'(?i)^\!стата$'))
async def stats_menu(event):
    me = await client.get_me()
    if event.chat_id != me.id:
        return
    status_msg = await event.reply("⏳ Ищу чаты...")
    try:
        chats = await get_all_chats()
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
        await save_chat_menu(me.id, chats)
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
        chat_id = await get_chat_by_index(me.id, num)
        if not chat_id:
            await status_msg.edit("❌ Неверный номер. Напиши `!стата` заново.")
            return

        # Очистка админов из базы перед выводом
        async with db_pool.acquire() as conn:
            try:
                admins = []
                async for admin in client.iter_participants(chat_id, filter=ChannelParticipantsAdmins):
                    admins.append(admin.id)
                for admin_id in admins:
                    await conn.execute("DELETE FROM stats WHERE chat_id = $1 AND user_id = $2", chat_id, admin_id)
                    await conn.execute("DELETE FROM joins WHERE chat_id = $1 AND user_id = $2", chat_id, admin_id)
            except:
                pass

        msg_rows = await get_top_messages(chat_id, limit=25)
        join_rows = await get_top_joins(chat_id, limit=25)
        
        try:
            chat = await client.get_entity(chat_id)
            title = chat.title
        except:
            title = f"Чат ID: {chat_id}"
            
        text = f"📊 **Статистика: {title}**\n\n"
        if msg_rows:
            text += "🗣 **Топ по сообщениям:**\n" + format_pairs(msg_rows) + "\n"
        else:
            text += "🗣 По сообщениям данных нет.\n\n"
        if join_rows:
            text += "🚪 **Топ по входам:**\n" + format_pairs(join_rows)
        else:
            text += "🚪 По входам данных нет.\n"
        await status_msg.edit(text, parse_mode='md')
    except Exception as e:
        await status_msg.edit(f"❌ Ошибка: {e}")

async def main():
    await init_db()
    print("Юзербот запускается...")
    await client.start()
    print("Юзербот успешно запущен! Ожидание событий...")
    await client.run_until_disconnected()

if __name__ == "__main__":
    asyncio.run(main())
