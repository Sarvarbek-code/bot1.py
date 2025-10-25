# community_helper_bot.py
"""
Community Helper Telegram Bot Module
-----------------------------------

Ushbu modul Telegram bot'ga osongina qo'shiladi va quyidagi asosiy funksiyalarni taqdim etadi:

- /start, /help: boshlang'ich yordam
- /initdb: (admin) ma'lumotlar bazasini yaratish va sample data qo'shish
- /create_event: tadbir yaratish (Conversation)
- /list_events: yaqin va barcha tadbirlarni ko'rish
- /view_event <id>: tadbirni ko'rish tafsilotlari
- /join_event <id>: tadbirga qo'shilish
- /create_resource: resurs qo'shish
- /list_resources: resurslarni ko'rish
- /donate: xayriya qo'shish
- /stats: umumiy statistikani ko'rsatish
- /export_events: (admin) tadbirlarni CSV formatda eksport qilish
- /admin: admin panel (cheklangan)
- Qidiruv va oddiy inline tugmalar bilan interaktivlik.

Talablar:
    Python 3.8+
    python-telegram-bot >= 20.0
    sqlite3 (standart)

Faylni ishga tushirish:
    export TG_TOKEN="your_telegram_bot_token"
    python community_helper_bot.py

(Loyihani botga qo'shish uchun mavjud bot loyihangga ushbu faylni import qilib,
 botning Application'iga register qilish ham mumkin.)

Loyiha muallifi: sen (o'zgartirishing mumkin)
Litsenziya: MIT (o'zgartirishing mumkin)
"""

import asyncio
import logging
import os
import sqlite3
import csv
import io
from datetime import datetime
from typing import Optional, Tuple, List, Dict, Any

from telegram import (
    Update,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    InputFile,
)
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
    CallbackQueryHandler,
)

# -------------------------
# Configuration & Logging
# -------------------------
BOT_TOKEN = "8286751972:AAFZKt1BMaFEd5PFq8mkDpBSfpCGUxVSh_E"
DB_PATH = os.path.join(os.path.dirname(__file__), "community_helper_bot.db")
ADMIN_USERNAMES = set(os.environ.get("CH_ADMIN_USERNAMES", "admin").split(","))  # comma-separated list of admin usernames
# Example: export CH_ADMIN_USERNAMES="admin,myadmin"

# Set up logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# -------------------------
# Conversation states
# -------------------------
(
    EV_TITLE,
    EV_DESC,
    EV_LOCATION,
    EV_START,
    EV_END,
    RES_TITLE,
    RES_TYPE,
    RES_DESC,
    RES_CONTACT,
    DONOR_NAME,
    DON_AMOUNT,
    DON_METHOD,
    SEARCH_Q,
) = range(13)

# -------------------------
# Database helpers
# -------------------------


def get_db_connection(path: str = DB_PATH) -> sqlite3.Connection:
    """
    Returns a sqlite3 connection with row access by column name
    """
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """
    Initialize the database tables required by the bot.
    If tables already exist, this will not override them.
    """
    cur = conn.cursor()
    cur.executescript(
        """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tg_id INTEGER UNIQUE,
        username TEXT,
        display_name TEXT,
        is_admin INTEGER DEFAULT 0,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        description TEXT,
        location TEXT,
        start_time TEXT,
        end_time TEXT,
        created_by INTEGER,
        created_at TEXT,
        FOREIGN KEY(created_by) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS volunteers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id INTEGER,
        user_id INTEGER,
        message TEXT,
        signed_at TEXT,
        FOREIGN KEY(event_id) REFERENCES events(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS resources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        type TEXT,
        description TEXT,
        contact TEXT,
        location TEXT,
        created_by INTEGER,
        created_at TEXT,
        FOREIGN KEY(created_by) REFERENCES users(id)
    );

    CREATE TABLE IF NOT EXISTS donations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        donor_name TEXT,
        amount REAL,
        method TEXT,
        message TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT,
        email TEXT,
        subject TEXT,
        message TEXT,
        created_at TEXT
    );

    CREATE TABLE IF NOT EXISTS settings (
        k TEXT PRIMARY KEY,
        v TEXT
    );
    """
    )
    conn.commit()
    logger.info("Database initialized or already exists.")


def create_sample_data(conn: sqlite3.Connection) -> None:
    """
    Insert sample users, events, resources, donations for quick testing
    Idempotent: won't duplicate sample users by username
    """
    cur = conn.cursor()
    # Create admin user row if not exists (maps to a Telegram username, optional)
    # We only create a DB user record; actual admin permission checks are via username list.
    try:
        cur.execute(
            "INSERT OR IGNORE INTO users (tg_id, username, display_name, is_admin, created_at) VALUES (?,?,?,?,?)",
            (0, "admin", "Administrator", 1, datetime.utcnow().isoformat()),
        )
        conn.commit()
    except Exception as e:
        logger.exception("Error inserting admin sample user: %s", e)

    # Sample regular users
    try:
        cur.execute(
            "INSERT OR IGNORE INTO users (tg_id, username, display_name, created_at) VALUES (?,?,?,?)",
            (-1, "alice", "Alice", datetime.utcnow().isoformat()),
        )
        cur.execute(
            "INSERT OR IGNORE INTO users (tg_id, username, display_name, created_at) VALUES (?,?,?,?)",
            (-2, "bob", "Bob", datetime.utcnow().isoformat()),
        )
        conn.commit()
    except Exception:
        logger.exception("Error inserting sample users")

    # Sample event & resource (guarded so duplicates are not inserted repeatedly)
    cur.execute("SELECT id FROM events WHERE title = ?", ("Mahalla tozalash aksiyasi",))
    if cur.fetchone() is None:
        cur.execute(
            "INSERT INTO events (title,description,location,start_time,end_time,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
            (
                "Mahalla tozalash aksiyasi",
                "Hamjamiyat bo'lib mahallani tozalaymiz. Qani ko'ngillilar!",
                "Markaziy maydon",
                datetime.utcnow().isoformat(),
                datetime.utcnow().isoformat(),
                1,
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()

    cur.execute("SELECT id FROM resources WHERE title = ?", ("Bepul non tarqatish",))
    if cur.fetchone() is None:
        cur.execute(
            "INSERT INTO resources (title,type,description,contact,location,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
            (
                "Bepul non tarqatish",
                "Oziq-ovqat",
                "Kam ta'minlangan oilalarga bepul non tarqatish.",
                "+998901234567",
                "Mahalla markazi",
                2,
                datetime.utcnow().isoformat(),
            ),
        )
        conn.commit()

    cur.execute("SELECT id FROM donations WHERE donor_name = ? AND amount = ?", ("Anonim", 50.0))
    if cur.fetchone() is None:
        cur.execute(
            "INSERT INTO donations (donor_name,amount,method,message,created_at) VALUES (?,?,?,?,?)",
            ("Anonim", 50.0, "naqd", "Jamoaga yordam", datetime.utcnow().isoformat()),
        )
        conn.commit()

    logger.info("Sample data inserted (if not present).")


# -------------------------
# Utility functions (DB)
# -------------------------


def get_or_create_user(conn: sqlite3.Connection, tg_id: int, username: Optional[str], display_name: Optional[str]) -> int:
    """
    Returns the internal user.id for the Telegram user. Creates the DB row if missing.
    """
    cur = conn.cursor()
    cur.execute("SELECT id FROM users WHERE tg_id = ?", (tg_id,))
    row = cur.fetchone()
    if row:
        return row["id"]
    # create
    cur.execute(
        "INSERT INTO users (tg_id, username, display_name, created_at) VALUES (?,?,?,?)",
        (tg_id, username, display_name, datetime.utcnow().isoformat()),
    )
    conn.commit()
    user_id = cur.lastrowid
    logger.debug("Created DB user id=%s for tg_id=%s", user_id, tg_id)
    return user_id


def is_admin(username: Optional[str]) -> bool:
    """
    Very simple admin check: if Telegram username is in ADMIN_USERNAMES env list.
    """
    if not username:
        return False
    return username in ADMIN_USERNAMES or username in ADMIN_USERNAMES


def fetch_events(conn: sqlite3.Connection, limit: int = 50) -> List[sqlite3.Row]:
    cur = conn.cursor()
    cur.execute("SELECT e.*, u.username AS author FROM events e LEFT JOIN users u ON e.created_by = u.id ORDER BY start_time ASC LIMIT ?", (limit,))
    return cur.fetchall()


def fetch_event_by_id(conn: sqlite3.Connection, event_id: int) -> Optional[sqlite3.Row]:
    cur = conn.cursor()
    cur.execute("SELECT e.*, u.username AS author FROM events e LEFT JOIN users u ON e.created_by = u.id WHERE e.id = ?", (event_id,))
    return cur.fetchone()


def insert_event(conn: sqlite3.Connection, title: str, description: str, location: str, start_time: str, end_time: str, created_by: int) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO events (title,description,location,start_time,end_time,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
        (title, description, location, start_time, end_time, created_by, datetime.utcnow().isoformat()),
    )
    conn.commit()
    return cur.lastrowid


def add_volunteer(conn: sqlite3.Connection, event_id: int, user_id: int, message: str) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO volunteers (event_id,user_id,message,signed_at) VALUES (?,?,?,?)",
        (event_id, user_id, message, datetime.utcnow().isoformat()),
    )
    conn.commit()
    return cur.lastrowid


def fetch_volunteers(conn: sqlite3.Connection, event_id: int) -> List[sqlite3.Row]:
    cur = conn.cursor()
    cur.execute(
        "SELECT v.*, u.username, u.display_name FROM volunteers v LEFT JOIN users u ON v.user_id = u.id WHERE v.event_id = ? ORDER BY signed_at ASC",
        (event_id,),
    )
    return cur.fetchall()


def insert_resource(conn: sqlite3.Connection, title: str, rtype: str, description: str, contact: str, location: str, created_by: int) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO resources (title,type,description,contact,location,created_by,created_at) VALUES (?,?,?,?,?,?,?)",
        (title, rtype, description, contact, location, created_by, datetime.utcnow().isoformat()),
    )
    conn.commit()
    return cur.lastrowid


def fetch_resources(conn: sqlite3.Connection, limit: int = 50) -> List[sqlite3.Row]:
    cur = conn.cursor()
    cur.execute("SELECT r.*, u.username FROM resources r LEFT JOIN users u ON r.created_by=u.id ORDER BY created_at DESC LIMIT ?", (limit,))
    return cur.fetchall()


def insert_donation(conn: sqlite3.Connection, donor_name: str, amount: float, method: str, message: str) -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO donations (donor_name,amount,method,message,created_at) VALUES (?,?,?,?,?)",
        (donor_name, amount, method, message, datetime.utcnow().isoformat()),
    )
    conn.commit()
    return cur.lastrowid


def fetch_donations(conn: sqlite3.Connection, limit: int = 20) -> List[sqlite3.Row]:
    cur = conn.cursor()
    cur.execute("SELECT * FROM donations ORDER BY created_at DESC LIMIT ?", (limit,))
    return cur.fetchall()


def get_stats(conn: sqlite3.Connection) -> Dict[str, Any]:
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) as c FROM events")
    total_events = cur.fetchone()["c"]
    cur.execute("SELECT COUNT(*) as c FROM resources")
    total_resources = cur.fetchone()["c"]
    cur.execute("SELECT COUNT(*) as c FROM users")
    total_users = cur.fetchone()["c"]
    cur.execute("SELECT SUM(amount) as s FROM donations")
    total_donations = cur.fetchone()["s"] or 0
    return {
        "events": total_events,
        "resources": total_resources,
        "users": total_users,
        "donations": total_donations,
    }


def export_events_csv(conn: sqlite3.Connection) -> bytes:
    """
    Export events to CSV bytes (UTF-8). Returns bytes to be sent as file.
    """
    cur = conn.cursor()
    cur.execute("SELECT * FROM events ORDER BY start_time")
    rows = cur.fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "title", "description", "location", "start_time", "end_time", "created_by", "created_at"])
    for r in rows:
        writer.writerow([r["id"], r["title"], r["description"], r["location"], r["start_time"], r["end_time"], r["created_by"], r["created_at"]])
    return output.getvalue().encode("utf-8")


# -------------------------
# Telegram command handlers
# -------------------------


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    /start command - greet user and register them in DB if not present.
    """
    user = update.effective_user
    if not user:
        return
    conn = get_db_connection()
    try:
        get_or_create_user(conn, user.id, user.username, user.full_name)
    finally:
        conn.close()

    text = (
        f"Salom, {user.first_name}!\n\n"
        "Men *Community Helper* botiman — jamoat tadbirlari, resurslar va xayriya ishlari uchun yordam beraman.\n\n"
        "Quyidagi buyruqlardan foydalaning:\n"
        "/help — buyrug'lar ro'yxati\n"
        "/list_events — yaqin tadbirlar\n"
        "/create_event — yangi tadbir yaratish\n"
        "/list_resources — mavjud resurslar\n"
        "/create_resource — resurs qo'shish\n"
        "/donate — xayriya qo'shish\n"
        "/stats — umumiy statistikani ko'rish\n"
    )
    await update.message.reply_text(text)


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Community Helper bot — yordamchi buyruqlar:\n\n"
        "/start - botni ishga tushirish va ro'yxatdan o'tish\n"
        "/help - yordam\n"
        "/list_events - tadbirlar ro'yxati\n"
        "/view_event <id> - tadbirni ko'rish\n"
        "/create_event - yangi tadbir yaratish (interaktiv)\n"
        "/join_event <id> - tadbirga qo'shilish\n"
        "/list_resources - resurslar ro'yxati\n"
        "/create_resource - resurs qo'shish (interaktiv)\n"
        "/donate - xayriya qo'shish (interaktiv)\n"
        "/stats - statistik ma'lumotlar\n"
        "/export_events - (admin) tadbirlarni CSV ga eksport qilish\n"
        "/initdb - (admin) DB ni yaratish va sample data qo'shish\n"
    )
    await update.message.reply_text(text)


# -------------------------
# Event creation conversation
# -------------------------


async def create_event_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Yangi tadbir yaratmoqchisan. Iltimos, sarlavhani kiriting:")
    return EV_TITLE


async def create_event_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["ev_title"] = update.message.text.strip()
    await update.message.reply_text("Tavsifni yozing (qisqacha yoki batafsil):")
    return EV_DESC


async def create_event_desc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["ev_desc"] = update.message.text.strip()
    await update.message.reply_text("Joylashuvni kiriting (masalan: Mahalla markazi):")
    return EV_LOCATION


async def create_event_location(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["ev_location"] = update.message.text.strip()
    await update.message.reply_text("Boshlanish vaqtini kiriting (YYYY-MM-DD HH:MM) yoki 'hozir':")
    return EV_START


async def create_event_start_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if text.lower() in ("hozir", "now"):
        start_time = datetime.utcnow().isoformat()
    else:
        try:
            # Try to parse simple format
            start_time = datetime.fromisoformat(text).isoformat()
        except Exception:
            # Try to parse YYYY-MM-DD HH:MM
            try:
                start_time = datetime.strptime(text, "%Y-%m-%d %H:%M").isoformat()
            except Exception:
                await update.message.reply_text("Vaqt formatini tushunmadim. Iltimos YYYY-MM-DD HH:MM yoki 'hozir' deb kiriting.")
                return EV_START
    context.user_data["ev_start"] = start_time
    await update.message.reply_text("Tugash vaqtini kiriting (YYYY-MM-DD HH:MM) yoki bo'sh qoldiring agar yo'q bo'lsa:")
    return EV_END


async def create_event_end_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    if text == "":
        end_time = ""
    elif text.lower() in ("hozir", "now"):
        end_time = datetime.utcnow().isoformat()
    else:
        try:
            end_time = datetime.fromisoformat(text).isoformat()
        except Exception:
            try:
                end_time = datetime.strptime(text, "%Y-%m-%d %H:%M").isoformat()
            except Exception:
                await update.message.reply_text("Vaqt formatini tushunmadim. Iltimos YYYY-MM-DD HH:MM yoki bo'sh qoldiring.")
                return EV_END
    context.user_data["ev_end"] = end_time
    # Save to DB
    conn = get_db_connection()
    try:
        user = update.effective_user
        user_id = get_or_create_user(conn, user.id, user.username, user.full_name)
        eid = insert_event(
            conn,
            context.user_data.get("ev_title", "Untitled"),
            context.user_data.get("ev_desc", ""),
            context.user_data.get("ev_location", ""),
            context.user_data.get("ev_start", ""),
            context.user_data.get("ev_end", ""),
            user_id,
        )
        await update.message.reply_text(f"Tadbir yaratildi (ID: {eid}). /view_event {eid} orqali ko'ring.")
    finally:
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END


async def create_event_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Tadbir yaratish bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()
    return ConversationHandler.END


# -------------------------
# List & view events
# -------------------------


async def list_events_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_db_connection()
    try:
        events = fetch_events(conn, limit=25)
        if not events:
            await update.message.reply_text("Hozircha tadbirlar mavjud emas.")
            return
        lines = []
        for e in events:
            start = e["start_time"] or "noma'lum"
            lines.append(f"{e['id']}. {e['title']} — {start} — {e['location'] or 'joy yo\'q'}")
        txt = "Tadbirlar:\n\n" + "\n".join(lines)
        await update.message.reply_text(txt)
    finally:
        conn.close()


async def view_event_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text("Iltimos, /view_event <id> shaklida tadbir id kiriting.")
        return
    try:
        eid = int(args[0])
    except ValueError:
        await update.message.reply_text("Noto'g'ri id. Iltimos son kiriting.")
        return
    conn = get_db_connection()
    try:
        e = fetch_event_by_id(conn, eid)
        if not e:
            await update.message.reply_text("Bunday tadbir topilmadi.")
            return
        text = (
            f"ID: {e['id']}\n"
            f"Sarlavha: {e['title']}\n"
            f"Tavsif: {e['description'] or '—'}\n"
            f"Joylashuv: {e['location'] or '—'}\n"
            f"Boshlash: {e['start_time'] or '—'}\n"
            f"Tugash: {e['end_time'] or '—'}\n"
            f"Tashkilotchi: {e['author'] or '—'}\n"
        )
        # Add volunteers summary
        volunteers = fetch_volunteers(conn, eid)
        if volunteers:
            vlines = [f"- {v['display_name'] or v['username'] or 'Anonim'}: {v['message'] or ''}" for v in volunteers]
            text += "\nKo'ngillilar:\n" + "\n".join(vlines)
        else:
            text += "\nHozircha ko'ngillilar yo'q."
        # Show inline join button
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Qo'shilaman", callback_data=f"join::{eid}")]])
        await update.message.reply_text(text, reply_markup=keyboard)
    finally:
        conn.close()


# -------------------------
# Join event via command or inline button
# -------------------------


async def join_event_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = context.args
    if not args:
        await update.message.reply_text("Iltimos, /join_event <id> shaklida tadbir id kiriting.")
        return
    try:
        eid = int(args[0])
    except ValueError:
        await update.message.reply_text("Noto'g'ri id.")
        return
    conn = get_db_connection()
    try:
        user = update.effective_user
        uid = get_or_create_user(conn, user.id, user.username, user.full_name)
        add_volunteer(conn, eid, uid, "")
        await update.message.reply_text(f"Siz tadbirga qo'shildingiz (ID: {eid}). Rahmat!")
    finally:
        conn.close()


async def callback_query_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Handle inline button presses. We only handle join::<id> for now.
    """
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if data.startswith("join::"):
        try:
            eid = int(data.split("::", 1)[1])
        except Exception:
            await query.edit_message_text("Noto'g'ri ma'lumot.")
            return
        conn = get_db_connection()
        try:
            user = query.from_user
            uid = get_or_create_user(conn, user.id, user.username, user.full_name)
            # Ask for an optional message (we'll record empty message)
            add_volunteer(conn, eid, uid, "")
            await query.edit_message_text("Siz tadbirga muvaffaqiyatli qo'shildingiz. Rahmat!")
        finally:
            conn.close()


# -------------------------
# Resource creation conversation
# -------------------------


async def create_resource_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Resurs qo'shmoqchisan. Iltimos, resurs sarlavhasini kiriting:")
    return RES_TITLE


async def create_resource_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["res_title"] = update.message.text.strip()
    await update.message.reply_text("Resurs turini kiriting (masalan: oziq-ovqat, boshpana, xizmatlar):")
    return RES_TYPE


async def create_resource_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["res_type"] = update.message.text.strip()
    await update.message.reply_text("Tavsifni yozing:")
    return RES_DESC


async def create_resource_desc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["res_desc"] = update.message.text.strip()
    await update.message.reply_text("Kontakt ma'lumot (telefon, telegram yoki email):")
    return RES_CONTACT


async def create_resource_contact(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["res_contact"] = update.message.text.strip()
    # Save
    conn = get_db_connection()
    try:
        user = update.effective_user
        uid = get_or_create_user(conn, user.id, user.username, user.full_name)
        rid = insert_resource(
            conn,
            context.user_data.get("res_title", "Resource"),
            context.user_data.get("res_type", ""),
            context.user_data.get("res_desc", ""),
            context.user_data.get("res_contact", ""),
            "",  # location optional
            uid,
        )
        await update.message.reply_text(f"Resurs qo'shildi (ID: {rid}). /list_resources orqali ko'rish mumkin.")
    finally:
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END


async def create_resource_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Resurs qo'shish bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()
    return ConversationHandler.END


async def list_resources_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_db_connection()
    try:
        resources = fetch_resources(conn, limit=30)
        if not resources:
            await update.message.reply_text("Hozircha resurslar mavjud emas.")
            return
        lines = []
        for r in resources:
            lines.append(f"{r['id']}. {r['title']} — {r['type']} — Kontakt: {r['contact'] or '—'}")
        await update.message.reply_text("Resurslar:\n\n" + "\n".join(lines))
    finally:
        conn.close()


# -------------------------
# Donation conversation
# -------------------------


async def donate_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Xayriya qo'shmoqchisan. Ismingiz (ixtiyoriy) kiriting yoki bo'sh qoldiring:")
    return DONOR_NAME


async def donate_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["donor_name"] = update.message.text.strip()
    await update.message.reply_text("Summasini kiriting (son):")
    return DON_AMOUNT


async def donate_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    txt = update.message.text.strip()
    try:
        amount = float(txt)
    except Exception:
        await update.message.reply_text("Iltimos, to'g'ri summa kiriting (raqam).")
        return DON_AMOUNT
    context.user_data["don_amount"] = amount
    await update.message.reply_text("To'lov usulini kiriting (naqd, bank, elektron):")
    return DON_METHOD


async def donate_method(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    method = update.message.text.strip()
    context.user_data["don_method"] = method
    # Save donation
    conn = get_db_connection()
    try:
        insert_donation(conn, context.user_data.get("donor_name", "Anonim"), float(context.user_data.get("don_amount", 0.0)), method, "")
        await update.message.reply_text("Xayriyangiz uchun katta rahmat!")
    finally:
        conn.close()
        context.user_data.clear()
    return ConversationHandler.END


async def donate_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Xayriya jarayoni bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    context.user_data.clear()
    return ConversationHandler.END


# -------------------------
# Stats & Export
# -------------------------


async def stats_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_db_connection()
    try:
        stats = get_stats(conn)
        text = (
            f"Statistika:\n"
            f"- Tadbirlar: {stats['events']}\n"
            f"- Resurslar: {stats['resources']}\n"
            f"- Foydalanuvchilar: {stats['users']}\n"
            f"- Umumiy xayriya: {stats['donations']}\n"
        )
        await update.message.reply_text(text)
    finally:
        conn.close()


async def export_events_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Admin-only: export events CSV and send as file.
    """
    user = update.effective_user
    if not is_admin(user.username):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return
    conn = get_db_connection()
    try:
        csv_bytes = export_events_csv(conn)
        bio = io.BytesIO(csv_bytes)
        bio.name = "events_export.csv"
        bio.seek(0)
        await update.message.reply_document(document=InputFile(bio, filename="events_export.csv"), caption="Tadbirlar eksporti")
    finally:
        conn.close()


# -------------------------
# Init DB command (admin only)
# -------------------------


async def initdb_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not is_admin(user.username):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return
    conn = get_db_connection()
    try:
        init_db(conn)
        create_sample_data(conn)
        await update.message.reply_text("Ma'lumotlar bazasi yaratildi va namunaviy ma'lumot qo'shildi.")
    finally:
        conn.close()


# -------------------------
# Search command (simple)
# -------------------------


async def search_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Qidiruv so'rovini yozing (tadbir/resurs/yangilik uchun kalit so'z):")
    return SEARCH_Q


async def search_query_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    q = update.message.text.strip()
    conn = get_db_connection()
    try:
        qlike = f"%{q}%"
        cur = conn.cursor()
        cur.execute(
            "SELECT 'event' as type, id, title, start_time as meta FROM events WHERE title LIKE ? OR description LIKE ? UNION SELECT 'resource', id, title, type FROM resources WHERE title LIKE ? OR description LIKE ? ORDER BY title LIMIT 30",
            (qlike, qlike, qlike, qlike),
        )
        rows = cur.fetchall()
        if not rows:
            await update.message.reply_text("Hech narsa topilmadi.")
            return ConversationHandler.END
        lines = []
        for r in rows:
            lines.append(f"{r['type']}: {r['id']} - {r['title']} ({r['meta'] or ''})")
        await update.message.reply_text("\n".join(lines))
    finally:
        conn.close()
    return ConversationHandler.END


async def search_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Qidiruv bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


# -------------------------
# Admin panel (simple)
# -------------------------


async def admin_panel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not is_admin(user.username):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return
    conn = get_db_connection()
    try:
        stats = get_stats(conn)
        text = (
            f"Admin panel:\n\n"
            f"Foydalanuvchilar: {stats['users']}\n"
            f"Tadbirlar: {stats['events']}\n"
            f"Resurslar: {stats['resources']}\n"
            f"Umumiy xayriya: {stats['donations']}\n\n"
            "Buyruqlar:\n"
            "/export_events - tadbirlarni CSV ga yuklash\n"
            "/initdb - DB ni qayta yaratish (idempotent)\n"
        )
        await update.message.reply_text(text)
    finally:
        conn.close()


# -------------------------
# Error handler
# -------------------------


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Update caused error: %s", context.error)
    # Optionally notify user
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text("Xatolik yuz berdi, iltimos keyinroq qayta urinib ko'ring.")
        except Exception:
            pass


# -------------------------
# Main: build application
# -------------------------


def build_app(token: str) -> Application:
    """
    Build and return the telegram Application (async).
    """
    if not token:
        raise RuntimeError("Telegram bot token not provided. Set TG_TOKEN env variable or BOT_TOKEN in file.")
    app = Application.builder().token(token).build()

    # Command handlers
    app.add_handler(CommandHandler("start", start_handler))
    app.add_handler(CommandHandler("help", help_handler))
    app.add_handler(CommandHandler("list_events", list_events_handler))
    app.add_handler(CommandHandler("view_event", view_event_handler))
    app.add_handler(CommandHandler("join_event", join_event_command))
    app.add_handler(CommandHandler("list_resources", list_resources_handler))
    app.add_handler(CommandHandler("stats", stats_handler))
    app.add_handler(CommandHandler("export_events", export_events_handler))
    app.add_handler(CommandHandler("admin", admin_panel_handler))
    app.add_handler(CommandHandler("initdb", initdb_handler))

    # Conversations
    ev_conv = ConversationHandler(
        entry_points=[CommandHandler("create_event", create_event_start)],
        states={
            EV_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_event_title)],
            EV_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_event_desc)],
            EV_LOCATION: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_event_location)],
            EV_START: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_event_start_time)],
            EV_END: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_event_end_time)],
        },
        fallbacks=[CommandHandler("cancel", create_event_cancel)],
        block=False,
    )
    app.add_handler(ev_conv)

    res_conv = ConversationHandler(
        entry_points=[CommandHandler("create_resource", create_resource_start)],
        states={
            RES_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_resource_title)],
            RES_TYPE: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_resource_type)],
            RES_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_resource_desc)],
            RES_CONTACT: [MessageHandler(filters.TEXT & ~filters.COMMAND, create_resource_contact)],
        },
        fallbacks=[CommandHandler("cancel", create_resource_cancel)],
        block=False,
    )
    app.add_handler(res_conv)

    don_conv = ConversationHandler(
        entry_points=[CommandHandler("donate", donate_start)],
        states={
            DONOR_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, donate_name)],
            DON_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, donate_amount)],
            DON_METHOD: [MessageHandler(filters.TEXT & ~filters.COMMAND, donate_method)],
        },
        fallbacks=[CommandHandler("cancel", donate_cancel)],
        block=False,
    )
    app.add_handler(don_conv)

    search_conv = ConversationHandler(
        entry_points=[CommandHandler("search", search_start)],
        states={SEARCH_Q: [MessageHandler(filters.TEXT & ~filters.COMMAND, search_query_handler)]},
        fallbacks=[CommandHandler("cancel", search_cancel)],
        block=False,
    )
    app.add_handler(search_conv)

    # Callback queries (inline buttons)
    app.add_handler(CallbackQueryHandler(callback_query_handler))

    # Generic message handlers (if needed)
    # app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, generic_message_handler))

    # Error handler
    app.add_error_handler(error_handler)

    logger.info("Application built and handlers registered.")
    return app


# -------------------------
# If run as script: start polling
# -------------------------


def main() -> None:
    token = BOT_TOKEN or os.environ.get("TG_TOKEN")
    if not token:
        print("ERROR: Telegram token not provided. Set TG_TOKEN environment variable or edit BOT_TOKEN in the file.")
        return
    app = build_app(token)
    # Ensure DB exists and has tables
    conn = get_db_connection()
    try:
        init_db(conn)
    finally:
        conn.close()
    # Start the bot (polling)
    logger.info("Starting bot polling...")
    app.run_polling(poll_interval=2.0)


if __name__ == "__main__":
    main()
