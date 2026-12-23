import os
import sys
import json
import html
import math
import time
import asyncio
import random
import sqlite3
import re
import io
import shutil
import zipfile
import hmac
import secrets
import hashlib
import subprocess
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional, List, Tuple
from urllib.parse import quote, unquote, urlparse, parse_qsl

import aiohttp
from aiohttp import web
import qrcode
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    FSInputFile,
    BotCommand,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)
from aiogram.filters import Command
from aiogram.exceptions import TelegramNetworkError
from aiogram.client.default import DefaultBotProperties
from PIL import Image, ImageDraw, ImageFont

from telethon import TelegramClient, functions, types, utils
from telethon.errors import (
    SessionPasswordNeededError,
    ChannelsTooMuchError,
    ChannelInvalidError,
    ChannelPrivateError,
    AuthRestartError,
    ApiIdInvalidError,
    FloodWaitError,
    UsernameInvalidError,
    InviteRequestSentError,
    UserAlreadyParticipantError,
    InviteHashInvalidError,
    InviteHashExpiredError,
    SendCodeUnavailableError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhonePasswordFloodError,
    PeerFloodError,
)
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest, CheckChatInviteRequest

if sys.version_info < (3, 13):
    try:
        from opentele.td import TDesktop
        from opentele.api import UseCurrentSession
        OPENTELE_AVAILABLE = True
    except BaseException:
        TDesktop = None
        UseCurrentSession = None
        OPENTELE_AVAILABLE = False
else:
    TDesktop = None
    UseCurrentSession = None
    OPENTELE_AVAILABLE = False


BASE = os.path.dirname(os.path.abspath(__file__))


def load_env_file(path: str):
    """Load a small .env file without adding another runtime dependency."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8-sig") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, value)


load_env_file(os.path.join(BASE, ".env"))

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CRYPTO_PAY_TOKEN = os.getenv("CRYPTO_PAY_TOKEN", "").strip()
CRYPTO_API = "https://pay.crypt.bot/api"


def _env_int(name: str, default: int) -> int:
    try:
        return int(str(os.getenv(name, "") or default).strip())
    except (TypeError, ValueError):
        return default


# Web version: Telegram Mini App (Wheel of Fortune + detailed statistics).
# Binds to localhost by default; set WEB_PUBLIC_URL to a public HTTPS address
# (Cloudflare Tunnel / reverse proxy / hosting platform) to open it from phones.
WEB_ENABLED = os.getenv("WEB_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
_default_web_host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
WEB_HOST = os.getenv("WEB_HOST", _default_web_host).strip() or _default_web_host
# Hosting platforms (Render, Koyeb, etc.) provide PORT and expect 0.0.0.0.
WEB_PORT = _env_int("WEB_PORT", _env_int("PORT", 8090))
# Public HTTPS address. RENDER_EXTERNAL_URL is filled automatically by Render.
WEB_PUBLIC_URL = (
    os.getenv("WEB_PUBLIC_URL", "").strip()
    or os.getenv("RENDER_EXTERNAL_URL", "").strip()
).rstrip("/")
# Optional: start a free Cloudflare Quick Tunnel on startup and use its HTTPS URL
# as the Mini App address (requires bin/cloudflared(.exe)).
WEB_TUNNEL_AUTOSTART = os.getenv("WEB_TUNNEL_AUTOSTART", "0").strip().lower() in {"1", "true", "yes", "on"}
# Tunnel provider: cloudflare (bin/cloudflared), tunnelmole (Node.js CLI, no account),
# localhostrun (ssh, no account) or auto.
WEB_TUNNEL_PROVIDER = os.getenv("WEB_TUNNEL_PROVIDER", "auto").strip().lower() or "auto"
WEB_INIT_DATA_MAX_AGE = 24 * 3600
# Becomes True once WEB_PUBLIC_URL is known to be reachable (tunnel supervisor sets it).
WEB_PUBLIC_READY = True

ADMIN_IDS = {1077765720}
SUPPORT_CONTACT = "@Haskidobre"
TRIAL_DAYS = 1

# Pricing defaults: `usd` is what the customer pays, `old_usd` is the crossed-out
# base price used to show the bundle discount. Admins change prices at runtime
# via «💰 Цены и тарифы» (stored in the `plan_prices` table); these values are
# only the factory defaults / what the «Сбросить» button restores.
PLANS = {
    1: {"usd": 4, "days": 30},
    2: {"usd": 7, "days": 60, "old_usd": 8},
    3: {"usd": 10, "days": 90, "old_usd": 12},
}
ASSETS = ["USDT", "TON", "BTC", "ETH"]
STALE_ACCOUNT_DAYS = 30
MIN_DELAY_BETWEEN_JOINS = 9
MAX_DELAY_BETWEEN_JOINS = 18
REFERRAL_REWARD_RATE = 0.10
REF_WITHDRAW_ASSET = "USDT"
MIN_REF_WITHDRAW_USD = 10.0
# Referral milestones: activated friends -> bonus subscription days.
REFERRAL_MILESTONES = ((1, 2), (3, 7), (5, 14))
# Daily bonus: subscription hours added for streak day 1, 2, ... (then capped).
DAILY_BONUS_HOURS = (1, 2, 3, 4, 6, 8, 12)
# Wheel of Fortune: one spin per cooldown, prizes are applied instantly.
WHEEL_COOLDOWN_SECONDS = 24 * 3600
WHEEL_PRIZES = (
    {"id": "hours2", "kind": "hours", "value": 2, "weight": 24, "label": "+2 часа", "color": (34, 197, 94)},
    {"id": "hours4", "kind": "hours", "value": 4, "weight": 16, "label": "+4 часа", "color": (59, 130, 246)},
    {"id": "hours8", "kind": "hours", "value": 8, "weight": 8, "label": "+8 часов", "color": (14, 165, 233)},
    {"id": "day1", "kind": "days", "value": 1, "weight": 4, "label": "+1 день", "color": (168, 85, 247)},
    {"id": "balance025", "kind": "balance", "value": 0.25, "weight": 14, "label": "$0.25", "color": (245, 158, 11)},
    {"id": "promo10", "kind": "promo", "value": 10, "weight": 18, "label": "−10%", "color": (239, 68, 68)},
    {"id": "promo15", "kind": "promo", "value": 15, "weight": 8, "label": "−15%", "color": (236, 72, 153)},
    {"id": "hours1", "kind": "hours", "value": 1, "weight": 8, "label": "+1 час", "color": (20, 184, 166)},
)
PROMO_CODE_TTL_SECONDS = 24 * 3600
PROMO_CODE_MIN_PRICE_USD = 0.5
ENGAGEMENT_LOOP_INTERVAL = 300
INVOICE_REMIND_AFTER = 15 * 60
INVOICE_LIFETIME = 3600
BANNER_VERSION = 4
WHEEL_ANIM_VERSION = 1
WHEEL_ANIM_FRAMES = 22
DEFAULT_BROADCAST_DELAY = 3
MIN_BROADCAST_DELAY = 1
MAX_BROADCAST_DELAY = 3600
DEFAULT_BROADCAST_DELAY_MINUTES = 1
MIN_BROADCAST_DELAY_MINUTES = 1
MAX_BROADCAST_DELAY_MINUTES = 1440
DEFAULT_DM_BROADCAST_DELAY = 60
MIN_DM_BROADCAST_DELAY = 5
MAX_DM_BROADCAST_DELAY = 86400
MAX_DM_TARGETS = 5000
ADD_FOLDER_BATCH_SIZE = 100
ADD_FOLDER_TITLE_PREFIX = "ADD"
PAYMENTS_POLL_INTERVAL = 20
MAX_AUTO_FLOOD_WAIT = 1800
MAX_BROADCAST_FLOOD_WAIT = 900

CODE_RESEND_COOLDOWN = 45
CODE_MAX_RESENDS = 5
CODE_NEW_REQUEST_MIN_INTERVAL = 15 * 60
CODE_REQUEST_WINDOW = 60 * 60
CODE_MAX_REQUESTS_PER_WINDOW = 3
MIN_SCHEDULE_DELAY_MINUTES = 1
MAX_SCHEDULE_DELAY_MINUTES = 7 * 24 * 60

DATA_DIR = os.path.join(BASE, "data")
ACCOUNTS_DIR = os.path.join(BASE, "accounts")
LOGS_DIR = os.path.join(BASE, "logs")
ASSETS_DIR = os.path.join(DATA_DIR, "assets")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(ACCOUNTS_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)
os.makedirs(ASSETS_DIR, exist_ok=True)

DB_PATH = os.path.join(DATA_DIR, "bot.db")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
INSTANCE_LOCK_PATH = os.path.join(DATA_DIR, "bot-instance.lock")


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=30000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def single_instance_lock(path: str = INSTANCE_LOCK_PATH):
    """Keep two polling processes from splitting one in-memory login flow."""
    lock_file = open(path, "a+b")
    if os.path.getsize(path) == 0:
        lock_file.write(b"0")
        lock_file.flush()
    lock_file.seek(0)

    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError):
        lock_file.close()
        raise RuntimeError(
            "Бот уже запущен в другом окне. Закрой старый экземпляр перед повторным запуском."
        ) from None

    try:
        yield
    finally:
        try:
            lock_file.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        finally:
            lock_file.close()


def ensure_column(conn, table: str, col: str, col_def: str):
    cur = conn.execute(f"PRAGMA table_info({table})")
    cols = [r[1] for r in cur.fetchall()]
    if col not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def init_db():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY
            );

            CREATE TABLE IF NOT EXISTS subs (
                user_id INTEGER PRIMARY KEY,
                expire_ts INTEGER DEFAULT 0,
                trial_used INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                phone TEXT,
                session_path TEXT
            );

            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                phone TEXT,
                level TEXT,
                message TEXT,
                ts INTEGER
            );

            CREATE TABLE IF NOT EXISTS invoices (
                invoice_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                days INTEGER,
                usd INTEGER,
                asset TEXT,
                status TEXT,
                created_ts INTEGER
            );

            CREATE TABLE IF NOT EXISTS broadcast_settings (
                user_id INTEGER PRIMARY KEY,
                message_text TEXT DEFAULT '',
                image_path TEXT DEFAULT '',
                delay_seconds INTEGER DEFAULT 3
            );

            CREATE TABLE IF NOT EXISTS broadcast_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                phone TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                target_groups INTEGER NOT NULL DEFAULT 0,
                sent INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                skipped_private INTEGER NOT NULL DEFAULT 0,
                skipped_other INTEGER NOT NULL DEFAULT 0,
                started_ts INTEGER NOT NULL DEFAULT 0,
                finished_ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS scheduled_broadcasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                phone TEXT NOT NULL,
                run_at INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled',
                created_ts INTEGER NOT NULL DEFAULT 0,
                updated_ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS dm_broadcast_settings (
                user_id INTEGER PRIMARY KEY,
                message_text TEXT DEFAULT '',
                image_path TEXT DEFAULT '',
                delay_seconds INTEGER DEFAULT 60,
                usernames_json TEXT DEFAULT '[]',
                source_file_name TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS dm_broadcast_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                phone TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'running',
                target_users INTEGER NOT NULL DEFAULT 0,
                sent INTEGER NOT NULL DEFAULT 0,
                failed INTEGER NOT NULL DEFAULT 0,
                started_ts INTEGER NOT NULL DEFAULT 0,
                finished_ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS ref_withdrawals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount_usd REAL DEFAULT 0,
                asset TEXT DEFAULT '',
                amount_asset TEXT DEFAULT '',
                check_id INTEGER,
                check_url TEXT DEFAULT '',
                status TEXT DEFAULT 'created',
                created_ts INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS subscription_jobs (
                user_id INTEGER NOT NULL,
                phone TEXT NOT NULL,
                links_json TEXT NOT NULL DEFAULT '[]',
                current_index INTEGER NOT NULL DEFAULT 0,
                done_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'stopped',
                retry_after_ts INTEGER NOT NULL DEFAULT 0,
                updated_ts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, phone)
            );

            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                created_ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS daily_bonus (
                user_id INTEGER PRIMARY KEY,
                last_claim_date TEXT DEFAULT '',
                streak INTEGER DEFAULT 0,
                total_hours INTEGER DEFAULT 0,
                last_bonus_hours INTEGER DEFAULT 0,
                last_claim_ts INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS notifications (
                user_id INTEGER NOT NULL,
                kind TEXT NOT NULL,
                ref TEXT NOT NULL DEFAULT '',
                ts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, kind, ref)
            );

            CREATE TABLE IF NOT EXISTS plan_prices (
                months INTEGER PRIMARY KEY,
                usd REAL NOT NULL,
                old_usd REAL NOT NULL DEFAULT 0,
                updated_ts INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS wheel_spins (
                user_id INTEGER PRIMARY KEY,
                last_spin_ts INTEGER NOT NULL DEFAULT 0,
                spins_count INTEGER NOT NULL DEFAULT 0,
                last_prize_id TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS promo_codes (
                code TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                percent INTEGER NOT NULL,
                expires_ts INTEGER NOT NULL,
                used_ts INTEGER NOT NULL DEFAULT 0,
                created_ts INTEGER NOT NULL DEFAULT 0,
                source TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS promo_selected (
                user_id INTEGER PRIMARY KEY,
                code TEXT NOT NULL,
                ts INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS web_tokens (
                user_id INTEGER PRIMARY KEY,
                token TEXT UNIQUE NOT NULL,
                created_ts INTEGER NOT NULL DEFAULT 0,
                last_used_ts INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        ensure_column(c, "users", "created_ts", "INTEGER")
        ensure_column(c, "users", "lang", "TEXT DEFAULT 'ru'")
        ensure_column(c, "users", "username", "TEXT")
        ensure_column(c, "users", "first_name", "TEXT")
        ensure_column(c, "users", "last_name", "TEXT")
        ensure_column(c, "users", "referrer_id", "INTEGER")
        ensure_column(c, "users", "ref_balance_usd", "REAL DEFAULT 0")
        ensure_column(c, "users", "ref_total_earned_usd", "REAL DEFAULT 0")
        ensure_column(c, "users", "ref_withdrawn_usd", "REAL DEFAULT 0")
        ensure_column(c, "users", "last_seen_ts", "INTEGER DEFAULT 0")
        ensure_column(c, "users", "ref_bonus_level", "INTEGER DEFAULT 0")
        ensure_column(c, "subs", "expire_ts", "INTEGER DEFAULT 0")
        ensure_column(c, "subs", "trial_used", "INTEGER DEFAULT 0")
        ensure_column(c, "invoices", "created_ts", "INTEGER")
        ensure_column(c, "invoices", "paid_ts", "INTEGER DEFAULT 0")
        ensure_column(c, "invoices", "reward_given", "INTEGER DEFAULT 0")
        ensure_column(c, "invoices", "pay_url", "TEXT DEFAULT ''")
        ensure_column(c, "invoices", "promo_code", "TEXT DEFAULT ''")
        c.execute("CREATE INDEX IF NOT EXISTS idx_logs_user_level ON logs(user_id, level)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_invoices_user_status ON invoices(user_id, status)")
        ensure_column(c, "accounts", "created_ts", "INTEGER")
        ensure_column(c, "accounts", "last_used_ts", "INTEGER")
        ensure_column(c, "accounts", "proxy_url", "TEXT DEFAULT ''")
        ensure_column(c, "broadcast_settings", "delay_seconds", f"INTEGER DEFAULT {DEFAULT_BROADCAST_DELAY}")
        ensure_column(c, "dm_broadcast_settings", "delay_seconds", f"INTEGER DEFAULT {DEFAULT_DM_BROADCAST_DELAY}")
        ensure_column(c, "dm_broadcast_settings", "usernames_json", "TEXT DEFAULT '[]'")
        ensure_column(c, "dm_broadcast_settings", "source_file_name", "TEXT DEFAULT ''")
        for admin_id in list(ADMIN_IDS):
            c.execute(
                "INSERT OR IGNORE INTO admins (user_id, created_ts) VALUES (?,?)",
                (admin_id, now_ts()),
            )
        ADMIN_IDS.update(int(row["user_id"]) for row in c.execute("SELECT user_id FROM admins"))


def now_ts() -> int:
    return int(time.time())


def humanize_wait(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if hours:
        parts.append(f"{hours} ч")
    if minutes:
        parts.append(f"{minutes} мин")
    if secs and not hours:
        parts.append(f"{secs} сек")
    return " ".join(parts) if parts else "0 сек"


def fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def get_or_create_web_token(uid: int) -> str:
    """Return a stable personal web token for the user (created on first use)."""
    uid = int(uid)
    with db() as c:
        row = c.execute("SELECT token FROM web_tokens WHERE user_id=?", (uid,)).fetchone()
        if row and row["token"]:
            return str(row["token"])
        token = secrets.token_urlsafe(32)
        c.execute(
            """
            INSERT INTO web_tokens (user_id, token, created_ts, last_used_ts)
            VALUES (?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
                token=excluded.token,
                created_ts=excluded.created_ts,
                last_used_ts=0
            """,
            (uid, token, now_ts(), 0),
        )
        return token


def get_uid_by_web_token(token: str) -> Optional[int]:
    token = str(token or "").strip()
    if len(token) < 20 or len(token) > 128:
        return None
    with db() as c:
        row = c.execute(
            "SELECT user_id, token, COALESCE(last_used_ts, 0) AS last_used_ts FROM web_tokens WHERE token=?",
            (token,),
        ).fetchone()
        if not row:
            return None
        if not hmac.compare_digest(str(row["token"]), token):
            return None
        now = now_ts()
        if int(row["last_used_ts"] or 0) < now - 300:
            c.execute(
                "UPDATE web_tokens SET last_used_ts=? WHERE user_id=?",
                (now, int(row["user_id"])),
            )
        return int(row["user_id"])


def web_base_url() -> str:
    return WEB_PUBLIC_URL or f"http://127.0.0.1:{WEB_PORT}"


def web_is_public_https() -> bool:
    return bool(WEB_PUBLIC_READY) and str(WEB_PUBLIC_URL or "").lower().startswith("https://")


def web_mini_app_url(tab: str = "wheel") -> str:
    """Static HTTPS Mini App URL (auth comes from Telegram initData)."""
    tab = tab if tab in {"wheel", "stats"} else "wheel"
    if not web_is_public_https():
        return ""
    return f"{WEB_PUBLIC_URL}/app?tab={tab}"


def web_app_url(uid: int, tab: str = "wheel") -> str:
    tab = tab if tab in {"wheel", "stats"} else "wheel"
    try:
        token = get_or_create_web_token(uid)
    except Exception:
        return f"{web_base_url()}/"
    return f"{web_base_url()}/app?t={quote(token)}&tab={tab}"


def web_url_button(uid: int, text: str, tab: str = "wheel") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=web_app_url(uid, tab))


def web_launch_button(uid: int, text: str, tab: str = "wheel") -> InlineKeyboardButton:
    """Blue Mini App button (web_app) when a public HTTPS URL is set, else personal link."""
    mini_url = web_mini_app_url(tab)
    if mini_url:
        return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=mini_url))
    return InlineKeyboardButton(text=text, url=web_app_url(uid, tab))


def web_launch_text(uid: int, app_ru: str, app_en: str, web_ru: str, web_en: str) -> str:
    en = get_user_lang(uid) == "en"
    if web_is_public_https():
        return app_en if en else app_ru
    return web_en if en else web_ru


def validate_telegram_init_data(
    init_data: str,
    max_age: int = WEB_INIT_DATA_MAX_AGE,
    now: Optional[int] = None,
) -> Optional[dict]:
    """Validate Telegram Mini App initData (HMAC-SHA256 over all fields except `hash`)."""
    raw = str(init_data or "").strip()
    if not raw or len(raw) > 8192:
        return None
    token = str(BOT_TOKEN or "").strip()
    if not token:
        return None
    try:
        pairs = parse_qsl(raw, keep_blank_values=True)
    except Exception:
        return None
    data = {}
    for key, value in pairs:
        if key in data:
            return None
        data[key] = value
    received_hash = str(data.pop("hash", "") or "").strip().lower()
    if len(received_hash) != 64:
        return None
    try:
        check_string = "\n".join(f"{key}={data[key]}" for key in sorted(data))
        secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
        expected = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    except Exception:
        return None
    if not hmac.compare_digest(expected, received_hash):
        return None
    try:
        auth_date = int(str(data.get("auth_date", "0")))
        user = json.loads(data.get("user", "{}"))
        uid = int(user.get("id", 0))
    except Exception:
        return None
    if not isinstance(user, dict) or uid <= 0:
        return None
    ts = now_ts() if now is None else int(now)
    if auth_date <= 0 or auth_date > ts + 300 or ts - auth_date > max_age:
        return None
    user["id"] = uid
    return user


def wheel_color_hex(color) -> str:
    try:
        r, g, b = int(color[0]), int(color[1]), int(color[2])
    except Exception:
        r, g, b = 99, 102, 241
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, r)),
        max(0, min(255, g)),
        max(0, min(255, b)),
    )


def log_event(uid: int, phone: Optional[str], level: str, msg: str):
    ts = now_ts()
    p = phone or "-"
    with db() as c:
        c.execute(
            "INSERT INTO logs (user_id, phone, level, message, ts) VALUES (?,?,?,?,?)",
            (uid, p, level, msg, ts),
        )


def login_code_request_pause(phone: str, current_ts: Optional[int] = None) -> int:
    """Return a local safety pause that survives login/session restarts.

    Telegram may acknowledge repeated auth.sendCode calls while silently
    suppressing the service-chat message.  Keep fresh requests far enough
    apart and cap the rolling hourly count so restarting the flow cannot
    accidentally extend that suppression.
    """
    current_ts = now_ts() if current_ts is None else int(current_ts)
    window_start = current_ts - CODE_REQUEST_WINDOW
    with db() as c:
        rows = c.execute(
            """
            SELECT ts
            FROM logs
            WHERE phone=? AND level='AUTH_CODE_SENT' AND ts>?
            ORDER BY ts ASC
            """,
            (phone, window_start),
        ).fetchall()

    sent_times = [int(row["ts"]) for row in rows]
    if not sent_times:
        return 0

    wait_seconds = max(0, sent_times[-1] + CODE_NEW_REQUEST_MIN_INTERVAL - current_ts)
    if len(sent_times) >= CODE_MAX_REQUESTS_PER_WINDOW:
        # Wait until enough old requests leave the rolling window so fewer
        # than CODE_MAX_REQUESTS_PER_WINDOW remain.
        limiting_index = len(sent_times) - CODE_MAX_REQUESTS_PER_WINDOW
        wait_seconds = max(
            wait_seconds,
            sent_times[limiting_index] + CODE_REQUEST_WINDOW - current_ts,
        )
    return max(0, int(wait_seconds))


def load_settings():
    if not os.path.exists(SETTINGS_PATH):
        return {"api_id": None, "api_hash": None}
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {"api_id": None, "api_hash": None}
    except (OSError, ValueError):
        return {"api_id": None, "api_hash": None}


def save_settings(api_id, api_hash):
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump({"api_id": api_id, "api_hash": api_hash}, f)


settings = load_settings()
API_ID = os.getenv("TELEGRAM_API_ID") or settings.get("api_id")
API_HASH = os.getenv("TELEGRAM_API_HASH") or settings.get("api_hash")

bot = Bot(BOT_TOKEN or "0000000000:placeholder", default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()

clients = {}
pending_add = {}
pending_sub = {}
stop_flags = {}
progress = {}
broadcast_progress = {}
admin_broadcast_progress = {}
stats_boxes = {}
subscription_tasks = {}
subscription_states = {}
broadcast_tasks = {}
broadcast_stop_flags = {}
scheduled_broadcast_tasks = {}
dm_broadcast_progress = {}
dm_broadcast_tasks = {}
dm_broadcast_stop_flags = {}
pending_broadcast_text = set()
pending_broadcast_image = set()
pending_broadcast_delay = set()
pending_broadcast_schedule = set()
pending_broadcast_schedule_account = {}
pending_dm_broadcast_text = set()
pending_dm_broadcast_image = set()
pending_dm_broadcast_delay = set()
pending_dm_username_file = set()
pending_proxy = {}
pending_admin_broadcast_text = set()
pending_admin_sub_action = {}
pending_admin_price = {}
pending_promo_code = set()
qr_login_tasks = {}
admin_user_broadcast_tasks = {}
ref_withdraw_in_progress = set()
bot_username_cache = None

SUBSCRIPTION_LOG_LEVELS = {
    "QUEUE",
    "START",
    "JOIN_OK",
    "JOIN_FAIL",
    "FLOOD_WAIT",
    "SLEEP",
    "STOP",
    "DONE",
    "CRASH",
    "SESSION_ERROR",
}

WELCOME_TEXT = (
    "👋 Привет! Добро пожаловать в бота для работы с аккаунтами и чатами.\n\n"
    "✨ Здесь ты можешь:\n"
    "• ➕ добавить аккаунт\n"
    "• 🚀 запускать вход в чаты по списку ссылок\n"
    "• 📊 следить за статистикой\n"
    "• 📣 делать рассылку по чатам\n"
    "• 📁 собирать ADD-папки из уже вступленных чатов\n\n"
    "Нажми <b>«📂 Меню»</b> ниже и выбери, что хочешь сделать 😊"
)
WELCOME_TEXT = (
    "👋 <b>Привет!</b>\n"
    "Это удобный бот для работы с аккаунтами, чатами и рассылками.\n\n"
    "Что можно сделать:\n"
    "• добавить аккаунт\n"
    "• запускать вход в чаты по ссылкам\n"
    "• собирать ADD-папки\n"
    "• делать рассылку по чатам\n"
    "• смотреть статистику и логи\n\n"
    "Нажми <b>«📂 Меню»</b> ниже и выбери нужный раздел."
)

MENU_TEXT = (
    "🧭 <b>Главное меню</b>"
)

BROADCAST_TEXT_TEMPLATE = (
    "📣 <b>Рассылка по чатам</b>\n"
    "Настрой сообщение и запусти рассылку с выбранного аккаунта.\n\n"
    "Текст: <b>{text_status}</b>\n"
    "Картинка: <b>{img_status}</b>\n"
    "Задержка: <b>{delay}</b>"
)

SUPPORT_TEXT = (
    "🆘 <b>Поддержка</b>\n"
    f"Если что-то не работает, напиши сюда: {SUPPORT_CONTACT}\n\n"
    "Лучше сразу приложить скрин и коротко описать, на каком шаге появилась проблема."
)


def menu_caption(uid: int) -> str:
    sub_text = "активна" if sub_active(uid) else "не активна"
    accounts_count = len(list_accounts(uid))
    return (
        f"{MENU_TEXT}\n\n"
        f"Подписка: <b>{sub_text}</b>\n"
        f"Аккаунтов добавлено: <b>{accounts_count}</b>"
    )


def resolve_ui_font(size: int, bold: bool = False):
    candidates = []
    win_dir = os.environ.get("WINDIR", r"C:\Windows")
    fonts_dir = os.path.join(win_dir, "Fonts")
    if bold:
        candidates.extend(["arialbd.ttf", "seguisb.ttf", "segoeuib.ttf"])
    candidates.extend(["arial.ttf", "segoeui.ttf", "tahoma.ttf"])
    for name in candidates:
        path = os.path.join(fonts_dir, name)
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    # Linux / cloud hosting fallbacks (the Dockerfile installs fonts-dejavu-core).
    linux_dirs = (
        "/usr/share/fonts/truetype/dejavu",
        "/usr/share/fonts/dejavu",
        "/usr/share/fonts/truetype/liberation",
        "/usr/share/fonts/truetype/noto",
        "/usr/share/fonts",
    )
    linux_bold = ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf")
    linux_regular = ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf")
    linux_names = list(linux_bold if bold else linux_regular) + list(linux_regular)
    for directory in linux_dirs:
        for name in linux_names:
            path = os.path.join(directory, name)
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size=size)
                except Exception:
                    continue
    return ImageFont.load_default()


def wrap_banner_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    words = (text or "").split()
    if not words:
        return [""]
    lines = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if draw.textlength(candidate, font=font) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def ensure_banner_asset(name: str, title: str, subtitle: str, accent: Tuple[int, int, int]) -> str:
    path = os.path.join(ASSETS_DIR, f"{name}_v{BANNER_VERSION}.png")
    if os.path.exists(path):
        return path

    width, height = 1280, 720
    image = Image.new("RGB", (width, height), (245, 247, 250))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((50, 50, width - 50, height - 50), radius=42, fill=(255, 255, 255))
    draw.rounded_rectangle((80, 80, width - 80, 210), radius=34, fill=accent)
    draw.ellipse((900, 260, 1180, 540), fill=tuple(min(255, c + 25) for c in accent))
    draw.ellipse((980, 180, 1210, 410), fill=tuple(max(0, c - 15) for c in accent))
    draw.rounded_rectangle((90, 260, 760, 620), radius=34, fill=(248, 250, 252))

    title_font = resolve_ui_font(54, bold=True)
    subtitle_font = resolve_ui_font(28)
    chip_font = resolve_ui_font(24, bold=True)

    draw.text((120, 120), title, font=title_font, fill=(255, 255, 255))

    subtitle_lines = wrap_banner_text(draw, subtitle, subtitle_font, 600)
    y = 300
    for line in subtitle_lines[:5]:
        draw.text((130, y), line, font=subtitle_font, fill=(31, 41, 55))
        y += 48

    chip_specs = [
        ((820, 430, 1120, 500), "Быстрая навигация"),
        ((820, 520, 1120, 590), "Удобное меню"),
    ]
    for rect, chip_text in chip_specs:
        draw.rounded_rectangle(rect, radius=24, fill=(255, 255, 255))
        draw.text((rect[0] + 24, rect[1] + 18), chip_text, font=chip_font, fill=(17, 24, 39))

    image.save(path, "PNG")
    return path


# Every menu button gets its own picture card. `title, subtitle, accent, icon`.
UI_BANNERS = {
    "welcome": ("Добро пожаловать", "Аккаунты, чаты, рассылка и статистика в одном месте.", (14, 116, 144), "👋"),
    "menu": ("Главное меню", "Выбирай нужный раздел и запускай работу без лишних шагов.", (32, 84, 147), "🧭"),
    "billing": ("Подписка", "Покупка подписки, пробный доступ и реферальная программа.", (37, 99, 235), "💳"),
    "accounts": ("Аккаунты", "Добавление аккаунтов, API и управление сессиями.", (8, 145, 178), "➕"),
    "actions": ("Запуск и чаты", "Старт задач, продолжение, стоп, ADD-папки и работа с чатами.", (22, 163, 74), "🚀"),
    "tools": ("Сервис", "Рассылка, статистика, поддержка и вспомогательные разделы.", (124, 58, 237), "🛠"),
    "admin": ("Админ-раздел", "Выдача подписки, рассылка пользователям и админ-инструменты.", (217, 119, 6), "🛠"),
    "broadcast": ("Рассылка", "Быстрая настройка текста, картинки и времени между отправками.", (21, 128, 61), "📣"),
    "support": ("Поддержка", "Если что-то пошло не так, здесь легко понять, куда писать.", (180, 83, 9), "🆘"),
    "referral": ("Реферальная программа", "Следи за балансом, приглашёнными пользователями и выводом в CryptoBot.", (109, 40, 217), "🎁"),
    "stats": ("Статистика", "Задачи, аккаунты и результаты в реальном времени.", (14, 116, 144), "📊"),
    "stats_full": ("Подробная статистика", "Аккаунты, вступления, рассылки, колесо и рефералы одним экраном.", (14, 116, 144), "📈"),
    "web": ("Веб-версия", "Анимированное колесо фортуны и статистика прямо в браузере.", (124, 58, 237), "🌐"),
    "language": ("Язык", "Выбор языка интерфейса.", (32, 84, 147), "🌐"),
    "bonus": ("Бонус дня", "Ежедневный бонус часов к подписке и серия дней.", (180, 83, 9), "🎁"),
    "profile": ("Профиль", "Твои результаты, уровень и достижения.", (124, 58, 237), "🏆"),
    "pricing": ("Тарифы и подписка", "Выбери срок и валюту — доступ активируется сразу после оплаты.", (37, 99, 235), "💎"),
    "my_sub": ("Моя подписка", "Статус доступа, срок действия и быстрые действия.", (29, 78, 216), "👤"),
    "trial": ("Пробный доступ", "24 часа бесплатно: оцени все возможности бота.", (16, 185, 129), "🎁"),
    "wheel": ("Колесо фортуны", "Крути раз в день и выигрывай часы, дни и промокоды.", (219, 39, 119), "🎰"),
    "wheel_result": ("Подарок из колеса", "Твой приз уже начислен — забирай бонус.", (219, 39, 119), "🎉"),
    "promo": ("Промокод", "Введи код из колеса фортуны и получи скидку на подписку.", (225, 29, 72), "🎟"),
    "plan": ("Выбор тарифа", "Подробности тарифа и выбор валюты для оплаты.", (37, 99, 235), "⭐"),
    "invoice": ("Оплата подписки", "Счёт создан. После оплаты доступ активируется автоматически.", (5, 150, 105), "🧾"),
    "withdraw": ("Вывод средств", "Реферальный баланс и чеки CryptoBot.", (109, 40, 217), "💸"),
    "auth_phone": ("Добавление аккаунта", "Введи номер телефона или войди по QR — код придёт в Telegram.", (8, 145, 178), "📞"),
    "auth_code": ("Код подтверждения", "Введи код кнопками или отправь его сообщением в чат.", (14, 116, 144), "🔐"),
    "auth_help": ("Где искать код", "Подсказка, в каком чате Telegram появился код входа.", (217, 119, 6), "🔎"),
    "auth_qr": ("Вход по QR", "Отсканируй код в Telegram — без SMS и ожидания.", (79, 70, 229), "📷"),
    "auth_2fa": ("Пароль 2FA", "Облачный пароль Telegram для защиты аккаунта.", (100, 116, 139), "🔑"),
    "api": ("Настройки API", "Telegram API_ID и API_HASH для работы аккаунтов.", (71, 85, 105), "⚙️"),
    "logs": ("Логи аккаунта", "Выбери аккаунт — выгрузка лога придёт файлом.", (14, 116, 144), "📄"),
    "delete_account": ("Удаление аккаунта", "Выбери аккаунт, который нужно убрать из бота.", (185, 28, 28), "🗑"),
    "health": ("Проверка аккаунтов", "Проверка сессий, групп и прокси по всем аккаунтам.", (13, 148, 136), "🩺"),
    "proxy": ("Прокси аккаунтов", "У каждого аккаунта может быть свой персональный прокси.", (8, 145, 178), "🌐"),
    "prune": ("Очистка сессий", "Удаление аккаунтов без файла сессии — безопасно для остальных.", (71, 85, 105), "🧹"),
    "start_join": ("Запуск входа", "Выбери аккаунт и отправь список ссылок на чаты.", (22, 163, 74), "🚀"),
    "folders": ("ADD-папки", "Собери папки из чатов, куда уже вступил аккаунт.", (21, 128, 61), "📁"),
    "stop": ("Остановка задач", "Выбери аккаунт, чтобы остановить текущую задачу.", (185, 28, 28), "⛔"),
    "resume": ("Продолжение задач", "Выбери аккаунт, чтобы продолжить остановленную задачу.", (22, 163, 74), "▶️"),
    "clear": ("Очистка чатов", "Выбери аккаунт, чтобы выйти из всех чатов.", (185, 28, 28), "🗑"),
    "select_account": ("Выбор аккаунта", "Выбери аккаунт из списка ниже.", (32, 84, 147), "👤"),
    "broadcast_mode": ("Рассылка", "Выбери, куда отправлять сообщения: в чаты или в личку.", (21, 128, 61), "📣"),
    "broadcast_chats": ("Рассылка по чатам", "Текст, картинка, задержка и отложенный запуск.", (21, 128, 61), "💬"),
    "broadcast_dm": ("Рассылка в личные сообщения", "Загрузи список юзернеймов и запусти рассылку в ЛС.", (37, 99, 235), "👤"),
    "br_text": ("Текст рассылки", "Отправь сообщение, которое получат чаты.", (21, 128, 61), "✏️"),
    "br_image": ("Картинка рассылки", "Пришли одно фото для сообщения.", (21, 128, 61), "🖼"),
    "br_delay": ("Задержка рассылки", "Интервал между сообщениями для защиты от лимитов.", (21, 128, 61), "⏱"),
    "br_preview": ("Предпросмотр", "Проверь макет сообщения в Избранном.", (21, 128, 61), "👁"),
    "br_audience": ("Проверка охвата", "Узнай, сколько чатов получит сообщение.", (21, 128, 61), "🎯"),
    "br_history": ("История рассылок", "Последние запуски, статусы и результаты.", (21, 128, 61), "📈"),
    "br_start": ("Запуск рассылки", "Выбери аккаунт для отправки сообщения.", (22, 163, 74), "▶️"),
    "br_stop": ("Остановка рассылки", "Выбери аккаунт, чтобы остановить рассылку.", (185, 28, 28), "⛔"),
    "br_schedule": ("Отложенный запуск", "Запусти рассылку через заданное время или окно.", (21, 128, 61), "🗓"),
    "dm_file": ("Юзернеймы для ЛС", "Пришли .txt или .csv со списком получателей.", (37, 99, 235), "📄"),
    "dm_text": ("Текст для ЛС", "Отправь текст личной рассылки.", (37, 99, 235), "✏️"),
    "dm_image": ("Картинка для ЛС", "Пришли фото для личной рассылки.", (37, 99, 235), "🖼"),
    "dm_delay": ("Интервал для ЛС", "Пауза между личными сообщениями.", (37, 99, 235), "⏱"),
    "dm_preview": ("Предпросмотр ЛС", "Проверь сообщение в Избранном.", (37, 99, 235), "👁"),
    "dm_start": ("Запуск рассылки в ЛС", "Выбери аккаунт для отправки.", (22, 163, 74), "▶️"),
    "dm_stop": ("Остановка рассылки в ЛС", "Выбери аккаунт, чтобы остановить задачу.", (185, 28, 28), "⛔"),
    "prices": ("Цены и тарифы", "Меняй цены и скидки — пользователи увидят их сразу.", (180, 83, 9), "💰"),
    "price_edit": ("Редактирование цены", "Новая цена или старая зачёркнутая цена тарифа.", (180, 83, 9), "✏️"),
    "overview": ("Сводка по боту", "Пользователи, подписки, конверсия и выручка.", (217, 119, 6), "📈"),
    "admin_help": ("Админ-панель", "Команды и быстрые действия администратора.", (217, 119, 6), "🛠"),
    "admin_grant": ("Выдать подписку", "Укажи пользователя и количество дней.", (22, 163, 74), "📄"),
    "admin_revoke": ("Забрать подписку", "Укажи пользователя, у которого нужно снять доступ.", (185, 28, 28), "🧾"),
    "admin_broadcast": ("Рассылка пользователям", "Отправь сообщение всем, кто запускал бота.", (217, 119, 6), "📨"),
}

UI_EMOJI_FONTS = ("seguiemj.ttf", "seguisym.ttf")


def _ui_icon_font(size: int):
    fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in UI_EMOJI_FONTS:
        candidate = os.path.join(fonts_dir, name)
        if os.path.exists(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return resolve_ui_font(size, bold=True)


def _fit_banner_font(draw: ImageDraw.ImageDraw, text: str, max_width: int, start: int, minimum: int, bold: bool = True):
    size = start
    while size > minimum:
        font = resolve_ui_font(size, bold=bold)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 2
    return resolve_ui_font(minimum, bold=bold)


def ensure_banner_asset_compact(
    name: str,
    title: str,
    subtitle: str,
    accent: Tuple[int, int, int],
    icon: str = "✨",
) -> str:
    """Generate a bright feature-card banner for one menu button."""
    path = os.path.join(ASSETS_DIR, f"{name}_v{BANNER_VERSION}_compact.png")
    if os.path.exists(path):
        return path

    width, height = 1280, 720
    top = tuple(max(0, min(255, int(c * 0.78 + 10))) for c in accent)
    bottom = (9, 14, 28)
    image = Image.new("RGB", (width, height), bottom)
    base_draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / float(height - 1)
        base_draw.line(
            [(0, y), (width, y)],
            fill=tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3)),
        )

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    light = tuple(min(255, c + 55) for c in accent)
    draw.ellipse((900, -220, 1540, 420), fill=light + (34,))
    draw.ellipse((-240, 380, 420, 1040), fill=light + (26,))
    draw.ellipse((1020, 470, 1320, 770), fill=(255, 255, 255, 18))
    for point in ((1180, 150), (1110, 220), (1215, 280), (1045, 620), (1150, 670)):
        draw.ellipse((point[0], point[1], point[0] + 12, point[1] + 12), fill=(255, 255, 255, 80))

    # Large icon tile on the left.
    draw.rounded_rectangle((86, 190, 416, 520), radius=70, fill=(255, 255, 255, 30), outline=(255, 255, 255, 96), width=4)
    icon_font = _ui_icon_font(176)
    try:
        draw.text((251, 355), icon, font=icon_font, fill=(255, 255, 255, 255), anchor="mm")
    except Exception:
        draw.text((150, 270), icon[:1] or "★", font=resolve_ui_font(140, bold=True), fill=(255, 255, 255, 255))

    pill = (462, 166, 672, 220)
    draw.rounded_rectangle(pill, radius=27, fill=light + (230,))
    pill_font = resolve_ui_font(24, bold=True)
    draw.text((pill[0] + 26, pill[1] + 13), "JOINFLOW", font=pill_font, fill=(8, 15, 30, 255))

    title_font = _fit_banner_font(draw, title, 720, 72, 40, bold=True)
    draw.text((462, 258), title, font=title_font, fill=(255, 255, 255, 255))

    subtitle_font = resolve_ui_font(30)
    subtitle_lines = wrap_banner_text(draw, subtitle, subtitle_font, 720)
    subtitle_y = 368 if len(title) <= 22 else 380
    for line in subtitle_lines[:4]:
        draw.text((462, subtitle_y), line, font=subtitle_font, fill=(226, 232, 240, 255))
        subtitle_y += 46

    chip = (462, 600, 850, 662)
    draw.rounded_rectangle(chip, radius=31, fill=(255, 255, 255, 34), outline=(255, 255, 255, 70), width=2)
    draw.text((chip[0] + 28, chip[1] + 17), "Нажми кнопку ниже  👇", font=resolve_ui_font(27, bold=True), fill=(255, 255, 255, 240))

    footer_font = resolve_ui_font(22)
    draw.text((1030, 668), "JoinFlow • Telegram-автоматизация", font=footer_font, fill=(255, 255, 255, 150))

    result = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    result.save(path, "PNG", optimize=True)
    return path


def build_wheel_image(highlight_index: Optional[int] = None) -> str:
    """Draw the Wheel of Fortune; if a prize index is given, rotate it under the pointer."""
    suffix = "static" if highlight_index is None else f"win{int(highlight_index)}"
    path = os.path.join(ASSETS_DIR, f"wheel_{suffix}_v{BANNER_VERSION}.png")
    if os.path.exists(path):
        return path

    size = 1024
    cx, cy, radius = 512, 540, 390
    image = Image.new("RGB", (size, size), (9, 14, 28))
    draw = ImageDraw.Draw(image)
    for step in range(6, 0, -1):
        r = radius + step * 26
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(18 + step * 4, 26 + step * 6, 52 + step * 10))

    prizes = list(WHEEL_PRIZES)
    if highlight_index is not None:
        highlight_index = int(highlight_index) % len(prizes)
        prizes = prizes[highlight_index:] + prizes[:highlight_index]
        winner_slot = 0
    else:
        winner_slot = -1

    slot_angle = 360.0 / len(prizes)
    label_font = resolve_ui_font(31, bold=True)
    label_radius = 252
    for slot, prize in enumerate(prizes):
        mid = -90 + slot * slot_angle
        start, end = mid - slot_angle / 2, mid + slot_angle / 2
        color = tuple(prize["color"])
        if slot == winner_slot:
            color = tuple(min(255, int(c * 1.08 + 28)) for c in color)
        draw.pieslice((cx - radius, cy - radius, cx + radius, cy + radius), start=start, end=end, fill=color)
        if slot == winner_slot:
            draw.pieslice((cx - radius, cy - radius, cx + radius, cy + radius), start=start, end=end, outline=(255, 223, 0), width=12)

        label = prize["label"]
        mid_rad = math.radians(mid)
        lx = cx + math.cos(mid_rad) * label_radius
        ly = cy + math.sin(mid_rad) * label_radius
        box = draw.textbbox((0, 0), label, font=label_font)
        tw, th = box[2] - box[0], box[3] - box[1]
        pad_x, pad_y = 16, 10
        draw.rounded_rectangle(
            (lx - tw / 2 - pad_x, ly - th / 2 - pad_y, lx + tw / 2 + pad_x, ly + th / 2 + pad_y),
            radius=18,
            fill=(8, 13, 28),
        )
        draw.text((lx - tw / 2, ly - th / 2 - 4), label, font=label_font, fill=(255, 255, 255))

    draw.ellipse((cx - 100, cy - 100, cx + 100, cy + 100), fill=(12, 19, 38), outline=(255, 255, 255), width=7)
    draw.ellipse((cx - 82, cy - 82, cx + 82, cy + 82), outline=(255, 223, 0), width=3)
    draw.text((cx, cy - 18), "FORTUNE", font=resolve_ui_font(30, bold=True), fill=(255, 255, 255), anchor="mm")
    draw.text((cx, cy + 20), "JoinFlow", font=resolve_ui_font(23), fill=(203, 213, 225), anchor="mm")

    # Pointer at the top always points at the winning sector.
    draw.polygon([(cx - 38, 52), (cx + 38, 52), (cx, 122)], fill=(255, 223, 0), outline=(120, 53, 15))
    draw.ellipse((cx - 22, 40, cx + 22, 84), fill=(255, 255, 255), outline=(120, 53, 15), width=3)
    if winner_slot == 0:
        draw.text((cx, 150), "★", font=resolve_ui_font(44, bold=True), fill=(255, 223, 0), anchor="mm")

    image.save(path, "PNG", optimize=True)
    return path


_WHEEL_LAYER_CACHE = {}


def _wheel_slot_angle() -> float:
    return 360.0 / max(1, len(WHEEL_PRIZES))


def wheel_rotation_for_index(index: int) -> float:
    """Counter-clockwise PIL angle that puts prize `index` under the top pointer."""
    total = max(1, len(WHEEL_PRIZES))
    index = int(index) % total
    return float((index * _wheel_slot_angle()) % 360.0)


def _wheel_animation_layers(size: int = 512, highlight_index: Optional[int] = None):
    total = len(WHEEL_PRIZES)
    win_index = None if highlight_index is None else int(highlight_index) % total
    key = (int(size), win_index)
    cached = _WHEEL_LAYER_CACHE.get(key)
    if cached is not None:
        return cached

    size = int(size)
    cx = cy = size // 2
    radius = int(size * 0.37)

    # Background with a soft neon glow.
    base = Image.new("RGBA", (size, size), (9, 14, 28, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for step in range(6, 0, -1):
        r = radius + int(size * 0.025 * step) + 14
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(99, 102, 241, 16 + (6 - step) * 6))
    base = Image.alpha_composite(base, glow)
    bd = ImageDraw.Draw(base)
    ring_r = radius + int(size * 0.032)
    bd.ellipse(
        (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
        fill=(15, 23, 42, 255),
        outline=(180, 83, 9, 255),
        width=max(3, size // 70),
    )
    bd.ellipse(
        (cx - ring_r + 4, cy - ring_r + 4, cx + ring_r - 4, cy + ring_r - 4),
        outline=(250, 204, 21, 220),
        width=max(1, size // 256),
    )

    # Rotating wheel face.
    wheel_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wheel_layer)
    slot = _wheel_slot_angle()
    label_font = resolve_ui_font(max(12, int(size * 0.035)), bold=True)
    radius_box = (cx - radius, cy - radius, cx + radius, cy + radius)
    for i, prize in enumerate(WHEEL_PRIZES):
        start = -90 + (i - 0.5) * slot
        end = start + slot
        r, g, b = prize["color"]
        if win_index == i:
            fill = (
                min(255, int(r * 1.08) + 28),
                min(255, int(g * 1.08) + 28),
                min(255, int(b * 1.08) + 28),
                255,
            )
        else:
            fill = (int(r), int(g), int(b), 255)
        wd.pieslice(
            radius_box,
            start=start,
            end=end,
            fill=fill,
            outline=(9, 14, 28, 255),
            width=max(2, size // 180),
        )
        mid = math.radians(-90 + i * slot)
        lx = cx + math.cos(mid) * radius * 0.68
        ly = cy + math.sin(mid) * radius * 0.68
        label = str(prize["label"])
        box = wd.textbbox((0, 0), label, font=label_font)
        tw, th = box[2] - box[0], box[3] - box[1]
        pad_x, pad_y = max(6, size // 80), max(3, size // 140)
        wd.rounded_rectangle(
            (lx - tw / 2 - pad_x, ly - th / 2 - pad_y, lx + tw / 2 + pad_x, ly + th / 2 + pad_y),
            radius=max(6, size // 58),
            fill=(8, 13, 28, 235),
        )
        wd.text(
            (lx - tw / 2, ly - th / 2 - max(1, size // 200)),
            label,
            font=label_font,
            fill=(255, 255, 255, 255),
        )

    # Static overlay: bulbs, hub and the top pointer.
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    bulbs = 24
    bulb_r = max(2, int(size * 0.011))
    bulb_ring = radius + int(size * 0.016)
    for i in range(bulbs):
        ang = math.radians(i * (360.0 / bulbs) - 90)
        bx = cx + math.cos(ang) * bulb_ring
        by = cy + math.sin(ang) * bulb_ring
        color = (255, 236, 179, 255) if i % 2 == 0 else (148, 163, 184, 200)
        od.ellipse((bx - bulb_r, by - bulb_r, bx + bulb_r, by + bulb_r), fill=color)

    hub_r = int(size * 0.10)
    od.ellipse(
        (cx - hub_r - 4, cy - hub_r - 4, cx + hub_r + 4, cy + hub_r + 4),
        fill=(8, 12, 26, 240),
        outline=(250, 204, 21, 255),
        width=max(2, size // 110),
    )
    od.ellipse(
        (cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r),
        fill=(15, 23, 42, 255),
        outline=(248, 250, 252, 255),
        width=max(2, size // 150),
    )
    od.text(
        (cx, cy - int(size * 0.018)),
        "FORTUNE",
        font=resolve_ui_font(max(10, int(size * 0.026)), bold=True),
        fill=(255, 255, 255, 255),
        anchor="mm",
    )
    od.text(
        (cx, cy + int(size * 0.02)),
        "JoinFlow",
        font=resolve_ui_font(max(9, int(size * 0.021))),
        fill=(203, 213, 225, 255),
        anchor="mm",
    )

    pw = size * 0.034
    od.polygon(
        [(cx - pw, size * 0.055), (cx + pw, size * 0.055), (cx, size * 0.135)],
        fill=(255, 223, 0, 255),
        outline=(120, 53, 15, 255),
        width=max(2, size // 190),
    )
    od.ellipse(
        (cx - pw * 0.9, size * 0.032, cx + pw * 0.9, size * 0.032 + pw * 1.8),
        fill=(255, 255, 255, 255),
        outline=(120, 53, 15, 255),
        width=max(2, size // 220),
    )

    result = (base, wheel_layer, overlay, (cx, cy))
    _WHEEL_LAYER_CACHE[key] = result
    return result


def render_wheel_frame(pil_angle: float = 0.0, highlight_index: Optional[int] = None, size: int = 512):
    """Render one frame of the wheel rotated counter-clockwise by `pil_angle` degrees."""
    base, wheel_layer, overlay, center = _wheel_animation_layers(size, highlight_index)
    angle = float(pil_angle) % 360.0
    if angle > 0.001:
        rotated = wheel_layer.rotate(angle, resample=Image.BICUBIC, center=center)
    else:
        rotated = wheel_layer
    frame = Image.alpha_composite(base, rotated)
    frame = Image.alpha_composite(frame, overlay)
    return frame.convert("RGB")


def build_wheel_animation(highlight_index: int) -> str:
    """Build (or reuse) an animated GIF that spins and stops on `highlight_index`."""
    index = int(highlight_index) % len(WHEEL_PRIZES)
    path = os.path.join(ASSETS_DIR, f"wheel_spin_v{WHEEL_ANIM_VERSION}_{index}.gif")
    if os.path.exists(path) and os.path.getsize(path) > 5000:
        return path
    size = 512
    frame_count = max(12, int(WHEEL_ANIM_FRAMES))
    total_angle = wheel_rotation_for_index(index) + 360.0 * 3
    frames = []
    durations = []
    for frame_index in range(frame_count):
        t = frame_index / float(frame_count - 1)
        eased = 1.0 - (1.0 - t) ** 3.0
        frame = render_wheel_frame(total_angle * eased, highlight_index=index, size=size)
        frames.append(frame.convert("P", palette=Image.ADAPTIVE, colors=128))
        if frame_index == 0:
            durations.append(140)
        elif frame_index == frame_count - 1:
            durations.append(1500)
        else:
            durations.append(70)
    tmp_path = os.path.join(ASSETS_DIR, f".wheel_spin_v{WHEEL_ANIM_VERSION}_{index}.tmp")
    frames[0].save(
        tmp_path,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=0,
        optimize=False,
        disposal=2,
    )
    os.replace(tmp_path, path)
    return path


async def prewarm_wheel_animations():
    try:
        await asyncio.to_thread(build_wheel_image)
        for kind in ("stats_full", "web"):
            await asyncio.to_thread(get_ui_banner_path, kind)
        for idx in range(len(WHEEL_PRIZES)):
            await asyncio.to_thread(build_wheel_animation, idx)
            await asyncio.sleep(0.05)
        print("[wheel] animated GIFs are ready", flush=True)
    except Exception as e:
        print(f"[wheel] animation prewarm failed: {e}", file=sys.stderr, flush=True)


def wheel_prize_public(index: int) -> dict:
    prize = WHEEL_PRIZES[int(index) % len(WHEEL_PRIZES)]
    return {
        "id": prize["id"],
        "kind": prize["kind"],
        "value": prize["value"],
        "label": prize["label"],
        "weight": int(prize["weight"]),
        "color": wheel_color_hex(prize["color"]),
    }


def wheel_public_payload(uid: int, ts: Optional[int] = None) -> dict:
    ts = now_ts() if ts is None else int(ts)
    state = get_wheel_state(uid, ts)
    total_weight = sum(int(p["weight"]) for p in WHEEL_PRIZES) or 1
    prizes = []
    for i in range(len(WHEEL_PRIZES)):
        item = wheel_prize_public(i)
        item["chance"] = round(int(WHEEL_PRIZES[i]["weight"]) / total_weight * 100.0, 1)
        prizes.append(item)
    with db() as c:
        user_row = c.execute(
            "SELECT COALESCE(first_name, '') AS first_name, COALESCE(username, '') AS username FROM users WHERE user_id=?",
            (int(uid),),
        ).fetchone()
    expire = sub_expire(uid)
    return {
        "state": state,
        "server_ts": ts,
        "cooldown_seconds": int(WHEEL_COOLDOWN_SECONDS),
        "prizes": prizes,
        "user": {
            "id": int(uid),
            "first_name": str(user_row["first_name"] or "") if user_row else "",
            "username": str(user_row["username"] or "") if user_row else "",
            "is_admin": bool(is_admin(uid)),
            "sub_active": bool(state["active"]),
            "expire_ts": int(expire or 0),
            "expires_at": fmt_ts(int(expire)) if expire else "",
        },
    }


def wheel_spin_public_payload(uid: int, result: dict) -> dict:
    index = int(result["index"]) % len(WHEEL_PRIZES)
    prize = result["prize"]
    payload = {
        "index": index,
        "prize": wheel_prize_public(index),
        "new_expire": int(result.get("new_expire") or 0),
        "new_expire_text": fmt_ts(int(result.get("new_expire") or 0)) if result.get("new_expire") else "",
        "balance_added": float(result.get("balance_added") or 0.0),
        "promo": None,
        "promo_selected": bool(result.get("promo_selected")),
        "message": "",
    }
    kind = prize.get("kind")
    if kind == "hours":
        value = int(prize.get("value") or 0)
        payload["message"] = f"К подписке добавлено {value} ч. Подписка активна до {payload['new_expire_text']}."
    elif kind == "days":
        value = int(prize.get("value") or 0)
        payload["message"] = f"К подписке добавлено {value} дн. Подписка активна до {payload['new_expire_text']}."
    elif kind == "balance":
        value = float(prize.get("value") or 0.0)
        payload["message"] = f"${value:.2f} зачислены на реферальный баланс."
        payload["balance_usd"] = round(float(get_referral_summary(uid)["balance_usd"]), 2)
    elif kind == "promo":
        promo = result.get("promo") or {}
        percent = int(promo.get("percent") or prize.get("value") or 0)
        payload["promo"] = {
            "code": str(promo.get("code") or ""),
            "percent": percent,
            "expires_ts": int(promo.get("expires_ts") or 0),
            "expires_at": fmt_ts(int(promo.get("expires_ts") or 0)) if promo.get("expires_ts") else "",
        }
        payload["message"] = f"Промокод на скидку {percent}% на 24 часа."
    payload["wheel"] = wheel_public_payload(uid)
    return payload


def get_ui_banner_path(kind: str) -> str:
    preferred_path = os.path.join(ASSETS_DIR, f"{kind}_poster.png")
    if os.path.exists(preferred_path):
        return preferred_path
    entry = UI_BANNERS.get(kind) or UI_BANNERS["menu"]
    title, subtitle, accent, icon = entry
    return ensure_banner_asset_compact(kind, title, subtitle, accent, icon)


PANEL_PHOTO_MAX_BYTES = 600 * 1024
PANEL_PHOTO_MAX_SIDE = 1280
PANEL_PHOTO_JPEG_QUALITY = 86


def prepare_panel_photo(image_path: str) -> str:
    """Return a send-ready path: huge posters get a cached smaller JPEG copy."""
    try:
        source_size = os.path.getsize(image_path)
    except Exception:
        return image_path
    if source_size <= PANEL_PHOTO_MAX_BYTES:
        return image_path
    try:
        base, _ext = os.path.splitext(image_path)
        out_path = base + ".send.jpg"
        if os.path.exists(out_path) and os.path.getmtime(out_path) >= os.path.getmtime(image_path):
            if os.path.getsize(out_path) < source_size:
                return out_path
        with Image.open(image_path) as im:
            im = im.convert("RGB")
            width, height = im.size
            scale = min(1.0, PANEL_PHOTO_MAX_SIDE / float(max(width, height) or 1))
            if scale < 1.0:
                im = im.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.LANCZOS)
            im.save(out_path, "JPEG", quality=PANEL_PHOTO_JPEG_QUALITY, optimize=True)
        if os.path.exists(out_path) and os.path.getsize(out_path) < source_size:
            return out_path
    except Exception:
        pass
    return image_path


async def send_panel_photo(
    chat_id: int,
    image_kind: str,
    caption: str,
    reply_markup=None,
    image_path: Optional[str] = None,
):
    if image_path is None:
        image_path = get_ui_banner_path(image_kind)
    send_path = prepare_panel_photo(image_path)
    caption_text = caption or ""
    long_caption = len(caption_text) > 1024

    async def _deliver():
        if long_caption:
            await bot.send_photo(
                chat_id,
                FSInputFile(send_path),
                caption="📌",
                reply_markup=None,
                request_timeout=90,
            )
            return await bot.send_message(chat_id, caption_text, reply_markup=reply_markup, request_timeout=90)
        return await bot.send_photo(
            chat_id,
            FSInputFile(send_path),
            caption=caption_text,
            reply_markup=reply_markup,
            request_timeout=90,
        )

    try:
        return await _deliver()
    except TelegramNetworkError:
        # Slow uplink: retry once, then fall back to a plain text panel.
        await asyncio.sleep(1.0)
        try:
            return await _deliver()
        except TelegramNetworkError:
            return await bot.send_message(chat_id, caption_text, reply_markup=reply_markup, request_timeout=90)


async def send_auth_card(target, kind: str, caption: str, reply_markup=None):
    """Send an illustrated auth step card; falls back to plain text for lightweight test doubles."""
    chat = getattr(target, "chat", None)
    chat_id = getattr(chat, "id", None)
    if chat_id is not None:
        try:
            return await send_panel_photo(chat_id, kind, caption, reply_markup=reply_markup)
        except Exception:
            pass
    return await target.answer(caption, reply_markup=reply_markup)


def sub_expire(uid: int) -> int:
    with db() as c:
        row = c.execute("SELECT expire_ts FROM subs WHERE user_id=?", (uid,)).fetchone()
        return int(row["expire_ts"]) if row else 0


def sub_active(uid: int) -> bool:
    return sub_expire(uid) > now_ts()


def trial_used(uid: int) -> bool:
    with db() as c:
        row = c.execute("SELECT trial_used FROM subs WHERE user_id=?", (uid,)).fetchone()
        return bool(row and int(row["trial_used"]) == 1)


def grant_trial(uid: int) -> int:
    exp = max(now_ts(), sub_expire(uid)) + TRIAL_DAYS * 86400
    with db() as c:
        c.execute(
            """
            INSERT INTO subs (user_id, expire_ts, trial_used)
            VALUES (?,?,1)
            ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts, trial_used=1
            """,
            (uid, exp),
        )
    return exp


def grant_subscription_days(uid: int, days: int) -> int:
    base = max(now_ts(), sub_expire(uid))
    new_exp = base + int(days) * 86400
    with db() as c:
        c.execute(
            """
            INSERT INTO subs (user_id, expire_ts, trial_used)
            VALUES (?,?,COALESCE((SELECT trial_used FROM subs WHERE user_id=?),0))
            ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts
            """,
            (uid, new_exp, uid),
        )
    return new_exp


def revoke_subscription(uid: int):
    with db() as c:
        c.execute(
            """
            INSERT INTO subs (user_id, expire_ts, trial_used)
            VALUES (?,?,COALESCE((SELECT trial_used FROM subs WHERE user_id=?),0))
            ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts
            """,
            (uid, 0, uid),
        )


def extend_subscription_seconds(uid: int, seconds: int) -> int:
    base = max(now_ts(), sub_expire(uid))
    new_exp = base + int(seconds)
    with db() as c:
        c.execute(
            """
            INSERT INTO subs (user_id, expire_ts, trial_used)
            VALUES (?,?,COALESCE((SELECT trial_used FROM subs WHERE user_id=?),0))
            ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts
            """,
            (uid, new_exp, uid),
        )
    return new_exp


def has_paid_order(uid: int) -> bool:
    with db() as c:
        row = c.execute(
            "SELECT 1 FROM invoices WHERE user_id=? AND status='paid' LIMIT 1",
            (uid,),
        ).fetchone()
    return bool(row)


def is_trial_user(uid: int) -> bool:
    """True while access comes from the free trial (no paid invoice yet)."""
    return trial_used(uid) and not has_paid_order(uid)


def fmt_left(seconds: int, lang: str = "ru") -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if lang == "en":
        if days:
            return f"{days}d {hours}h" if hours else f"{days}d"
        if hours:
            return f"{hours}h {minutes}m" if minutes else f"{hours}h"
        return f"{max(1, minutes)}m"
    if days:
        return f"{days} дн. {hours} ч" if hours else f"{days} дн."
    if hours:
        return f"{hours} ч {minutes} мин" if minutes else f"{hours} ч"
    return f"{max(1, minutes)} мин"


def subscription_status_text(uid: int, lang: Optional[str] = None) -> str:
    lang = lang or get_user_lang(uid)
    en = lang == "en"
    exp = sub_expire(uid)
    left = exp - now_ts()
    min_usd = fmt_price(min_plan_usd())
    trial = is_trial_user(uid)
    if left > 0:
        if trial:
            if en:
                return f"🎁 trial · {fmt_left(left, 'en')} left"
            return f"🎁 пробный доступ · осталось {fmt_left(left)}"
        if en:
            return f"✅ active · {fmt_left(left, 'en')} left (until {fmt_ts(exp)})"
        return f"✅ активна · осталось {fmt_left(left)} (до {fmt_ts(exp)})"
    if is_admin(uid):
        return "✅ admin access" if en else "✅ админ-доступ"
    if trial:
        if en:
            return f"⌛ trial ended · renew from ${min_usd}/mo"
        return f"⌛ пробный доступ закончился · продлить от ${min_usd}/мес"
    if en:
        return f"❌ inactive · start from ${min_usd}/mo"
    return f"❌ не активна · подключить от ${min_usd}/мес"


def fmt_usd(amount: float) -> str:
    return f"{float(amount or 0):.2f}"


def parse_start_referrer(text: str) -> Optional[int]:
    parts = (text or "").split(maxsplit=1)
    if len(parts) < 2:
        return None
    arg = parts[1].strip()
    if not arg.startswith("ref_"):
        return None
    raw = arg[4:].strip()
    return int(raw) if raw.isdigit() else None


def attach_referrer_if_possible(uid: int, referrer_id: Optional[int]) -> bool:
    if not referrer_id or referrer_id == uid:
        return False
    with db() as c:
        ref_exists = c.execute("SELECT 1 FROM users WHERE user_id=?", (referrer_id,)).fetchone()
        if not ref_exists:
            return False
        current = c.execute("SELECT referrer_id FROM users WHERE user_id=?", (uid,)).fetchone()
        if not current or current["referrer_id"]:
            return False
        c.execute(
            "UPDATE users SET referrer_id=? WHERE user_id=? AND referrer_id IS NULL",
            (referrer_id, uid),
        )
        return c.total_changes > 0


def count_activated_referrals(uid: int) -> int:
    """Invited users who started the trial or paid — they count for milestones."""
    with db() as c:
        row = c.execute(
            """
            SELECT COUNT(DISTINCT u.user_id) AS cnt
            FROM users u
            LEFT JOIN subs s ON s.user_id = u.user_id
            WHERE u.referrer_id=?
              AND (
                  COALESCE(s.trial_used, 0) = 1
                  OR EXISTS (
                      SELECT 1 FROM invoices i
                      WHERE i.user_id = u.user_id AND i.status='paid'
                  )
              )
            """,
            (uid,),
        ).fetchone()
    return int(row["cnt"]) if row else 0


def get_referral_summary(uid: int) -> dict:
    with db() as c:
        user_row = c.execute(
            """
            SELECT
                COALESCE(ref_balance_usd, 0) AS balance_usd,
                COALESCE(ref_total_earned_usd, 0) AS total_earned_usd,
                COALESCE(ref_withdrawn_usd, 0) AS withdrawn_usd,
                COALESCE(ref_bonus_level, 0) AS bonus_level
            FROM users
            WHERE user_id=?
            """,
            (uid,),
        ).fetchone()
        invited_count = int(
            c.execute("SELECT COUNT(*) AS cnt FROM users WHERE referrer_id=?", (uid,)).fetchone()["cnt"]
        )
        paid_count = int(
            c.execute(
                """
                SELECT COUNT(DISTINCT u.user_id) AS cnt
                FROM users u
                JOIN invoices i ON i.user_id = u.user_id
                WHERE u.referrer_id=? AND i.status='paid'
                """,
                (uid,),
            ).fetchone()["cnt"]
        )
    activated_count = count_activated_referrals(uid)
    return {
        "balance_usd": float(user_row["balance_usd"]) if user_row else 0.0,
        "total_earned_usd": float(user_row["total_earned_usd"]) if user_row else 0.0,
        "withdrawn_usd": float(user_row["withdrawn_usd"]) if user_row else 0.0,
        "bonus_level": int(user_row["bonus_level"] or 0) if user_row else 0,
        "invited_count": invited_count,
        "activated_count": activated_count,
        "paid_count": paid_count,
    }


def check_referral_milestones(uid: int) -> List[Tuple[int, int]]:
    """Award subscription days for newly reached referral milestones.

    Returns a list of (activated_friends, bonus_days) pairs that were granted.
    """
    if not uid:
        return []
    activated = count_activated_referrals(uid)
    if activated <= 0:
        return []
    with db() as c:
        row = c.execute(
            "SELECT COALESCE(ref_bonus_level, 0) AS lvl FROM users WHERE user_id=?",
            (uid,),
        ).fetchone()
        current_level = int(row["lvl"] or 0) if row else 0
        my_share = int(
            (c.execute("SELECT COUNT(*) AS cnt FROM users WHERE referrer_id=?", (uid,)).fetchone()["cnt"])
        )
        unlocked = [
            (need, days)
            for need, days in REFERRAL_MILESTONES
            if activated >= need and need > current_level
        ]
        if not unlocked or not my_share:
            return []
        new_level = max(need for need, _ in unlocked)
        c.execute("UPDATE users SET ref_bonus_level=? WHERE user_id=?", (new_level, uid))
    for _, days in unlocked:
        grant_subscription_days(uid, days)
    return unlocked


def referral_of(uid: int) -> int:
    with db() as c:
        row = c.execute("SELECT referrer_id FROM users WHERE user_id=?", (uid,)).fetchone()
    return int(row["referrer_id"]) if row and row["referrer_id"] else 0


async def notify_referral_milestones(referrer_id: int, activated_uid: int):
    if not referrer_id or referrer_id == activated_uid:
        return
    try:
        awarded = check_referral_milestones(referrer_id)
    except Exception as e:
        print(f"[referral_milestones] {e}")
        return
    if not awarded:
        return
    total_days = sum(days for _, days in awarded)
    try:
        await bot.send_message(
            referrer_id,
            "🎉 <b>Бонус за друзей!</b>\n"
            f"Твой друг активировал доступ — тебе начислено <b>+{total_days} дн.</b> подписки.\n"
            f"Подписка активна до: <b>{fmt_ts(sub_expire(referrer_id))}</b>\n\n"
            "Приглашай больше друзей — бонусы растут: 3 друга → +7 дней, 5 друзей → +14 дней.",
        )
    except Exception:
        pass


def friends_word(count: int) -> str:
    count = int(count)
    if count % 10 == 1 and count % 100 != 11:
        return "друг"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return "друга"
    return "друзей"


async def get_bot_username() -> str:
    global bot_username_cache
    if bot_username_cache:
        return bot_username_cache
    me = await bot.get_me()
    bot_username_cache = me.username or ""
    return bot_username_cache


async def build_referral_link(uid: int) -> str:
    username = await get_bot_username()
    if not username:
        return f"ref_{uid}"
    return f"https://t.me/{username}?start=ref_{uid}"


def referral_menu_kb(ref_link: str = "") -> InlineKeyboardMarkup:
    rows = []
    if ref_link:
        share_text = "JoinFlow — бот для входа в чаты и рассылок. Первые 24 часа бесплатно:"
        share_url = f"https://t.me/share/url?url={quote(ref_link, safe='')}&text={quote(share_text, safe='')}"
        rows.append([InlineKeyboardButton(text="📤 Поделиться ссылкой", url=share_url)])
    rows.append([InlineKeyboardButton(text="💸 Вывести в CryptoBot", callback_data="ref:withdraw")])
    rows.append([InlineKeyboardButton(text="🔄 Обновить", callback_data="ui:referral")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def build_referral_panel_text(uid: int) -> str:
    summary = get_referral_summary(uid)
    ref_link = await build_referral_link(uid)
    activated = int(summary["activated_count"])
    milestone_lines = []
    for need, days in REFERRAL_MILESTONES:
        mark = "✅" if activated >= need else "⬜"
        milestone_lines.append(f"{mark} {need} {friends_word(need)} → <b>+{days} дн.</b> подписки")
    return (
        "🎁 <b>Реферальная программа</b>\n"
        f"Приглашай друзей и получай <b>{int(REFERRAL_REWARD_RATE * 100)}%</b> с каждой их оплаты "
        "+ бонусные дни подписки, когда друг активирует доступ.\n\n"
        f"Твоя ссылка:\n<code>{ref_link}</code>\n\n"
        f"Приглашено: <b>{summary['invited_count']}</b> · активировали: <b>{activated}</b> · оплатили: <b>{summary['paid_count']}</b>\n"
        f"Баланс: <b>${fmt_usd(summary['balance_usd'])}</b> · всего заработано: <b>${fmt_usd(summary['total_earned_usd'])}</b> · выведено: <b>${fmt_usd(summary['withdrawn_usd'])}</b>\n\n"
        "🔥 <b>Бонусы за активных друзей:</b>\n"
        + "\n".join(milestone_lines)
        + "\n\n"
        f"Минимальный вывод: <b>${fmt_usd(MIN_REF_WITHDRAW_USD)}</b> — чек в <b>@CryptoBot</b> ({REF_WITHDRAW_ASSET})."
    )


async def send_referral_panel(chat_id: int, uid: int):
    ref_link = await build_referral_link(uid)
    await send_panel_photo(
        chat_id,
        "referral",
        await build_referral_panel_text(uid),
        reply_markup=referral_menu_kb(ref_link),
    )


# --- Daily bonus: a small reward that brings subscribers back every day ---

def daily_bonus_date(ts: Optional[int] = None) -> str:
    return datetime.fromtimestamp(now_ts() if ts is None else int(ts)).strftime("%Y-%m-%d")


def get_daily_bonus_state(uid: int) -> dict:
    with db() as c:
        row = c.execute(
            "SELECT last_claim_date, streak, total_hours, last_bonus_hours FROM daily_bonus WHERE user_id=?",
            (uid,),
        ).fetchone()
    if not row:
        return {"last_claim_date": "", "streak": 0, "total_hours": 0, "last_bonus_hours": 0}
    return {
        "last_claim_date": row["last_claim_date"] or "",
        "streak": int(row["streak"] or 0),
        "total_hours": int(row["total_hours"] or 0),
        "last_bonus_hours": int(row["last_bonus_hours"] or 0),
    }


def daily_bonus_hours_for_streak(streak: int) -> int:
    streak = max(1, int(streak))
    return DAILY_BONUS_HOURS[min(streak, len(DAILY_BONUS_HOURS)) - 1]


def daily_bonus_claimed_today(uid: int, current_ts: Optional[int] = None) -> bool:
    return get_daily_bonus_state(uid)["last_claim_date"] == daily_bonus_date(current_ts)


def next_daily_bonus_hours(uid: int, current_ts: Optional[int] = None) -> int:
    ts = now_ts() if current_ts is None else int(current_ts)
    state = get_daily_bonus_state(uid)
    if state["last_claim_date"] == daily_bonus_date(ts - 86400):
        next_streak = state["streak"] + 1
    else:
        next_streak = 1
    return daily_bonus_hours_for_streak(next_streak)


def claim_daily_bonus(uid: int, current_ts: Optional[int] = None) -> Tuple[int, int, int]:
    """Claim today's bonus. Returns (bonus_hours, streak, new_expire_ts).

    Raises RuntimeError('no_sub') or RuntimeError('already').
    """
    ts = now_ts() if current_ts is None else int(current_ts)
    if not (sub_active(uid) or is_admin(uid)):
        raise RuntimeError("no_sub")
    exp_now = sub_expire(uid)
    today = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    yesterday = datetime.fromtimestamp(ts - 86400).strftime("%Y-%m-%d")
    with db() as c:
        row = c.execute(
            "SELECT last_claim_date, streak, total_hours FROM daily_bonus WHERE user_id=?",
            (uid,),
        ).fetchone()
        if row and (row["last_claim_date"] or "") == today:
            raise RuntimeError("already")
        prev_streak = int(row["streak"] or 0) if row else 0
        prev_total = int(row["total_hours"] or 0) if row else 0
        if row and (row["last_claim_date"] or "") == yesterday:
            streak = prev_streak + 1
        else:
            streak = 1
        hours = daily_bonus_hours_for_streak(streak)
        new_exp = max(ts, exp_now) + hours * 3600
        c.execute(
            """
            INSERT INTO subs (user_id, expire_ts, trial_used)
            VALUES (?,?,COALESCE((SELECT trial_used FROM subs WHERE user_id=?),0))
            ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts
            """,
            (uid, new_exp, uid),
        )
        c.execute(
            """
            INSERT INTO daily_bonus (user_id, last_claim_date, streak, total_hours, last_bonus_hours, last_claim_ts)
            VALUES (?,?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
                last_claim_date=excluded.last_claim_date,
                streak=excluded.streak,
                total_hours=excluded.total_hours,
                last_bonus_hours=excluded.last_bonus_hours,
                last_claim_ts=excluded.last_claim_ts
            """,
            (uid, today, streak, prev_total + hours, hours, ts),
        )
    return hours, streak, new_exp


def daily_bonus_button_text(uid: int) -> str:
    en = get_user_lang(uid) == "en"
    active = sub_active(uid) or is_admin(uid)
    if active:
        if daily_bonus_claimed_today(uid):
            return "🎁 Daily bonus ✓" if en else "🎁 Бонус дня ✓"
        return "🎁 Claim daily bonus" if en else "🎁 Забрать бонус дня"
    return "🎁 Daily bonus" if en else "🎁 Бонус дня"


def daily_bonus_menu_line(uid: int) -> str:
    en = get_user_lang(uid) == "en"
    if not (sub_active(uid) or is_admin(uid)):
        return ""
    if daily_bonus_claimed_today(uid):
        return "🎁 Daily bonus: <b>claimed ✓</b>" if en else "🎁 Бонус дня: <b>получен ✓</b>"
    hours = next_daily_bonus_hours(uid)
    return f"🎁 Daily bonus: <b>+{hours} h available</b>" if en else f"🎁 Бонус дня: <b>+{hours} ч уже ждёт</b>"


def clamp_broadcast_delay(value: int) -> int:
    return max(MIN_BROADCAST_DELAY, min(MAX_BROADCAST_DELAY, int(value)))


def get_broadcast_settings(uid: int) -> Tuple[str, str, int]:
    with db() as c:
        row = c.execute(
            """
            SELECT
                COALESCE(message_text, '') AS message_text,
                COALESCE(image_path, '') AS image_path,
                COALESCE(delay_seconds, ?) AS delay_seconds
            FROM broadcast_settings
            WHERE user_id=?
            """,
            (DEFAULT_BROADCAST_DELAY, uid),
        ).fetchone()
        if row:
            return row["message_text"], row["image_path"], clamp_broadcast_delay(row["delay_seconds"])
        c.execute(
            "INSERT OR IGNORE INTO broadcast_settings (user_id, message_text, image_path, delay_seconds) VALUES (?,?,?,?)",
            (uid, "", "", DEFAULT_BROADCAST_DELAY)
        )
    return "", "", DEFAULT_BROADCAST_DELAY


def set_broadcast_text(uid: int, text: str):
    with db() as c:
        c.execute(
            """
            INSERT INTO broadcast_settings (user_id, message_text, image_path, delay_seconds)
            VALUES (
                ?,
                ?,
                COALESCE((SELECT image_path FROM broadcast_settings WHERE user_id=?), ''),
                COALESCE((SELECT delay_seconds FROM broadcast_settings WHERE user_id=?), ?)
            )
            ON CONFLICT(user_id) DO UPDATE SET message_text=excluded.message_text
            """,
            (uid, text, uid, uid, DEFAULT_BROADCAST_DELAY),
        )


def set_broadcast_image(uid: int, image_path: str):
    with db() as c:
        c.execute(
            """
            INSERT INTO broadcast_settings (user_id, message_text, image_path, delay_seconds)
            VALUES (
                ?,
                COALESCE((SELECT message_text FROM broadcast_settings WHERE user_id=?), ''),
                ?,
                COALESCE((SELECT delay_seconds FROM broadcast_settings WHERE user_id=?), ?)
            )
            ON CONFLICT(user_id) DO UPDATE SET image_path=excluded.image_path
            """,
            (uid, uid, image_path, uid, DEFAULT_BROADCAST_DELAY),
        )


def set_broadcast_delay(uid: int, delay_seconds: int):
    delay_seconds = clamp_broadcast_delay(delay_seconds)
    with db() as c:
        c.execute(
            """
            INSERT INTO broadcast_settings (user_id, message_text, image_path, delay_seconds)
            VALUES (
                ?,
                COALESCE((SELECT message_text FROM broadcast_settings WHERE user_id=?), ''),
                COALESCE((SELECT image_path FROM broadcast_settings WHERE user_id=?), ''),
                ?
            )
            ON CONFLICT(user_id) DO UPDATE SET delay_seconds=excluded.delay_seconds
            """,
            (uid, uid, uid, delay_seconds),
        )


def broadcast_delay_label(delay_seconds: int) -> str:
    delay_seconds = clamp_broadcast_delay(delay_seconds)
    minutes = max(1, (delay_seconds + 59) // 60)
    return f"{minutes} мин"


def minutes_to_broadcast_delay(minutes: int) -> int:
    minutes = max(MIN_BROADCAST_DELAY_MINUTES, min(MAX_BROADCAST_DELAY_MINUTES, int(minutes)))
    return clamp_broadcast_delay(minutes * 60)


def parse_schedule_delay_window(text: str) -> Tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+)\s*)?", text or "")
    if not match:
        raise ValueError("Укажи минуты числом или диапазоном, например 60 или 30-90.")
    minimum = int(match.group(1))
    maximum = int(match.group(2) or minimum)
    if minimum > maximum:
        minimum, maximum = maximum, minimum
    if minimum < MIN_SCHEDULE_DELAY_MINUTES or maximum > MAX_SCHEDULE_DELAY_MINUTES:
        raise ValueError(
            f"Допустимый диапазон: {MIN_SCHEDULE_DELAY_MINUTES}-{MAX_SCHEDULE_DELAY_MINUTES} минут."
        )
    return minimum, maximum


def create_scheduled_broadcast(uid: int, chat_id: int, phone: str, run_at: int) -> int:
    ts = now_ts()
    with db() as c:
        cur = c.execute(
            """
            INSERT INTO scheduled_broadcasts
                (user_id, chat_id, phone, run_at, status, created_ts, updated_ts)
            VALUES (?,?,?,?,?,?,?)
            """,
            (uid, chat_id, phone, int(run_at), "scheduled", ts, ts),
        )
        return int(cur.lastrowid)


def update_scheduled_broadcast(schedule_id: int, status: str):
    with db() as c:
        c.execute(
            "UPDATE scheduled_broadcasts SET status=?, updated_ts=? WHERE id=?",
            (status, now_ts(), int(schedule_id)),
        )


def list_pending_scheduled_broadcasts():
    with db() as c:
        rows = c.execute(
            """
            SELECT id, user_id, chat_id, phone, run_at
            FROM scheduled_broadcasts
            WHERE status='scheduled'
            ORDER BY run_at, id
            """
        ).fetchall()
    return [dict(row) for row in rows]


def clamp_dm_broadcast_delay(value: int) -> int:
    return max(MIN_DM_BROADCAST_DELAY, min(MAX_DM_BROADCAST_DELAY, int(value)))


def dm_broadcast_delay_label(delay_seconds: int) -> str:
    delay_seconds = clamp_dm_broadcast_delay(delay_seconds)
    if delay_seconds < 60:
        return f"{delay_seconds} сек"
    minutes, seconds = divmod(delay_seconds, 60)
    if seconds:
        return f"{minutes} мин {seconds} сек"
    return f"{minutes} мин"


def get_dm_broadcast_settings(uid: int) -> Tuple[str, str, int, List[str], str]:
    with db() as c:
        row = c.execute(
            """
            SELECT
                COALESCE(message_text, '') AS message_text,
                COALESCE(image_path, '') AS image_path,
                COALESCE(delay_seconds, ?) AS delay_seconds,
                COALESCE(usernames_json, '[]') AS usernames_json,
                COALESCE(source_file_name, '') AS source_file_name
            FROM dm_broadcast_settings
            WHERE user_id=?
            """,
            (DEFAULT_DM_BROADCAST_DELAY, uid),
        ).fetchone()
        if not row:
            c.execute(
                """
                INSERT OR IGNORE INTO dm_broadcast_settings
                (user_id, message_text, image_path, delay_seconds, usernames_json, source_file_name)
                VALUES (?,?,?,?,?,?)
                """,
                (uid, "", "", DEFAULT_DM_BROADCAST_DELAY, "[]", ""),
            )
            return "", "", DEFAULT_DM_BROADCAST_DELAY, [], ""
    try:
        usernames = json.loads(row["usernames_json"])
    except (TypeError, ValueError):
        usernames = []
    usernames = [str(value) for value in usernames if isinstance(value, str)]
    return (
        str(row["message_text"] or ""),
        str(row["image_path"] or ""),
        clamp_dm_broadcast_delay(row["delay_seconds"]),
        usernames,
        str(row["source_file_name"] or ""),
    )


def set_dm_broadcast_field(uid: int, field: str, value):
    allowed = {"message_text", "image_path", "delay_seconds", "usernames_json", "source_file_name"}
    if field not in allowed:
        raise ValueError("Неизвестная настройка рассылки в ЛС")
    get_dm_broadcast_settings(uid)
    with db() as c:
        c.execute(f"UPDATE dm_broadcast_settings SET {field}=? WHERE user_id=?", (value, uid))


def set_dm_broadcast_text(uid: int, text: str):
    set_dm_broadcast_field(uid, "message_text", text)


def set_dm_broadcast_image(uid: int, image_path: str):
    set_dm_broadcast_field(uid, "image_path", image_path)


def set_dm_broadcast_delay(uid: int, delay_seconds: int):
    set_dm_broadcast_field(uid, "delay_seconds", clamp_dm_broadcast_delay(delay_seconds))


def set_dm_broadcast_targets(uid: int, usernames: List[str], source_file_name: str):
    clean = list(dict.fromkeys(usernames))[:MAX_DM_TARGETS]
    get_dm_broadcast_settings(uid)
    with db() as c:
        c.execute(
            "UPDATE dm_broadcast_settings SET usernames_json=?, source_file_name=? WHERE user_id=?",
            (json.dumps(clean, ensure_ascii=False), source_file_name or "", uid),
        )


def parse_dm_usernames(text: str) -> List[str]:
    result = []
    seen = set()
    for token in re.split(r"[\s,;|]+", text or ""):
        token = token.strip().strip('"\'()[]{}<>')
        if not token:
            continue
        match = re.search(r"(?i)(?:https?://)?t\.me/([^/?#]+)", token)
        username = match.group(1) if match else token.lstrip("@")
        username = username.strip().strip('"\'()[]{}<>')
        if not re.fullmatch(r"(?i)[a-z][a-z0-9_]{4,31}", username):
            continue
        normalized = username.lower()
        if normalized in {"joinchat", "share", "addlist", "username", "telegram"} or normalized in seen:
            continue
        seen.add(normalized)
        result.append(username)
        if len(result) >= MAX_DM_TARGETS:
            break
    return result


def normalize_phone(phone: str, default_country="+7"):
    """Return an E.164-style number without accepting pasted extra text/numbers."""
    raw = (phone or "").strip()
    if not raw or re.search(r"[^0-9+().\s-]", raw):
        return None
    if raw.count("+") > 1 or ("+" in raw and not raw.startswith("+")):
        return None

    digits = "".join(c for c in raw if "0" <= c <= "9")
    if raw.startswith("00"):
        digits = digits[2:]
        explicit_country = True
    else:
        explicit_country = raw.startswith("+")

    if explicit_country:
        return f"+{digits}" if 7 <= len(digits) <= 15 else None
    if digits.startswith("8") and len(digits) == 11:
        return "+7" + digits[1:]
    if digits.startswith("7") and len(digits) == 11:
        return "+" + digits
    if len(digits) == 10:
        country = "+" + "".join(c for c in str(default_country) if "0" <= c <= "9")
        candidate = country + digits
        return candidate if 8 <= len(candidate) - 1 <= 15 else None
    if 11 <= len(digits) <= 15:
        return "+" + digits
    return None


def cleanup_session_files(session_path: Optional[str]):
    if not session_path:
        return
    for path in [session_path, f"{session_path}.session", f"{session_path}.session-journal"]:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass


def parse_proxy_url(value: str) -> Tuple[str, dict]:
    """Validate a customer proxy and convert it to Telethon's proxy mapping."""
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Прокси не указан")

    if "://" not in raw:
        parts = raw.split(":")
        if len(parts) == 4 and parts[1].isdigit():
            host, port, username, password = parts
            raw = f"socks5://{quote(username)}:{quote(password)}@{host}:{port}"
        else:
            raw = f"socks5://{raw}"

    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in {"socks5", "socks4", "http"}:
        raise ValueError("Поддерживаются только SOCKS5, SOCKS4 и HTTP")
    if not parsed.hostname:
        raise ValueError("Не указан адрес прокси")
    try:
        port = parsed.port
    except ValueError as e:
        raise ValueError("Неверный порт прокси") from e
    if not port or not 1 <= port <= 65535:
        raise ValueError("Порт прокси должен быть от 1 до 65535")

    username = unquote(parsed.username) if parsed.username is not None else None
    password = unquote(parsed.password) if parsed.password is not None else None
    if scheme == "socks4" and password:
        raise ValueError("SOCKS4 не поддерживает пароль; используй SOCKS5")

    host = parsed.hostname
    host_for_url = f"[{host}]" if ":" in host and not host.startswith("[") else host
    auth = ""
    if username is not None:
        auth = quote(username, safe="")
        if password is not None:
            auth += f":{quote(password, safe='')}"
        auth += "@"
    canonical = f"{scheme}://{auth}{host_for_url}:{port}"
    telethon_proxy = {
        "proxy_type": scheme,
        "addr": host,
        "port": port,
        "rdns": True,
        "username": username,
        "password": password,
    }
    return canonical, telethon_proxy


def proxy_summary(proxy_url: str) -> str:
    if not proxy_url:
        return "не настроен"
    try:
        _, proxy = parse_proxy_url(proxy_url)
        auth = f" · пользователь: {proxy['username']}" if proxy.get("username") else ""
        return f"{proxy['proxy_type'].upper()} · {proxy['addr']}:{proxy['port']}{auth}"
    except ValueError:
        return "настроен, но имеет неверный формат"


def build_login_client(session_path: str, proxy_url: str = "") -> TelegramClient:
    proxy = parse_proxy_url(proxy_url)[1] if proxy_url else None
    return TelegramClient(
        session_path,
        int(API_ID),
        API_HASH,
        proxy=proxy,
        request_retries=2,
        connection_retries=2,
        retry_delay=1,
        timeout=20,
    )


async def verify_login_proxy(uid: int, proxy_url: str):
    """Verify that a proxy can reach Telegram before asking for a phone code."""
    session_path = login_import_base(uid, "proxy_check")
    cleanup_session_files(session_path)
    client = build_login_client(session_path, proxy_url)
    try:
        await asyncio.wait_for(client.connect(), timeout=25)
        await asyncio.wait_for(client(functions.help.GetConfigRequest()), timeout=25)
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass
        cleanup_session_files(session_path)


def login_import_base(uid: int, prefix: str) -> str:
    return os.path.join(ACCOUNTS_DIR, f"{uid}_{prefix}_{now_ts()}")


def ensure_api_credentials_configured():
    if not API_ID or not API_HASH:
        raise RuntimeError("Сначала укажи API_ID и API_HASH в разделе «⚙️ API».")


def looks_like_tdata_dir(path: str) -> bool:
    if not path or not os.path.isdir(path):
        return False
    try:
        names = set(os.listdir(path))
    except Exception:
        return False
    return "key_data" in names or any(name.startswith("D877F783D5D3EF8C") for name in names)


def find_tdata_dir(root_dir: str) -> Optional[str]:
    if looks_like_tdata_dir(root_dir):
        return root_dir
    for current_root, dir_names, file_names in os.walk(root_dir):
        names = set(dir_names) | set(file_names)
        if "key_data" in names or any(name.startswith("D877F783D5D3EF8C") for name in names):
            return current_root
    return None


def find_session_file(root_dir: str) -> Optional[str]:
    for current_root, _, file_names in os.walk(root_dir):
        for file_name in file_names:
            if file_name.lower().endswith(".session"):
                return os.path.join(current_root, file_name)
    return None


def extract_zip_bytes(raw: bytes, target_dir: str):
    os.makedirs(target_dir, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for member in zf.infolist():
            member_name = member.filename
            if not member_name or member_name.endswith("/"):
                continue
            dest_path = os.path.abspath(os.path.join(target_dir, member_name))
            target_root = os.path.abspath(target_dir)
            if not dest_path.startswith(target_root + os.sep) and dest_path != target_root:
                raise RuntimeError("Архив содержит небезопасные пути.")
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with zf.open(member) as src, open(dest_path, "wb") as dst:
                shutil.copyfileobj(src, dst)


async def save_imported_session(uid: int, msg: Message, session_path: str):
    ensure_api_credentials_configured()
    if uid in pending_add:
        await fail_pending_login(uid, pending_add.get(uid))

    client = build_login_client(session_path)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Сессия не авторизована или повреждена.")
        await finalize_login_success(uid, {"client": client, "session_path": session_path}, msg)
    except Exception:
        try:
            await client.disconnect()
        except Exception:
            pass
        cleanup_session_files(session_path)
        raise


async def import_session_document(uid: int, msg: Message):
    ensure_api_credentials_configured()
    tg_file = await bot.get_file(msg.document.file_id)
    data = await bot.download_file(tg_file.file_path)
    raw = data.read() if hasattr(data, "read") else data.getvalue()

    session_path = login_import_base(uid, "session")
    cleanup_session_files(session_path)
    with open(f"{session_path}.session", "wb") as f:
        f.write(raw)

    await save_imported_session(uid, msg, session_path)


async def import_zip_document(uid: int, msg: Message):
    ensure_api_credentials_configured()
    tg_file = await bot.get_file(msg.document.file_id)
    data = await bot.download_file(tg_file.file_path)
    raw = data.read() if hasattr(data, "read") else data.getvalue()

    temp_dir = os.path.join(DATA_DIR, f"import_{uid}_{now_ts()}")
    os.makedirs(temp_dir, exist_ok=True)
    try:
        extract_zip_bytes(raw, temp_dir)

        extracted_session = find_session_file(temp_dir)
        if extracted_session:
            session_path = login_import_base(uid, "session_zip")
            cleanup_session_files(session_path)
            shutil.copyfile(extracted_session, f"{session_path}.session")
            await save_imported_session(uid, msg, session_path)
            return

        tdata_dir = find_tdata_dir(temp_dir)
        if not tdata_dir:
            raise RuntimeError("В архиве не найден ни файл .session, ни папка tdata.")
        if not OPENTELE_AVAILABLE:
            raise RuntimeError("Поддержка tdata недоступна: не установлена библиотека opentele.")

        tdesk = TDesktop(tdata_dir)
        if not tdesk.isLoaded() or tdesk.accountsCount <= 0:
            raise RuntimeError("Не удалось прочитать tdata. Проверь, что архив содержит рабочую папку tdata.")

        session_path = login_import_base(uid, "tdata")
        cleanup_session_files(session_path)
        client = await tdesk.ToTelethon(session=session_path, flag=UseCurrentSession)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise RuntimeError("Импортированный tdata не авторизован.")
            await finalize_login_success(uid, {"client": client, "session_path": session_path}, msg)
        except Exception:
            try:
                await client.disconnect()
            except Exception:
                pass
            cleanup_session_files(session_path)
            raise
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _sent_code_type_name(obj) -> str:
    if obj is None:
        return ""
    return obj.__class__.__name__.lower()


def code_delivery_label(obj) -> str:
    name = _sent_code_type_name(obj)
    if "fragment" in name:
        return "через Fragment"
    if "firebase" in name:
        return "по защищённому SMS"
    if "smsword" in name:
        return "по SMS (код-слово)"
    if "smsphrase" in name:
        return "по SMS (код-фраза)"
    if "app" in name:
        return "в служебный чат Telegram на уже авторизованном устройстве"
    if "sms" in name:
        return "по SMS"
    if "missedcall" in name:
        return "через пропущенный звонок"
    if "flashcall" in name:
        return "через flash-call"
    if "call" in name:
        return "голосовым звонком"
    if "email" in name:
        return "по электронной почте"
    return "способом, выбранным Telegram"


def describe_code_delivery(sent) -> str:
    current_type = getattr(sent, "type", None)
    next_type = getattr(sent, "next_type", None)
    current_name = _sent_code_type_name(current_type)
    timeout = max(0, int(getattr(sent, "timeout", 0) or 0))
    current_text = code_delivery_label(current_type)

    base = (
        "📨 <b>Код отправлен</b>\n"
        f"Способ доставки: <b>{current_text}</b>."
    )
    if "app" in current_name:
        base += (
            "\n\n🔎 <b>Где искать код:</b> открой Telegram на устройстве, где этот аккаунт уже в системе, "
            "и найди <b>служебный чат Telegram</b> — официальный чат с галочкой (ID 777000). "
            "Это не SMS и не чат с ботом.\n"
            "Если чата не видно — проверь «Архив» или введи в поиске Telegram / 777000."
        )
    elif "email" in current_name:
        pattern = html.escape(str(getattr(current_type, "email_pattern", "") or ""))
        if pattern:
            base += f"\nПроверь почту: <b>{pattern}</b>."
    elif "fragment" in current_name:
        url = html.escape(str(getattr(current_type, "url", "") or ""), quote=True)
        if url:
            base += f'\nОткрой ссылку Telegram Fragment: <a href="{url}">получить код</a>.'

    if next_type:
        wait_text = humanize_wait(timeout) if timeout else "таймера Telegram"
        base += (
            f"\n\n📲 Если код не пришёл, через <b>{wait_text}</b> нажми «📲 Получить другой способ» — "
            f"Telegram пришлёт код <b>{code_delivery_label(next_type)}</b> "
            f"(для SMS — «по SMS»)."
        )
    else:
        base += (
            "\n\n📲 Другого способа Telegram сейчас не предложил. "
            "Нажми «🔄 Новый код» или войди по QR."
        )
    base += "\n\nВведи код кнопками ниже или просто отправь его сообщением в этот чат."
    return base


def auth_code_help_text() -> str:
    return (
        "🔎 <b>Куда приходит код входа</b>\n\n"
        "Если Telegram написал «код отправлен в приложение» — код лежит <b>внутри Telegram</b>, "
        "в официальном чате <b>Telegram</b> (значок с галочкой, ID 777000). Это не SMS.\n\n"
        "<b>Как найти:</b>\n"
        "1. Открой Telegram на телефоне или ПК, где аккаунт уже авторизован.\n"
        "2. В поиске чатов набери <b>Telegram</b> или <b>777000</b>.\n"
        "3. Проверь папку «Архив» и включённые уведомления.\n"
        "4. Посмотри последнее сообщение «Login code: 12345» / «Код входа: 12345».\n\n"
        "<b>Если кода нет:</b>\n"
        "• нажми «🔄 Новый код» — Telegram отправит его заново;\n"
        "• если Telegram предлагает SMS/звонок — нажми «📲 Получить другой способ»;\n"
        "• войди по QR: «🔐 Войти по QR» (нужно устройство, где аккаунт уже открыт).\n\n"
        "Код можно вводить кнопками ниже или отправить сообщением в этот чат."
    )


def is_in_app_code_delivery(sent) -> bool:
    current = _sent_code_type_name(getattr(sent, "type", None))
    return "app" in current


def normalize_login_code(text: str) -> str:
    digits = re.sub(r"[^0-9]", "", text or "")
    if 5 <= len(digits) <= 6:
        return digits
    return ""


def sent_login_code_length(sent) -> int:
    try:
        length = int(getattr(getattr(sent, "type", None), "length", 5) or 5)
    except (TypeError, ValueError):
        length = 5
    return length if 5 <= length <= 6 else 5


def is_plain_login_code_message(text: str) -> bool:
    return bool(re.fullmatch(r"\d{5,6}", (text or "").strip()))


def extract_login_code_from_text(text: str) -> str:
    """Accept a plain 5-6 digit code or a forwarded 'Login code: 12345' line."""
    raw = (text or "").strip()
    if not raw:
        return ""
    if re.fullmatch(r"\d{5,6}", raw):
        return raw
    compact = re.sub(r"[\s\-]", "", raw)
    if re.fullmatch(r"\d{5,6}", compact):
        return compact
    match = re.search(r"(?:код|code)\D{0,16}(\d{5,6})(?!\d)", raw, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    digits = re.sub(r"[^0-9]", "", raw)
    tokens = re.findall(r"(?<!\d)(\d{5,6})(?!\d)", raw)
    if len(tokens) == 1 and len(digits) == len(tokens[0]):
        return tokens[0]
    return ""


def account_phone_label(phone: Optional[str], fallback_user_id: Optional[int] = None) -> str:
    if phone:
        phone = str(phone).strip()
        return phone if phone.startswith("+") else f"+{phone}"
    if fallback_user_id:
        return f"user_{fallback_user_id}"
    return "unknown"


def build_qr_image(qr_url: str, uid: int) -> str:
    path = os.path.join(DATA_DIR, f"login_qr_{uid}.png")
    img = qrcode.make(qr_url)
    img.save(path)
    return path


def cancel_qr_login_task(uid: int):
    task = qr_login_tasks.pop(uid, None)
    current = asyncio.current_task()
    if task and task is not current and not task.done():
        task.cancel()


async def finalize_login_success(uid: int, st: dict, msg: Message, phone: Optional[str] = None):
    client = st.get("client")
    session_path = st.get("session_path")
    if not client or not session_path:
        pending_add.pop(uid, None)
        await msg.answer("❌ Сессия авторизации потеряна. Начни вход заново.")
        return

    me = await client.get_me()
    label = phone or st.get("phone") or account_phone_label(getattr(me, "phone", None), getattr(me, "id", None))
    clients.setdefault(uid, {})[label] = client
    save_account(uid, label, session_path)
    proxy_url = str(st.get("proxy_url", "") or "")
    if proxy_url:
        set_account_proxy(uid, label, proxy_url)
    cancel_qr_login_task(uid)
    pending_add.pop(uid, None)
    proxy_note = f"\nПрокси: <b>{html.escape(proxy_summary(proxy_url))}</b>" if proxy_url else ""
    await msg.answer(f"✅ Аккаунт добавлен: <b>{label}</b>{proxy_note}")


async def fail_pending_login(uid: int, st: Optional[dict]):
    cancel_qr_login_task(uid)
    client = (st or {}).get("client") if st else None
    session_path = (st or {}).get("session_path") if st else None
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass
    cleanup_session_files(session_path)
    pending_add.pop(uid, None)


async def rebuild_pending_login_client(uid: int, st: dict):
    phone = st.get("phone")
    session_path = st.get("session_path")
    old_client = st.get("client")
    if not phone or not session_path:
        raise RuntimeError("Состояние входа потеряно. Начни вход заново.")

    if old_client:
        try:
            await old_client.disconnect()
        except Exception:
            pass

    cleanup_session_files(session_path)
    client = build_login_client(session_path, str(st.get("proxy_url", "") or ""))
    await client.connect()

    st["client"] = client
    st["step"] = "code"
    reset_login_code_state(st)


async def wait_qr_login_finish(uid: int, chat_id: int):
    st = pending_add.get(uid)
    if not st or st.get("step") != "qr":
        return

    qr = st.get("qr_login")
    client = st.get("client")
    session_path = st.get("session_path")
    if not qr or not client or not session_path:
        await fail_pending_login(uid, st)
        await bot.send_message(chat_id, "❌ Не удалось подготовить QR-вход. Попробуй ещё раз.")
        return

    try:
        timeout = max(5, int((qr.expires - datetime.now(qr.expires.tzinfo)).total_seconds()))
        user = await qr.wait(timeout=timeout)
        st = pending_add.get(uid)
        if not st:
            return
        await finalize_login_success(
            uid,
            st,
            await bot.send_message(chat_id, "✅ QR подтверждён. Завершаю вход..."),
            phone=account_phone_label(getattr(user, "phone", None), getattr(user, "id", None)),
        )
    except SessionPasswordNeededError:
        st = pending_add.get(uid)
        if not st:
            return
        st["step"] = "2fa_qr"
        await bot.send_message(
            chat_id,
            "🔐 QR подтверждён, но на аккаунте включён 2FA.\nОтправь пароль 2FA одним сообщением.",
        )
    except asyncio.CancelledError:
        return
    except asyncio.TimeoutError:
        st = pending_add.get(uid)
        if st:
            await fail_pending_login(uid, st)
        await bot.send_message(
            chat_id,
            "⌛ QR-код истёк.\nНажми «🔐 Войти по QR» ещё раз, и я сгенерирую новый код.",
        )
    except Exception as e:
        st = pending_add.get(uid)
        if st:
            await fail_pending_login(uid, st)
        await bot.send_message(chat_id, f"❌ Не удалось завершить QR-вход: <b>{e}</b>")


def list_accounts(uid: int):
    with db() as c:
        rows = c.execute(
            "SELECT phone, session_path, COALESCE(last_used_ts, 0) as last_used_ts FROM accounts WHERE user_id=? ORDER BY id DESC",
            (uid,),
        ).fetchall()
    return [(r["phone"], r["session_path"], int(r["last_used_ts"])) for r in rows]


def save_account(uid: int, phone: str, session_path: str):
    ts = now_ts()
    with db() as c:
        existing = c.execute(
            "SELECT COALESCE(proxy_url, '') AS proxy_url FROM accounts WHERE user_id=? AND phone=? ORDER BY id DESC LIMIT 1",
            (uid, phone),
        ).fetchone()
        proxy_url = existing["proxy_url"] if existing else ""
        c.execute("DELETE FROM accounts WHERE user_id=? AND phone=?", (uid, phone))
        c.execute(
            "INSERT INTO accounts (user_id, phone, session_path, created_ts, last_used_ts, proxy_url) VALUES (?,?,?,?,?,?)",
            (uid, phone, session_path, ts, ts, proxy_url),
        )


def account_exists(uid: int, phone: str) -> bool:
    with db() as c:
        row = c.execute(
            "SELECT 1 FROM accounts WHERE user_id=? AND phone=? LIMIT 1",
            (uid, phone),
        ).fetchone()
    return row is not None


def get_account_proxy(uid: int, phone: str) -> str:
    with db() as c:
        row = c.execute(
            "SELECT COALESCE(proxy_url, '') AS proxy_url FROM accounts WHERE user_id=? AND phone=? ORDER BY id DESC LIMIT 1",
            (uid, phone),
        ).fetchone()
    return str(row["proxy_url"] or "") if row else ""


def set_account_proxy(uid: int, phone: str, proxy_url: str) -> bool:
    canonical = parse_proxy_url(proxy_url)[0] if proxy_url else ""
    with db() as c:
        cur = c.execute(
            "UPDATE accounts SET proxy_url=? WHERE user_id=? AND phone=?",
            (canonical, uid, phone),
        )
    return int(cur.rowcount or 0) > 0


async def disconnect_cached_client(uid: int, phone: str):
    client = clients.get(uid, {}).pop(phone, None)
    if client:
        try:
            await client.disconnect()
        except Exception:
            pass


def touch_account(uid: int, phone: str):
    with db() as c:
        c.execute(
            "UPDATE accounts SET last_used_ts=? WHERE user_id=? AND phone=?",
            (now_ts(), uid, phone),
        )


def delete_account(uid: int, phone: str) -> bool:
    key = _task_key(uid, phone)
    stop_flags.setdefault(uid, {})[phone] = True
    broadcast_stop_flags[key] = True
    dm_broadcast_stop_flags[key] = True
    for task_map in (subscription_tasks, broadcast_tasks, dm_broadcast_tasks):
        task = task_map.get(key)
        if task and not task.done():
            task.cancel()

    session_path = None
    deleted_rows = 0
    with db() as c:
        row = c.execute(
            "SELECT session_path FROM accounts WHERE user_id=? AND phone=? ORDER BY id DESC LIMIT 1",
            (uid, phone),
        ).fetchone()
        if row:
            session_path = row["session_path"]
        cur = c.execute("DELETE FROM accounts WHERE user_id=? AND phone=?", (uid, phone))
        deleted_rows = int(cur.rowcount or 0)
        c.execute("DELETE FROM subscription_jobs WHERE user_id=? AND phone=?", (uid, phone))

    subscription_states.get(uid, {}).pop(phone, None)
    progress.get(uid, {}).pop(phone, None)
    broadcast_progress.get(uid, {}).pop(phone, None)
    dm_broadcast_progress.get(uid, {}).pop(phone, None)

    cl = clients.get(uid, {}).pop(phone, None)
    if cl:
        try:
            asyncio.create_task(cl.disconnect())
        except Exception:
            pass

    removed_files = 0
    if session_path:
        for path in [session_path, f"{session_path}.session", f"{session_path}.session-journal"]:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                    removed_files += 1
                except Exception:
                    pass
    return deleted_rows > 0 or removed_files > 0


def account_session_exists(session_path: Optional[str]) -> bool:
    if not session_path:
        return False
    return os.path.isfile(session_path) or os.path.isfile(f"{session_path}.session")


async def prune_missing_session_accounts(uid: int) -> Tuple[int, int]:
    """Remove only this customer's account rows whose session file is missing."""
    deleted = 0
    checked = 0
    for phone, session_path, _ in list_accounts(uid):
        checked += 1
        if account_session_exists(session_path):
            continue
        if delete_account(uid, phone):
            deleted += 1
    return deleted, checked


def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS


def add_admin(uid: int):
    ADMIN_IDS.add(uid)
    with db() as c:
        c.execute(
            "INSERT OR IGNORE INTO admins (user_id, created_ts) VALUES (?,?)",
            (uid, now_ts()),
        )


def format_user_identity(user) -> str:
    user_id = getattr(user, "id", 0) or 0
    username = getattr(user, "username", None)
    first_name = html.escape(getattr(user, "first_name", "") or "")
    last_name = html.escape(getattr(user, "last_name", "") or "")
    full_name = (first_name + " " + last_name).strip() or "Без имени"
    username_line = f"@{html.escape(username)}" if username else "нет"
    mention = f'<a href="tg://user?id={user_id}">{full_name}</a>'
    return (
        f"ID: <code>{user_id}</code>\n"
        f"Username: <b>{username_line}</b>\n"
        f"Профиль: {mention}"
    )


async def notify_admins_about_new_user(user):
    text = "🆕 Новый пользователь вошёл в бота.\n" + format_user_identity(user)
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass


def save_user_profile(user):
    user_id = int(getattr(user, "id", 0) or 0)
    if not user_id:
        return
    username = getattr(user, "username", None)
    username = username.lower() if username else None
    first_name = getattr(user, "first_name", None)
    last_name = getattr(user, "last_name", None)
    with db() as c:
        c.execute(
            """
            UPDATE users
            SET username=?, first_name=?, last_name=?
            WHERE user_id=?
            """,
            (username, first_name, last_name, user_id),
        )
        c.execute("UPDATE users SET last_seen_ts=? WHERE user_id=?", (now_ts(), user_id))


async def resolve_admin_target_user(text: str) -> Tuple[int, str]:
    raw = (text or "").strip()
    if not raw:
        raise RuntimeError("Пришли @username или ID пользователя.")

    if raw.startswith("https://t.me/"):
        raw = raw[len("https://t.me/"):]
    raw = raw.strip().strip("/")
    if raw.startswith("@"):
        raw = raw[1:]

    if raw.isdigit():
        user_id = int(raw)
        try:
            chat = await bot.get_chat(user_id)
            username = getattr(chat, "username", None)
            label = f"@{username}" if username else f"ID {user_id}"
        except Exception:
            label = f"ID {user_id}"
        return user_id, label

    if not re.fullmatch(r"[A-Za-z0-9_]{4,64}", raw):
        raise RuntimeError("Неверный формат. Пришли @username или ID пользователя.")

    username_key = raw.lower()
    with db() as c:
        row = c.execute(
            """
            SELECT user_id, username
            FROM users
            WHERE LOWER(COALESCE(username, ''))=?
            ORDER BY user_id
            LIMIT 1
            """,
            (username_key,),
        ).fetchone()
    if row:
        user_id = int(row["user_id"])
        username = row["username"] or raw
        return user_id, f"@{username}"

    try:
        chat = await bot.get_chat(f"@{raw}")
    except Exception:
        raise RuntimeError(
            "Не удалось найти пользователя по username.\n"
            "Если он уже запускал бота, попроси его ещё раз нажать /start или пришли его ID."
        )

    user_id = int(getattr(chat, "id", 0) or 0)
    if not user_id:
        raise RuntimeError("Не удалось определить ID пользователя.")
    username = getattr(chat, "username", None)
    label = f"@{username}" if username else f"ID {user_id}"
    return user_id, label


def list_started_users(include_admins: bool = False) -> List[int]:
    with db() as c:
        rows = c.execute(
            "SELECT user_id FROM users ORDER BY COALESCE(created_ts, 0), user_id"
        ).fetchall()
    user_ids = [int(row["user_id"]) for row in rows]
    if include_admins:
        return user_ids
    return [user_id for user_id in user_ids if user_id not in ADMIN_IDS]


async def run_admin_user_broadcast(admin_uid: int, chat_id: int, text: str):
    try:
        recipients = list_started_users()
        if not recipients:
            await bot.send_message(chat_id, "ℹ️ Нет пользователей для рассылки.")
            return

        admin_broadcast_progress[admin_uid] = {
            "status": "running",
            "total": len(recipients),
            "sent": 0,
            "failed": 0,
        }
        await refresh_stats_box(admin_uid)

        sent = 0
        failed = 0

        for target_uid in recipients:
            try:
                await bot.send_message(target_uid, text)
                sent += 1
            except Exception:
                failed += 1
            admin_broadcast_progress[admin_uid].update(
                {"status": "running", "total": len(recipients), "sent": sent, "failed": failed}
            )
            await refresh_stats_box(admin_uid)
            await asyncio.sleep(0.05)

        total = sent + failed
        admin_broadcast_progress[admin_uid] = {
            "status": "finished",
            "total": total,
            "sent": sent,
            "failed": failed,
        }
        await refresh_stats_box(admin_uid)
        await bot.send_message(
            chat_id,
            "✅ Рассылка по пользователям завершена.\n"
            f"Всего получателей: <b>{total}</b>\n"
            f"Отправлено: <b>{sent}</b>\n"
            f"Не отправилось: <b>{failed}</b>",
        )
    except Exception as e:
        current = admin_broadcast_progress.get(admin_uid, {})
        admin_broadcast_progress[admin_uid] = {
            "status": "error",
            "total": int(current.get("total", 0)),
            "sent": int(current.get("sent", 0)),
            "failed": int(current.get("failed", 0)),
        }
        await refresh_stats_box(admin_uid)
        await bot.send_message(chat_id, f"❌ Ошибка рассылки по пользователям: <b>{e}</b>")
    finally:
        admin_user_broadcast_tasks.pop(admin_uid, None)


async def get_client(uid: int, phone: str) -> TelegramClient:
    if not API_ID or not API_HASH:
        raise RuntimeError("API_ID/API_HASH не заданы")

    client = clients.get(uid, {}).get(phone)
    if client:
        if not client.is_connected():
            await client.connect()
        if await client.is_user_authorized():
            touch_account(uid, phone)
            return client
        try:
            await client.disconnect()
        except Exception:
            pass
        clients.get(uid, {}).pop(phone, None)

    session_path = None
    for ph, sp, _ in list_accounts(uid):
        if ph == phone:
            session_path = sp
            break
    if not session_path:
        raise RuntimeError("Аккаунт не найден в БД")

    last_exc = None
    for _ in range(3):
        try:
            proxy_url = get_account_proxy(uid, phone)
            client = build_login_client(session_path, proxy_url)
            await client.connect()
            if await client.is_user_authorized():
                clients.setdefault(uid, {})[phone] = client
                touch_account(uid, phone)
                return client
            await client.disconnect()
            raise RuntimeError("Сессия не авторизована")
        except Exception as e:
            last_exc = e
            await asyncio.sleep(2)
    raise RuntimeError(f"Не удалось подключить аккаунт: {last_exc}")


async def account_health_text(uid: int) -> str:
    accounts = list_accounts(uid)
    if not accounts:
        return "🩺 <b>Проверка аккаунтов</b>\n\nАккаунты ещё не добавлены."

    lines = ["🩺 <b>Проверка аккаунтов</b>", ""]
    ready_count = 0
    for phone, session_path, _ in accounts:
        if not os.path.exists(f"{session_path}.session") and not os.path.exists(session_path):
            lines.append(f"❌ <b>{phone}</b> — файл сессии не найден")
            continue
        try:
            client = await get_client(uid, phone)
            me = await client.get_me()
            dialogs = await client.get_dialogs(limit=None)
            groups = sum(1 for dialog in dialogs if is_group_dialog_entity(getattr(dialog, "entity", None)))
            display_name = " ".join(
                part for part in (getattr(me, "first_name", None), getattr(me, "last_name", None)) if part
            ).strip()
            name_suffix = f" · {html.escape(display_name)}" if display_name else ""
            proxy_text = html.escape(proxy_summary(get_account_proxy(uid, phone)))
            lines.append(f"✅ <b>{phone}</b>{name_suffix}\nГотов к работе · групп: <b>{groups}</b>\nПрокси: <b>{proxy_text}</b>")
            ready_count += 1
        except FloodWaitError as e:
            lines.append(f"⏳ <b>{phone}</b> — пауза Telegram: {humanize_wait(int(e.seconds))}")
        except Exception as e:
            lines.append(f"❌ <b>{phone}</b> — {html.escape(str(e))}")
        lines.append("")

    lines.append(f"Готово к работе: <b>{ready_count}/{len(accounts)}</b>")
    return "\n".join(lines)


def main_kb(uid: int):
    kb = [
        [KeyboardButton(text=tr(uid, "reply_menu")), KeyboardButton(text=tr(uid, "reply_wheel"))],
        [KeyboardButton(text=tr(uid, "reply_stats")), KeyboardButton(text=tr(uid, "reply_broadcast"))],
        [KeyboardButton(text=tr(uid, "reply_support")), KeyboardButton(text=tr(uid, "reply_language"))],
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True, is_persistent=True)


def quick_menu_kb(uid: int):
    rows = []
    if WEB_ENABLED:
        # Hero action: opens the Mini App inside Telegram (blue web_app button).
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "🎡 Колесо в приложении",
                        "🎡 Wheel in the app",
                        "🌐 Колесо в браузере",
                        "🌐 Wheel in browser",
                    ),
                    "wheel",
                )
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(text=wheel_button_label(uid), callback_data="ui:wheel"),
                InlineKeyboardButton(text=daily_bonus_button_text(uid), callback_data="ui:bonus"),
            ],
            [
                InlineKeyboardButton(text=tr(uid, "profile_btn"), callback_data="ui:profile"),
                InlineKeyboardButton(text=tr(uid, "section_billing_btn"), callback_data="ui:section_billing"),
            ],
            [
                InlineKeyboardButton(text=tr(uid, "section_accounts_btn"), callback_data="ui:section_accounts"),
                InlineKeyboardButton(text=tr(uid, "section_actions_btn"), callback_data="ui:section_actions"),
            ],
        ]
    )
    tools_row = [InlineKeyboardButton(text=tr(uid, "section_tools_btn"), callback_data="ui:section_tools")]
    if is_admin(uid):
        tools_row.append(InlineKeyboardButton(text=tr(uid, "section_admin_btn"), callback_data="ui:section_admin"))
    rows.append(tools_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def section_billing_kb(uid: Optional[int] = None):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(uid, "buy_sub"), callback_data="ui:buy"),
             InlineKeyboardButton(text=tr(uid, "my_sub"), callback_data="ui:my_sub")],
            [InlineKeyboardButton(text=tr(uid, "trial"), callback_data="ui:trial"),
             InlineKeyboardButton(text=tr(uid, "referral"), callback_data="ui:referral")],
            [InlineKeyboardButton(text=wheel_button_label(uid), callback_data="ui:wheel")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")],
        ]
    )


def section_accounts_kb(uid: Optional[int] = None):
    first_row = [InlineKeyboardButton(text=tr(uid, "add_account"), callback_data="ui:add_acc")]
    if uid is not None and is_admin(uid):
        first_row.append(InlineKeyboardButton(text=tr(uid, "api"), callback_data="ui:api"))
    return InlineKeyboardMarkup(
        inline_keyboard=[
            first_row,
            [InlineKeyboardButton(text=tr(uid, "logs"), callback_data="ui:logs"),
             InlineKeyboardButton(text=tr(uid, "delete_account"), callback_data="ui:del_acc")],
            [InlineKeyboardButton(text=tr(uid, "account_health"), callback_data="ui:account_health"),
             InlineKeyboardButton(text=tr(uid, "proxy"), callback_data="ui:proxy")],
            [InlineKeyboardButton(text=tr(uid, "delete_old"), callback_data="ui:prune_old")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")],
        ]
    )


def section_actions_kb(uid: Optional[int] = None):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(uid, "start_run"), callback_data="ui:start_sub"),
             InlineKeyboardButton(text=tr(uid, "add_folders"), callback_data="ui:add_folders")],
            [InlineKeyboardButton(text=tr(uid, "stop"), callback_data="ui:stop"),
             InlineKeyboardButton(text=tr(uid, "resume"), callback_data="ui:resume_sub")],
            [InlineKeyboardButton(text=tr(uid, "clear_chats"), callback_data="ui:clear")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")],
        ]
    )


def section_tools_kb(uid: Optional[int] = None):
    rows = [
        [InlineKeyboardButton(text=tr(uid, "broadcast_chats"), callback_data="ui:broadcast_panel"),
         InlineKeyboardButton(text=tr(uid, "support"), callback_data="ui:support_panel")],
        [InlineKeyboardButton(text=tr(uid, "reply_stats"), callback_data="ui:stats_panel"),
         InlineKeyboardButton(text="📈 Подробная статистика", callback_data="ui:stats_full")],
        [InlineKeyboardButton(text="🌐 Веб-версия", callback_data="ui:web_panel"),
         InlineKeyboardButton(text=tr(uid, "language_btn"), callback_data="ui:language")],
    ]
    if uid is not None and WEB_ENABLED:
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "🎡 Колесо в приложении",
                        "🎡 Wheel in the app",
                        "🎡 Колесо в браузере",
                        "🎡 Wheel in browser",
                    ),
                    "wheel",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def section_admin_kb(uid: Optional[int] = None):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(uid, "grant_sub_btn"), callback_data="ui:grant_sub"),
             InlineKeyboardButton(text=tr(uid, "revoke_sub_btn"), callback_data="ui:revoke_sub")],
            [InlineKeyboardButton(text=tr(uid, "user_broadcast_btn"), callback_data="ui:user_broadcast"),
             InlineKeyboardButton(text=tr(uid, "admin_panel_btn"), callback_data="ui:admin")],
            [InlineKeyboardButton(text="💰 Цены и тарифы", callback_data="ui:admin_prices"),
             InlineKeyboardButton(text="📈 Сводка по боту", callback_data="ui:admin_overview")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")],
        ]
    )


def section_caption(title: str, subtitle: str) -> str:
    return f"{title}\n\n{subtitle}"


I18N = {
    "ru": {
        "reply_menu": "📂 Меню",
        "reply_wheel": "🎡 Колесо",
        "reply_broadcast": "📣 Рассылка",
        "reply_stats": "📊 Статистика",
        "reply_support": "🆘 Поддержка",
        "reply_language": "🌐 Язык",
        "main_title": "🧭 <b>Главное меню</b>",
        "main_subtitle": "",
        "sub_active": "активна",
        "sub_inactive": "не активна",
        "menu_subscription": "Подписка",
        "menu_accounts_count": "Аккаунтов добавлено",
        "section_billing_btn": "💳 Подписка и рефералка",
        "section_accounts_btn": "➕ Аккаунты",
        "section_actions_btn": "🚀 Запуск и чаты",
        "section_tools_btn": "🛠 Сервис",
        "section_admin_btn": "👑 Админ-раздел",
        "buy_sub": "💳 Купить подписку",
        "my_sub": "👤 Моя подписка",
        "trial": "🎁 Пробный доступ",
        "referral": "🎁 Рефералка",
        "add_account": "➕ Добавить аккаунт",
        "api": "⚙️ API",
        "logs": "📄 Логи",
        "delete_account": "❌ Удалить аккаунт",
        "account_health": "🩺 Проверить аккаунты",
        "proxy": "🌐 Прокси",
        "delete_old": "🧹 Удалить без сессии",
        "start_run": "▶️ Начать вход",
        "add_folders": "📁 ADD-папки",
        "stop": "⛔ Стоп",
        "resume": "▶️ Продолжить",
        "clear_chats": "🗑 Очистить чаты",
        "broadcast_chats": "📣 Рассылка",
        "support": "🆘 Поддержка",
        "back": "⬅️ Назад",
        "grant_sub_btn": "📄 Выдать подписку",
        "revoke_sub_btn": "🧾 Забрать подписку",
        "user_broadcast_btn": "📨 Рассылка пользователям",
        "admin_panel_btn": "🛠 Админ-панель",
        "language_btn": "🌐 Язык",
        "section_billing_title": "💳 <b>Подписка и рефералка</b>",
        "section_billing_sub": "Здесь покупка, пробный доступ, текущая подписка и реферальный баланс.",
        "section_accounts_title": "➕ <b>Аккаунты</b>",
        "section_accounts_sub": "Добавление аккаунта, настройка API, логи и управление сохранёнными сессиями.",
        "section_actions_title": "🚀 <b>Запуск и чаты</b>",
        "section_actions_sub": "Основные действия с аккаунтами: запуск, пауза, продолжение, ADD-папки и очистка.",
        "section_tools_title": "🛠 <b>Сервис</b>",
        "section_tools_sub": "Вспомогательные разделы: рассылка, статистика, язык и связь с поддержкой.",
        "section_admin_title": "🛠 <b>Админ-раздел</b>",
        "section_admin_sub": "Выдача и отзыв подписки, рассылка пользователям и служебные действия.",
        "welcome": "👋 <b>Привет!</b>\nЭто JoinFlow — бот, который сам вступает в чаты по ссылкам, собирает ADD-папки и делает рассылки с твоих аккаунтов.\n\nЧто умеет:\n• 🚀 массовый вход в чаты по списку ссылок\n• 📣 рассылка по чатам и в личные сообщения\n• 📁 ADD-папки из уже вступленных чатов\n• 🩺 проверка аккаунтов, прокси и логи\n• 📊 живая статистика в реальном времени\n\n🎁 Первые 24 часа — бесплатно.\nНажми <b>«📂 Меню»</b> ниже или выбери действие кнопками.",
        "ref_linked": "\n\n🎁 Реферальная привязка сохранена.\nПосле первой оплаченной подписки пригласившему человеку начислится бонус.",
        "support_text": f"🆘 <b>Поддержка</b>\nЕсли что-то не работает, напиши сюда: {SUPPORT_CONTACT}\n\nЛучше сразу приложить скрин и коротко описать, на каком шаге появилась проблема.",
        "broadcast_title": "📣 <b>Рассылка по чатам</b>\nНастрой сообщение и запусти рассылку с выбранного аккаунта.\n\nТекст: <b>{text_status}</b>\nКартинка: <b>{img_status}</b>\nЗадержка: <b>{delay}</b>",
        "text_set": "задан",
        "text_not_set": "не задан",
        "image_yes": "есть",
        "image_no": "нет",
        "language_title": "🌐 <b>Выбор языка</b>\nВыбери язык интерфейса бота.",
        "language_saved": "✅ Язык интерфейса сохранён: <b>Русский</b>",
        "lang_ru": "🇷🇺 Русский",
        "lang_en": "🇬🇧 English",
        "choose": "Выбери:",
        "profile_btn": "🏆 Профиль",
        "welcome_cta": "🚀 <b>Быстрый старт</b>\nЗабери 24 часа бесплатно или посмотри тарифы — это займёт меньше минуты.",
    },
    "en": {
        "reply_menu": "📂 Menu",
        "reply_wheel": "🎡 Wheel",
        "reply_broadcast": "📣 Broadcast",
        "reply_stats": "📊 Statistics",
        "reply_support": "🆘 Support",
        "reply_language": "🌐 Language",
        "main_title": "🧭 <b>Main Menu</b>",
        "main_subtitle": "",
        "sub_active": "active",
        "sub_inactive": "inactive",
        "menu_subscription": "Subscription",
        "menu_accounts_count": "Accounts added",
        "section_billing_btn": "💳 Subscription & referrals",
        "section_accounts_btn": "➕ Accounts",
        "section_actions_btn": "🚀 Launch & chats",
        "section_tools_btn": "🛠 Tools",
        "section_admin_btn": "👑 Admin",
        "buy_sub": "💳 Buy subscription",
        "my_sub": "👤 My subscription",
        "trial": "🎁 Trial access",
        "referral": "🎁 Referrals",
        "add_account": "➕ Add account",
        "api": "⚙️ API",
        "logs": "📄 Logs",
        "delete_account": "❌ Delete account",
        "account_health": "🩺 Check accounts",
        "proxy": "🌐 Proxies",
        "delete_old": "🧹 Remove missing sessions",
        "start_run": "▶️ Start joining",
        "add_folders": "📁 ADD folders",
        "stop": "⛔ Stop",
        "resume": "▶️ Resume",
        "clear_chats": "🗑 Clear chats",
        "broadcast_chats": "📣 Broadcast",
        "support": "🆘 Support",
        "back": "⬅️ Back",
        "grant_sub_btn": "📄 Grant subscription",
        "revoke_sub_btn": "🧾 Revoke subscription",
        "user_broadcast_btn": "📨 Broadcast to users",
        "admin_panel_btn": "🛠 Admin panel",
        "language_btn": "🌐 Language",
        "section_billing_title": "💳 <b>Subscription & Referrals</b>",
        "section_billing_sub": "Buy a subscription, start a trial, check current access and referral balance.",
        "section_accounts_title": "➕ <b>Accounts</b>",
        "section_accounts_sub": "Add accounts, configure API, open logs and manage saved sessions.",
        "section_actions_title": "🚀 <b>Launch & Chats</b>",
        "section_actions_sub": "Main account actions: start, pause, resume, ADD folders and chat cleanup.",
        "section_tools_title": "🛠 <b>Tools</b>",
        "section_tools_sub": "Helpful sections: broadcast, statistics, language and support.",
        "section_admin_title": "🛠 <b>Admin</b>",
        "section_admin_sub": "Grant and revoke subscriptions, broadcast to users and use admin tools.",
        "welcome": "👋 <b>Hello!</b>\nThis is JoinFlow — a bot that joins chats from links, builds ADD folders and sends broadcasts from your accounts.\n\nWhat it can do:\n• 🚀 bulk joining chats from a link list\n• 📣 broadcasts to chats and direct messages\n• 📁 ADD folders from joined chats\n• 🩺 account health checks, proxies and logs\n• 📊 live statistics in real time\n\n🎁 First 24 hours are free.\nTap <b>“📂 Menu”</b> below or pick an action with the buttons.",
        "ref_linked": "\n\n🎁 Referral link saved.\nAfter the first paid subscription, the inviter will receive a bonus.",
        "support_text": f"🆘 <b>Support</b>\nIf something does not work, write here: {SUPPORT_CONTACT}\n\nIt is best to send a screenshot and briefly describe the step where the issue appeared.",
        "broadcast_title": "📣 <b>Broadcast to chats</b>\nSet up the message and run the broadcast from the selected account.\n\nText: <b>{text_status}</b>\nImage: <b>{img_status}</b>\nDelay: <b>{delay}</b>",
        "text_set": "set",
        "text_not_set": "not set",
        "image_yes": "yes",
        "image_no": "no",
        "language_title": "🌐 <b>Choose Language</b>\nSelect the bot interface language.",
        "language_saved": "✅ Interface language saved: <b>English</b>",
        "lang_ru": "🇷🇺 Русский",
        "lang_en": "🇬🇧 English",
        "choose": "Choose:",
        "profile_btn": "🏆 Profile",
        "welcome_cta": "🚀 <b>Quick start</b>\nGrab 24 hours for free or check the plans — it takes less than a minute.",
    },
}


def get_user_lang(uid: int) -> str:
    with db() as c:
        row = c.execute("SELECT COALESCE(lang, 'ru') AS lang FROM users WHERE user_id=?", (uid,)).fetchone()
    lang = (row["lang"] if row else "ru") or "ru"
    return lang if lang in I18N else "ru"


def set_user_lang(uid: int, lang: str):
    lang = lang if lang in I18N else "ru"
    with db() as c:
        c.execute("INSERT OR IGNORE INTO users (user_id, created_ts, lang) VALUES (?,?,?)", (uid, now_ts(), lang))
        c.execute("UPDATE users SET lang=? WHERE user_id=?", (lang, uid))


def tr(uid: int, key: str, **kwargs) -> str:
    lang = get_user_lang(uid)
    text = I18N.get(lang, I18N["ru"]).get(key, I18N["ru"].get(key, key))
    return text.format(**kwargs) if kwargs else text


def language_kb(uid: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=tr(uid, "lang_ru"), callback_data="lang:set:ru"),
             InlineKeyboardButton(text=tr(uid, "lang_en"), callback_data="lang:set:en")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:home")],
        ]
    )


def localized_menu_caption(uid: int) -> str:
    accounts_count = len(list_accounts(uid))
    parts = [tr(uid, "main_title")]
    subtitle = tr(uid, "main_subtitle").strip()
    if subtitle:
        parts.append(subtitle)
    status_lines = (
        f"{tr(uid, 'menu_subscription')}: <b>{subscription_status_text(uid)}</b>\n"
        f"{tr(uid, 'menu_accounts_count')}: <b>{accounts_count}</b>"
    )
    bonus_line = daily_bonus_menu_line(uid)
    if bonus_line:
        status_lines += f"\n{bonus_line}"
    parts.append(status_lines)
    return "\n\n".join(parts)


def localized_section_caption(uid: int, title_key: str, subtitle_key: str) -> str:
    return f"{tr(uid, title_key)}\n\n{tr(uid, subtitle_key)}"


def normalize_button_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\ufe0f", "")).strip().lower()


def accounts_kb(uid: int, prefix: str):
    accs = list_accounts(uid)
    if not accs:
        return InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="Аккаунтов пока нет", callback_data="none")]]
        )
    rows = []
    for phone, _, last_used in accs:
        tail = f" · {fmt_ts(last_used)}" if last_used else ""
        rows.append([InlineKeyboardButton(text=f"📱 {phone}{tail}", callback_data=f"{prefix}:{phone}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def proxy_account_kb(uid: int):
    keyboard = accounts_kb(uid, "proxyacc")
    rows = list(keyboard.inline_keyboard)
    rows.append([InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:section_accounts")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def proxy_details_kb(uid: int, phone: str):
    rows = [
        [InlineKeyboardButton(text="➕ Добавить / изменить", callback_data=f"proxyset:{phone}")],
        [InlineKeyboardButton(text="🔎 Проверить подключение", callback_data=f"proxycheck:{phone}")],
    ]
    if get_account_proxy(uid, phone):
        rows.append([InlineKeyboardButton(text="🗑 Удалить прокси", callback_data=f"proxydel:{phone}")])
    rows.append([InlineKeyboardButton(text="⬅️ К аккаунтам", callback_data="ui:proxy")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Promo codes and Wheel of Fortune ---

PROMO_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalize_promo_code(value: str) -> str:
    text = str(value or "")
    match = re.search(r"JF[\s\-_]*([A-Za-z0-9]{6})", text, flags=re.IGNORECASE)
    if match:
        return "JF-" + match.group(1).upper()
    raw = re.sub(r"[^A-Za-z0-9]", "", text).upper()
    if len(raw) == 6:
        return "JF-" + raw
    return raw


def get_promo(code: str) -> Optional[dict]:
    code = normalize_promo_code(code)
    if not code:
        return None
    with db() as c:
        row = c.execute(
            """
            SELECT code, user_id, percent, expires_ts, used_ts, created_ts, source
            FROM promo_codes
            WHERE code=?
            """,
            (code,),
        ).fetchone()
    return dict(row) if row else None


def validate_promo_for_user(code: str, uid: int, ts: Optional[int] = None) -> Tuple[Optional[dict], str]:
    ts = now_ts() if ts is None else int(ts)
    promo = get_promo(code)
    if not promo:
        return None, "not_found"
    if int(promo["user_id"]) != int(uid):
        return None, "not_yours"
    if int(promo["used_ts"] or 0) > 0:
        return None, "used"
    if int(promo["expires_ts"] or 0) <= ts:
        return None, "expired"
    return promo, ""


def promo_error_text(code: str) -> str:
    if code == "not_found":
        return "❌ Промокод не найден. Проверь код и попробуй снова."
    if code == "not_yours":
        return "❌ Этот промокод выдан другому пользователю."
    if code == "used":
        return "❌ Этот промокод уже использован."
    if code == "expired":
        return "⌛ Срок действия промокода истёк. Крути колесо фортуны ещё раз!"
    return "❌ Не удалось применить промокод."


def create_promo_code(
    uid: int,
    percent: int,
    ttl_seconds: int = PROMO_CODE_TTL_SECONDS,
    source: str = "wheel",
    ts: Optional[int] = None,
) -> dict:
    ts = now_ts() if ts is None else int(ts)
    rng = random.SystemRandom()
    code = ""
    for _ in range(30):
        candidate = "JF-" + "".join(rng.choice(PROMO_ALPHABET) for _ in range(6))
        if get_promo(candidate) is None:
            code = candidate
            break
    if not code:
        raise RuntimeError("promo_generation_failed")
    expires_ts = ts + int(ttl_seconds)
    with db() as c:
        c.execute(
            """
            INSERT INTO promo_codes (code, user_id, percent, expires_ts, used_ts, created_ts, source)
            VALUES (?,?,?,?,0,?,?)
            """,
            (code, int(uid), int(percent), expires_ts, ts, source),
        )
    return {
        "code": code,
        "user_id": int(uid),
        "percent": int(percent),
        "expires_ts": expires_ts,
        "used_ts": 0,
        "created_ts": ts,
        "source": source,
    }


def select_promo(uid: int, code: str, ts: Optional[int] = None) -> Tuple[Optional[dict], str]:
    promo, error = validate_promo_for_user(code, uid, ts)
    if not promo:
        return None, error
    with db() as c:
        c.execute(
            """
            INSERT INTO promo_selected (user_id, code, ts)
            VALUES (?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET code=excluded.code, ts=excluded.ts
            """,
            (int(uid), promo["code"], now_ts() if ts is None else int(ts)),
        )
    return promo, ""


def clear_selected_promo(uid: int):
    with db() as c:
        c.execute("DELETE FROM promo_selected WHERE user_id=?", (int(uid),))


def get_selected_promo(uid: int, ts: Optional[int] = None) -> Optional[dict]:
    with db() as c:
        row = c.execute("SELECT code FROM promo_selected WHERE user_id=?", (int(uid),)).fetchone()
    if not row:
        return None
    promo, _ = validate_promo_for_user(row["code"], uid, ts)
    if not promo:
        clear_selected_promo(uid)
        return None
    return promo


def apply_promo_to_price(usd: float, promo: Optional[dict]) -> float:
    base = float(usd)
    if not promo:
        return _clean_price(base)
    discounted = round(base * (100.0 - float(promo["percent"])) / 100.0, 2)
    return _clean_price(max(PROMO_CODE_MIN_PRICE_USD, discounted))


def promo_summary_line(uid: int) -> str:
    promo = get_selected_promo(uid)
    if not promo:
        return ""
    return (
        f"🎟 Промокод <code>{html.escape(promo['code'])}</code>: "
        f"<b>−{int(promo['percent'])}%</b> на любой тариф · до {fmt_ts(int(promo['expires_ts']))}"
    )


def mark_promo_used(code: str):
    code = normalize_promo_code(code)
    if not code:
        return
    with db() as c:
        c.execute("UPDATE promo_codes SET used_ts=? WHERE code=? AND used_ts=0", (now_ts(), code))


def add_referral_balance(uid: int, amount: float) -> float:
    amount = round(max(0.0, float(amount)), 2)
    if amount <= 0:
        return 0.0
    ts = now_ts()
    with db() as c:
        c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (int(uid), ts))
        c.execute(
            """
            UPDATE users
            SET
                ref_balance_usd = COALESCE(ref_balance_usd, 0) + ?,
                ref_total_earned_usd = COALESCE(ref_total_earned_usd, 0) + ?
            WHERE user_id=?
            """,
            (amount, amount, int(uid)),
        )
    return amount


def wheel_prize_index(prize_id: str) -> int:
    for index, prize in enumerate(WHEEL_PRIZES):
        if prize["id"] == prize_id:
            return index
    return -1


def pick_wheel_prize_index(rng=None) -> int:
    rng = rng or random
    total = sum(int(prize["weight"]) for prize in WHEEL_PRIZES)
    roll = rng.random() * total
    current = 0.0
    for index, prize in enumerate(WHEEL_PRIZES):
        current += int(prize["weight"])
        if roll < current:
            return index
    return len(WHEEL_PRIZES) - 1


def get_wheel_state(uid: int, ts: Optional[int] = None) -> dict:
    ts = now_ts() if ts is None else int(ts)
    with db() as c:
        row = c.execute(
            "SELECT last_spin_ts, spins_count, last_prize_id FROM wheel_spins WHERE user_id=?",
            (int(uid),),
        ).fetchone()
    last_spin_ts = int(row["last_spin_ts"] or 0) if row else 0
    next_spin_ts = last_spin_ts + WHEEL_COOLDOWN_SECONDS if last_spin_ts else 0
    active = sub_active(uid) or is_admin(uid)
    return {
        "last_spin_ts": last_spin_ts,
        "spins_count": int(row["spins_count"] or 0) if row else 0,
        "last_prize_id": str(row["last_prize_id"] or "") if row else "",
        "next_spin_ts": next_spin_ts,
        "remaining": max(0, next_spin_ts - ts),
        "active": active,
        "can_spin": active and next_spin_ts <= ts,
    }


def spin_wheel(
    uid: int,
    forced_prize_id: Optional[str] = None,
    ts: Optional[int] = None,
) -> dict:
    """Spin once and apply the prize immediately. Raises RuntimeError('no_sub'|'cooldown')."""
    ts = now_ts() if ts is None else int(ts)
    if not (sub_active(uid) or is_admin(uid)):
        raise RuntimeError("no_sub")
    state = get_wheel_state(uid, ts)
    if state["next_spin_ts"] > ts:
        raise RuntimeError("cooldown")
    if forced_prize_id:
        index = wheel_prize_index(forced_prize_id)
        if index < 0:
            raise ValueError("unknown_prize")
    else:
        index = pick_wheel_prize_index()
    prize = WHEEL_PRIZES[index]
    result = {
        "prize": prize,
        "index": index,
        "new_expire": sub_expire(uid),
        "promo": None,
        "promo_selected": False,
        "balance_added": 0.0,
    }
    if prize["kind"] == "hours":
        result["new_expire"] = extend_subscription_seconds(uid, int(prize["value"]) * 3600)
    elif prize["kind"] == "days":
        result["new_expire"] = extend_subscription_seconds(uid, int(prize["value"]) * 86400)
    elif prize["kind"] == "balance":
        result["balance_added"] = add_referral_balance(uid, float(prize["value"]))
    elif prize["kind"] == "promo":
        promo = create_promo_code(uid, int(prize["value"]), ts=ts)
        result["promo"] = promo
        if get_selected_promo(uid, ts) is None:
            select_promo(uid, promo["code"], ts)
            result["promo_selected"] = True
    with db() as c:
        c.execute(
            """
            INSERT INTO wheel_spins (user_id, last_spin_ts, spins_count, last_prize_id)
            VALUES (?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
                last_spin_ts=excluded.last_spin_ts,
                spins_count=excluded.spins_count,
                last_prize_id=excluded.last_prize_id
            """,
            (int(uid), ts, int(state["spins_count"]) + 1, prize["id"]),
        )
    return result


def wheel_button_label(uid: int) -> str:
    return "🎰 Wheel of Fortune" if get_user_lang(uid) == "en" else "🎰 Колесо фортуны"


def wheel_panel_text(uid: int) -> str:
    en = get_user_lang(uid) == "en"
    state = get_wheel_state(uid)
    if en:
        lines = [
            "🎰 <b>Wheel of Fortune</b>",
            "",
            "Spin once a day and win a prize — it is applied instantly.",
            "",
            "<b>Prizes:</b>",
            "• +1, +2, +4 or +8 hours of subscription",
            "• +1 day of subscription",
            "• $0.25 to referral balance",
            "• a −10% or −15% promo code for 24 hours",
            "",
        ]
        if not state["active"]:
            lines.append("🔒 The wheel is available with an active subscription or trial.")
        elif state["can_spin"]:
            lines.append("✅ <b>A free spin is available!</b> Press the button below.")
        else:
            lines.append(f"⏳ Next spin in <b>{fmt_left(state['remaining'], 'en')}</b>.")
        lines.append(f"Total spins: <b>{state['spins_count']}</b>")
        return "\n".join(lines)
    lines = [
        "🎰 <b>Колесо фортуны</b>",
        "",
        "Крути колесо раз в день и забирай приз — он начисляется сразу.",
        "",
        "<b>Призы:</b>",
        "• +1, +2, +4 или +8 часов подписки",
        "• +1 день подписки",
        "• $0.25 на реферальный баланс",
        "• промокод −10% или −15% на 24 часа",
        "",
    ]
    if not state["active"]:
        lines.append("🔒 Колесо доступно с активной подпиской или в пробном периоде.")
    elif state["can_spin"]:
        lines.append("✅ <b>Доступно бесплатное вращение!</b> Нажми кнопку ниже.")
    else:
        lines.append(f"⏳ Следующее вращение через <b>{fmt_left(state['remaining'])}</b>.")
    lines.append(f"Всего вращений: <b>{state['spins_count']}</b>")
    return "\n".join(lines)


def wheel_kb(uid: int):
    en = get_user_lang(uid) == "en"
    state = get_wheel_state(uid)
    rows = []
    if not state["active"]:
        if not trial_used(uid) and not sub_active(uid) and not is_admin(uid):
            rows.append([InlineKeyboardButton(text="🎁 Попробовать 24 ч бесплатно", callback_data="ui:trial")])
        rows.append([InlineKeyboardButton(text="💳 Купить подписку", callback_data="ui:buy")])
    elif state["can_spin"]:
        rows.append([InlineKeyboardButton(text="🎰 Крутить колесо" if not en else "🎰 Spin the wheel", callback_data="wheel:spin")])
    else:
        text = f"⏳ Следующее вращение через {fmt_left(state['remaining'])}" if not en else f"⏳ Next spin in {fmt_left(state['remaining'], 'en')}"
        rows.append([InlineKeyboardButton(text=text, callback_data="ui:wheel")])
    if WEB_ENABLED:
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "🎡 Крутить в приложении",
                        "🎡 Spin in the app",
                        "🌐 Крутить в браузере",
                        "🌐 Spin in browser",
                    ),
                    "wheel",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="💳 Подписка" if not en else "💳 Subscription", callback_data="ui:buy"),
            InlineKeyboardButton(text="⬅️ В меню" if not en else "⬅️ Menu", callback_data="ui:home"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_wheel_panel(chat_id: int, uid: int):
    await send_panel_photo(chat_id, "wheel", wheel_panel_text(uid), reply_markup=wheel_kb(uid))


def wheel_result_text(result: dict, uid: int) -> str:
    prize = result["prize"]
    en = get_user_lang(uid) == "en"
    lines = ["🎉 <b>Победа!</b>" if not en else "🎉 <b>You win!</b>", ""]
    if prize["kind"] in {"hours", "days"}:
        value = int(prize["value"])
        if prize["kind"] == "hours":
            unit = f"{value} ч"
            if en:
                lines.append(f"Колесо остановилось на секторе <b>+{value}h</b>.")
            else:
                lines.append(f"Колесо остановилось на секторе <b>+{value} ч</b>.")
        else:
            unit = "1 день"
            lines.append(f"Колесо остановилось на секторе <b>+{value} дн.</b>")
        lines.append(f"⏳ К подписке добавлено: <b>{unit}</b>")
        lines.append(f"Подписка активна до: <b>{fmt_ts(int(result['new_expire']))}</b>")
    elif prize["kind"] == "balance":
        lines.append(f"💸 Сектор <b>${float(prize['value']):.2f}</b> — деньги зачислены на реферальный баланс.")
        summary = get_referral_summary(uid)
        lines.append(f"Баланс: <b>${fmt_usd(summary['balance_usd'])}</b>")
    elif prize["kind"] == "promo":
        promo = result["promo"]
        lines.append(f"🎟 Сектор <b>−{int(prize['value'])}%</b> — твой промокод на подписку:")
        lines.append(f"<code>{html.escape(promo['code'])}</code>")
        lines.append(f"Действует до: <b>{fmt_ts(int(promo['expires_ts']))}</b>")
        if result.get("promo_selected"):
            lines.append("")
            lines.append("✅ Промокод уже применён к следующей покупке — просто нажми «💳 Купить со скидкой».")
        else:
            lines.append("")
            lines.append("Введи его в разделе «💳 Подписка» → «🎟 Ввести промокод».")
    lines.append("")
    lines.append("Следующее вращение — через 24 часа. Заходи ежедневно! 🔥" if not en else "Next spin in 24 hours. Come back daily! 🔥")
    return "\n".join(lines)


def wheel_result_kb(uid: int, result: dict):
    rows = []
    if result["prize"]["kind"] == "promo":
        rows.append([InlineKeyboardButton(text="💳 Купить со скидкой", callback_data="ui:buy")])
    else:
        rows.append([InlineKeyboardButton(text="💳 Подписка", callback_data="ui:buy")])
    if WEB_ENABLED:
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "🎡 Колесо в приложении",
                        "🎡 Wheel in the app",
                        "🌐 Колесо в браузере",
                        "🌐 Wheel in browser",
                    ),
                    "wheel",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="🏆 Профиль", callback_data="ui:profile"),
            InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def handle_wheel_spin(cb: CallbackQuery, uid: int):
    try:
        result = spin_wheel(uid)
    except RuntimeError as e:
        if str(e) == "no_sub":
            await send_wheel_panel(cb.message.chat.id, uid)
            return
        await send_wheel_panel(cb.message.chat.id, uid)
        return
    except Exception as e:
        await cb.message.answer(f"❌ Не удалось крутить колесо: <b>{html.escape(str(e))}</b>")
        return
    try:
        await cb.message.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="↩️ К колесу", callback_data="ui:wheel")]]
            )
        )
    except Exception:
        pass
    result_caption = wheel_result_text(result, uid)
    result_kb = wheel_result_kb(uid, result)
    sent_animation = False
    if len(result_caption) <= 1024:
        try:
            gif_path = await asyncio.to_thread(build_wheel_animation, result["index"])
            await bot.send_animation(
                cb.message.chat.id,
                FSInputFile(gif_path),
                caption=result_caption,
                reply_markup=result_kb,
            )
            sent_animation = True
        except Exception:
            sent_animation = False
    if not sent_animation:
        await send_panel_photo(
            cb.message.chat.id,
            "wheel_result",
            result_caption,
            reply_markup=result_kb,
            image_path=build_wheel_image(result["index"]),
        )


# --- Pricing, paywall and purchase flow ---
# `PLANS` holds the factory defaults. Admins can override prices at runtime via
# the «💰 Цены и тарифы» screen; overrides are stored in the `plan_prices` table
# and merged on top of the defaults by `get_plans()`.

MIN_PLAN_PRICE_USD = 0.5
MAX_PLAN_PRICE_USD = 100000.0


def _default_plans() -> dict:
    return {m: dict(plan) for m, plan in PLANS.items()}


def _clean_price(value) -> float:
    value = round(float(value), 2)
    if abs(value - round(value)) < 0.005:
        return float(int(round(value)))
    return value


def fmt_price(value) -> str:
    value = float(value)
    if abs(value - round(value)) < 0.005:
        return str(int(round(value)))
    return f"{value:.2f}"


def get_plans() -> dict:
    """Effective plans: defaults from PLANS with admin overrides from the DB."""
    plans = _default_plans()
    with db() as c:
        rows = c.execute("SELECT months, usd, old_usd FROM plan_prices").fetchall()
    for row in rows:
        months = int(row["months"])
        if months not in plans:
            continue
        usd = float(row["usd"] or 0)
        if usd <= 0:
            continue
        old = float(row["old_usd"] or 0)
        plans[months]["usd"] = _clean_price(usd)
        if old > usd:
            plans[months]["old_usd"] = _clean_price(old)
        else:
            plans[months].pop("old_usd", None)
    return plans


def set_plan_price(months: int, usd: Optional[float] = None, old_usd: Optional[float] = None, clear_discount: bool = False) -> dict:
    """Change the price and/or crossed-out price of a plan. Returns the updated plan.

    Raises ValueError with a short code: unknown_plan, price_too_low,
    price_too_high, old_too_low, old_must_exceed_price.
    """
    months = int(months)
    plans = get_plans()
    if months not in plans:
        raise ValueError("unknown_plan")
    current = plans[months]
    new_usd = _clean_price(current["usd"] if usd is None else usd)
    if new_usd < MIN_PLAN_PRICE_USD:
        raise ValueError("price_too_low")
    if new_usd > MAX_PLAN_PRICE_USD:
        raise ValueError("price_too_high")
    current_old = _clean_price(current.get("old_usd") or 0)
    if clear_discount:
        new_old = 0.0
    elif old_usd is None:
        new_old = current_old
    else:
        new_old = _clean_price(old_usd)
        if new_old < 0:
            raise ValueError("old_too_low")
        if 0 < new_old <= new_usd:
            raise ValueError("old_must_exceed_price")
    if new_old <= new_usd:
        new_old = 0.0
    with db() as c:
        c.execute(
            """
            INSERT INTO plan_prices (months, usd, old_usd, updated_ts)
            VALUES (?,?,?,?)
            ON CONFLICT(months) DO UPDATE SET
                usd=excluded.usd,
                old_usd=excluded.old_usd,
                updated_ts=excluded.updated_ts
            """,
            (months, float(new_usd), float(new_old), now_ts()),
        )
    updated = _default_plans()[months]
    updated["usd"] = new_usd
    if new_old > new_usd:
        updated["old_usd"] = new_old
    else:
        updated.pop("old_usd", None)
    return updated


def reset_plan_prices(months: Optional[int] = None):
    with db() as c:
        if months is None:
            c.execute("DELETE FROM plan_prices")
        else:
            c.execute("DELETE FROM plan_prices WHERE months=?", (int(months),))


def parse_price_input(text: str) -> Optional[float]:
    raw = (text or "").strip().replace(",", ".").replace("$", "").replace(" ", "")
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return round(value, 2)


def min_plan_usd() -> float:
    return float(min(float(plan["usd"]) for plan in get_plans().values()))


def months_word(months: int) -> str:
    months = int(months)
    if months % 10 == 1 and months % 100 != 11:
        return f"{months} месяц"
    if months % 10 in (2, 3, 4) and months % 100 not in (12, 13, 14):
        return f"{months} месяца"
    return f"{months} месяцев"


def plan_saving_usd(plan: dict) -> float:
    old = float(plan.get("old_usd") or 0)
    return max(0.0, round(old - float(plan["usd"]), 2))


def plan_saving_percent(plan: dict) -> int:
    old = float(plan.get("old_usd") or 0)
    price = float(plan["usd"])
    if old <= price or old <= 0:
        return 0
    return int((1 - price / old) * 100 + 0.5)


def plan_per_month(plan: dict) -> float:
    return float(plan["usd"]) / max(1.0, float(plan["days"]) / 30.0)


def plan_button_text(months: int, plan: dict, promo: Optional[dict] = None) -> str:
    if promo:
        final_price = apply_promo_to_price(plan["usd"], promo)
        return f"⭐ {months_word(months)} — ${fmt_price(final_price)} (вместо ${fmt_price(plan['usd'])})"
    text = f"⭐ {months_word(months)} — ${fmt_price(plan['usd'])}"
    saving = plan_saving_percent(plan)
    if saving:
        text += f" · −{saving}%"
    return text


def buy_features_lines() -> List[str]:
    return [
        "• 🚀 вход в чаты по ссылкам без ограничений",
        "• 📣 рассылка по чатам и в личные сообщения",
        "• 📁 ADD-папки и живая статистика",
        "• 🩺 проверка аккаунтов и работа через прокси",
        "• 🎁 ежедневный бонус часов к подписке",
    ]


def plan_price_lines() -> List[str]:
    lines = []
    for m, plan in get_plans().items():
        saving = plan_saving_percent(plan)
        line = f"• {months_word(m)} — <b>${fmt_price(plan['usd'])}</b> (~${plan_per_month(plan):.2f}/мес)"
        if saving:
            line += f", выгода −{saving}%"
        lines.append(line)
    return lines


def plan_details_text(months: int, uid: Optional[int] = None) -> str:
    plan = get_plans()[months]
    lines = [
        f"⭐ <b>Тариф «{months_word(months)}»</b>",
        "",
        f"Стоимость: <b>${fmt_price(plan['usd'])}</b> (~${plan_per_month(plan):.2f}/мес)",
    ]
    saving = plan_saving_percent(plan)
    if saving:
        lines.append(
            f"Выгода: <b>−{saving}%</b> — экономия <b>${fmt_price(plan_saving_usd(plan))}</b> "
            f"от обычной цены ${fmt_price(plan['old_usd'])}"
        )
    promo = get_selected_promo(uid) if uid is not None else None
    if promo:
        final_price = apply_promo_to_price(plan["usd"], promo)
        lines.append(
            f"🎟 Промокод <code>{html.escape(promo['code'])}</code> (−{int(promo['percent'])}%): "
            f"итог <b>${fmt_price(final_price)}</b>"
        )
    lines.extend(["", "Входит всё, что есть в боте:"])
    lines.extend(buy_features_lines())
    lines.extend(["", "Выбери валюту для оплаты:"])
    return "\n".join(lines)


def buy_panel_text(uid: Optional[int] = None, lead: str = "") -> str:
    lines = []
    if lead:
        lines.extend([lead, ""])
    lines.extend(["💎 <b>Подписка JoinFlow</b>", "", "Что открывается:"])
    lines.extend(buy_features_lines())
    lines.extend(["", "🔥 <b>Тарифы:</b>"])
    lines.extend(plan_price_lines())
    lines.append("")
    if uid is not None and (sub_active(uid) or is_admin(uid)):
        lines.append(f"Сейчас у тебя: <b>{subscription_status_text(uid)}</b>")
        lines.append("Продление добавит дни к текущему сроку.")
    elif uid is not None and not trial_used(uid):
        lines.append("🎁 Есть <b>24 часа бесплатно</b> — кнопка ниже.")
    elif uid is not None:
        lines.append(f"Сейчас: <b>{subscription_status_text(uid)}</b>")
    if uid is not None:
        promo_line = promo_summary_line(uid)
        if promo_line:
            lines.extend(["", promo_line])
    return "\n".join(lines)


def paywall_text(uid: int, feature: str = "") -> str:
    lines = []
    if feature:
        lines.append(f"🔒 <b>{html.escape(feature)} — доступно по подписке</b>")
    else:
        lines.append("🔒 <b>Раздел доступен по подписке</b>")
    lines.extend(["", "С подпиской открывается:"])
    lines.extend(buy_features_lines())
    lines.extend(["", "🔥 <b>Тарифы:</b>"])
    lines.extend(plan_price_lines())
    lines.append("")
    if not sub_active(uid) and not trial_used(uid) and not is_admin(uid):
        lines.append("🎁 Есть <b>24 часа бесплатно</b> — кнопка ниже.")
    else:
        lines.append(f"Сейчас: <b>{subscription_status_text(uid)}</b>")
    return "\n".join(lines)


def buy_plan_kb(uid: Optional[int] = None):
    rows = []
    promo = get_selected_promo(uid) if uid is not None else None
    for m, plan in get_plans().items():
        rows.append(
            [InlineKeyboardButton(text=plan_button_text(m, plan, promo), callback_data=f"buy:plan:{m}")]
        )
    if uid is not None and not sub_active(uid) and not trial_used(uid):
        rows.append([InlineKeyboardButton(text="🎁 Попробовать 24 ч бесплатно", callback_data="ui:trial")])
    if promo:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🎟 Промокод −{int(promo['percent'])}% применён · убрать",
                    callback_data="buy:promo_clear",
                )
            ]
        )
    else:
        rows.append([InlineKeyboardButton(text="🎟 Ввести промокод", callback_data="buy:promo")])
    rows.append(
        [
            InlineKeyboardButton(text="🎰 Колесо фортуны", callback_data="ui:wheel"),
            InlineKeyboardButton(text="🧾 Моя подписка", callback_data="ui:my_sub"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_prices_text() -> str:
    plans = get_plans()
    lines = ["💰 <b>Цены и тарифы</b>", "", "Сейчас пользователи видят такие тарифы:"]
    for m, plan in plans.items():
        saving = plan_saving_percent(plan)
        line = f"• {months_word(m)} — <b>${fmt_price(plan['usd'])}</b> (~${plan_per_month(plan):.2f}/мес)"
        if saving:
            line += f", зачёркнуто ${fmt_price(plan['old_usd'])}, выгода −{saving}%"
        lines.append(line)
    lines.extend(
        [
            "",
            "Нажми на тариф, чтобы изменить цену или скидку. Изменения действуют сразу: "
            "новые счета создаются по новой цене, уже выставленные счета не меняются.",
        ]
    )
    return "\n".join(lines)


def admin_prices_kb():
    rows = []
    for m, plan in get_plans().items():
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"✏️ {months_word(m)} — ${fmt_price(plan['usd'])}",
                    callback_data=f"admin:price:{m}",
                )
            ]
        )
    rows.append([InlineKeyboardButton(text="♻️ Сбросить все цены", callback_data="admin:prices:reset")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="ui:section_admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_plan_text(months: int) -> str:
    plan = get_plans()[months]
    price = float(plan["usd"])
    old = float(plan.get("old_usd") or 0)
    saving = plan_saving_percent(plan)
    lines = [
        f"✏️ <b>Тариф «{months_word(months)}»</b>",
        "",
        f"Цена для пользователей: <b>${fmt_price(price)}</b>",
    ]
    if saving and old > price:
        lines.append(
            f"Старая цена (зачёркнутая): <b>${fmt_price(old)}</b>\n"
            f"Скидка: <b>−{saving}%</b> (−${fmt_price(plan_saving_usd(plan))})"
        )
    else:
        lines.append("Старая цена: <b>нет</b> (скидка не показывается)")
    lines.extend(
        [
            f"Цена за месяц: <b>~${plan_per_month(plan):.2f}</b>",
            f"Срок подписки: <b>{int(plan['days'])} дн.</b>",
            "",
            "Выбери, что изменить:",
        ]
    )
    return "\n".join(lines)


def admin_plan_kb(months: int):
    plan = get_plans()[months]
    has_discount = plan_saving_percent(plan) > 0
    rows = [
        [InlineKeyboardButton(text="💵 Изменить цену", callback_data=f"admin:pricedit:{months}:usd")],
        [
            InlineKeyboardButton(
                text="🏷 Изменить старую цену" if has_discount else "🏷 Добавить скидку (старую цену)",
                callback_data=f"admin:pricedit:{months}:old",
            )
        ],
    ]
    if has_discount:
        rows.append([InlineKeyboardButton(text="🚫 Убрать скидку", callback_data=f"admin:pricedel:{months}")])
    rows.append([InlineKeyboardButton(text="♻️ Сбросить тариф", callback_data=f"admin:pricereset:{months}")])
    rows.append([InlineKeyboardButton(text="⬅️ К тарифам", callback_data="ui:admin_prices")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_price_error_text(code: str, months: int) -> str:
    plans = get_plans()
    price = float(plans[months]["usd"]) if months in plans else 0.0
    if code == "old_must_exceed_price":
        return (
            f"❌ Старая цена должна быть больше текущей цены тарифа (${fmt_price(price)}).\n"
            "Пришли другое число или <code>0</code>, чтобы убрать скидку."
        )
    if code == "price_too_low":
        return f"❌ Минимальная цена — <b>${fmt_price(MIN_PLAN_PRICE_USD)}</b>. Пришли число больше."
    if code == "price_too_high":
        return f"❌ Слишком большая цена. Максимум — <b>${fmt_price(MAX_PLAN_PRICE_USD)}</b>."
    if code == "old_too_low":
        return "❌ Старая цена не может быть отрицательной."
    return "❌ Не удалось сохранить цену. Проверь число и попробуй снова."


def buy_asset_kb(months: int):
    rows = [[InlineKeyboardButton(text=f"💱 {asset}", callback_data=f"buy:asset:{months}:{asset}")] for asset in ASSETS]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="ui:buy")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def buy_invoice_kb(url: str, invoice_id: Optional[int] = None):
    rows = [[InlineKeyboardButton(text="💳 Перейти к оплате", url=url)]]
    if invoice_id is not None:
        rows.append([InlineKeyboardButton(text="🔄 Я оплатил — проверить", callback_data=f"buy:check:{invoice_id}")])
    rows.append([InlineKeyboardButton(text="⬅️ К тарифам", callback_data="ui:buy")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def trial_or_buy_kb(uid: int):
    rows = []
    if not trial_used(uid) and not sub_active(uid) and not is_admin(uid):
        rows.append([InlineKeyboardButton(text="🎁 Попробовать 24 ч бесплатно", callback_data="ui:trial")])
    rows.append([InlineKeyboardButton(text="💳 Купить подписку", callback_data="ui:buy")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def welcome_cta_kb(uid: int):
    rows = []
    if not sub_active(uid) and not trial_used(uid) and not is_admin(uid):
        rows.append([InlineKeyboardButton(text="🎁 Попробовать 24 часа бесплатно", callback_data="ui:trial")])
    rows.append([InlineKeyboardButton(text="💎 Тарифы и подписка", callback_data="ui:buy")])
    rows.append([InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="ui:add_acc")])
    rows.append([InlineKeyboardButton(text="🏆 Профиль и бонусы", callback_data="ui:profile")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def trial_activated_kb(uid: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="ui:add_acc")],
            [InlineKeyboardButton(text="🎁 Забрать бонус дня", callback_data="ui:bonus"),
             InlineKeyboardButton(text="💳 Тарифы", callback_data="ui:buy")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
        ]
    )


async def send_buy_panel(chat_id: int, uid: int, lead: str = ""):
    await send_panel_photo(chat_id, "pricing", buy_panel_text(uid, lead), reply_markup=buy_plan_kb(uid))


async def send_paywall(chat_id: int, uid: int, feature: str = ""):
    await send_panel_photo(
        chat_id,
        "billing",
        paywall_text(uid, feature),
        reply_markup=trial_or_buy_kb(uid),
    )


async def handle_daily_bonus_claim(chat_id: int, uid: int):
    if not (sub_active(uid) or is_admin(uid)):
        text = (
            "🎁 <b>Бонус дня</b>\n\n"
            "Каждый день с подпиской можно забирать бонус — от <b>+1 ч</b> до <b>+12 ч</b> к сроку подписки.\n"
            "Чем длиннее серия, тем больше бонус 🔥\n\n"
            "Бонус доступен с активной подпиской."
        )
        await send_panel_photo(chat_id, "bonus", text, reply_markup=trial_or_buy_kb(uid))
        return

    state = get_daily_bonus_state(uid)
    if daily_bonus_claimed_today(uid):
        tomorrow_hours = daily_bonus_hours_for_streak(state["streak"] + 1)
        text = (
            "🎁 <b>Бонус дня</b>\n\n"
            f"Сегодняшний бонус уже получен: <b>+{state['last_bonus_hours']} ч</b>\n"
            f"🔥 Серия: <b>{state['streak']} дн.</b> · всего бонусов: <b>{state['total_hours']} ч</b>\n"
            f"Подписка активна до: <b>{fmt_ts(sub_expire(uid))}</b>\n\n"
            f"Завтра бонус будет <b>+{tomorrow_hours} ч</b> — заходи, чтобы не пропустить!"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")]])
        await send_panel_photo(chat_id, "bonus", text, reply_markup=kb)
        return

    try:
        hours, streak, new_exp = claim_daily_bonus(uid)
    except RuntimeError as e:
        if str(e) == "no_sub":
            await send_paywall(chat_id, uid, "🎁 Бонус дня")
        else:
            await send_panel_photo(
                chat_id,
                "bonus",
                "🎁 Бонус дня уже получен сегодня. Возвращайся завтра!",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")]]
                ),
            )
        return

    if streak < len(DAILY_BONUS_HOURS):
        tail = f"Завтра бонус вырастет до <b>+{daily_bonus_hours_for_streak(streak + 1)} ч</b> — не пропусти!"
    else:
        tail = "Ты на максимальном бонусе — забирай <b>+12 ч</b> каждый день!"
    text = (
        "🎉 <b>Бонус дня получен!</b>\n\n"
        f"Начислено: <b>+{hours} ч</b> к подписке\n"
        f"🔥 Серия: <b>{streak} дн.</b>\n"
        f"Подписка активна до: <b>{fmt_ts(new_exp)}</b>\n\n"
        f"{tail}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 Продлить подписку", callback_data="ui:buy"),
             InlineKeyboardButton(text="🏆 Профиль", callback_data="ui:profile")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
        ]
    )
    await send_panel_photo(chat_id, "bonus", text, reply_markup=kb)


# --- Profile, levels and achievements ---

PROFILE_LEVELS = (
    (0, "🌱 Новичок"),
    (50, "⚡ Активный"),
    (200, "🚀 Про"),
    (1000, "👑 Легенда"),
)


def user_growth_stats(uid: int) -> dict:
    with db() as c:
        accounts_count = int(
            c.execute("SELECT COUNT(*) AS cnt FROM accounts WHERE user_id=?", (uid,)).fetchone()["cnt"]
        )
        joined = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM logs WHERE user_id=? AND level='JOIN_OK'", (uid,)
            ).fetchone()["cnt"]
        )
        chat_sent = int(
            c.execute(
                "SELECT COALESCE(SUM(sent), 0) AS cnt FROM broadcast_runs WHERE user_id=?", (uid,)
            ).fetchone()["cnt"]
        )
        dm_sent = int(
            c.execute(
                "SELECT COALESCE(SUM(sent), 0) AS cnt FROM dm_broadcast_runs WHERE user_id=?", (uid,)
            ).fetchone()["cnt"]
        )
        paid_orders = int(
            c.execute(
                "SELECT COUNT(*) AS cnt FROM invoices WHERE user_id=? AND status='paid'", (uid,)
            ).fetchone()["cnt"]
        )
        created_row = c.execute("SELECT created_ts FROM users WHERE user_id=?", (uid,)).fetchone()
    summary = get_referral_summary(uid)
    bonus_state = get_daily_bonus_state(uid)
    created_ts = int(created_row["created_ts"] or 0) if created_row else 0
    days_with_bot = max(1, (now_ts() - created_ts) // 86400 + 1) if created_ts else 1
    total_sent = chat_sent + dm_sent
    activated_invited = int(summary["activated_count"])
    score = joined + total_sent + accounts_count * 20 + activated_invited * 50 + paid_orders * 100
    return {
        "accounts": accounts_count,
        "joined": joined,
        "chat_sent": chat_sent,
        "dm_sent": dm_sent,
        "total_sent": total_sent,
        "paid_orders": paid_orders,
        "days_with_bot": days_with_bot,
        "score": score,
        "invited": int(summary["invited_count"]),
        "activated_invited": activated_invited,
        "streak": int(bonus_state["streak"]),
        "total_bonus_hours": int(bonus_state["total_hours"]),
    }


def profile_level_info(score: int) -> Tuple[str, Optional[int]]:
    title = PROFILE_LEVELS[0][1]
    next_threshold = None
    for threshold, name in PROFILE_LEVELS:
        if score >= threshold:
            title = name
        elif next_threshold is None:
            next_threshold = threshold
    return title, next_threshold


def build_profile_text(uid: int) -> str:
    stats = user_growth_stats(uid)
    level_title, next_threshold = profile_level_info(stats["score"])
    if next_threshold is not None:
        level_line = (
            f"🎖 Уровень: <b>{level_title}</b> · до следующего: "
            f"<b>{next_threshold - stats['score']}</b> очк."
        )
    else:
        level_line = f"🎖 Уровень: <b>{level_title}</b> · максимальный!"
    achievements = [
        ("📱 Первый аккаунт", stats["accounts"] >= 1),
        ("🔗 10 чатов", stats["joined"] >= 10),
        ("🔗 100 чатов", stats["joined"] >= 100),
        ("🔗 500 чатов", stats["joined"] >= 500),
        ("📣 Первая рассылка", stats["total_sent"] >= 1),
        ("📨 1000 сообщений", stats["total_sent"] >= 1000),
        ("👥 Первый активный друг", stats["activated_invited"] >= 1),
        ("💎 Своя подписка", stats["paid_orders"] >= 1),
        ("🔥 Серия 7 дней", stats["streak"] >= 7),
    ]
    unlocked = sum(1 for _, ok in achievements if ok)
    lines = [
        "🏆 <b>Твой профиль</b>",
        "",
        level_line,
        f"📅 С нами: <b>{stats['days_with_bot']} дн.</b> · опыт: <b>{stats['score']}</b>",
        "",
        f"💎 Подписка: <b>{subscription_status_text(uid)}</b>",
        f"📱 Аккаунтов: <b>{stats['accounts']}</b>",
        f"🔗 Вступлений в чаты: <b>{stats['joined']}</b>",
        f"📨 Сообщений отправлено: <b>{stats['total_sent']}</b>",
        f"👥 Друзей активировали: <b>{stats['activated_invited']}</b>",
        f"🔥 Серия бонусов: <b>{stats['streak']} дн.</b> · всего: <b>{stats['total_bonus_hours']} ч</b>",
        "",
        f"🏅 <b>Достижения</b> ({unlocked}/{len(achievements)})",
    ]
    for name, ok in achievements:
        lines.append(f"{'✅' if ok else '⬜'} {name}")
    return "\n".join(lines)


def profile_kb(uid: int):
    rows = [
        [InlineKeyboardButton(text=wheel_button_label(uid), callback_data="ui:wheel"),
         InlineKeyboardButton(text=daily_bonus_button_text(uid), callback_data="ui:bonus")],
    ]
    if WEB_ENABLED:
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "🎡 Колесо в приложении",
                        "🎡 Wheel in the app",
                        "🌐 Колесо в браузере",
                        "🌐 Wheel in browser",
                    ),
                    "wheel",
                )
            ]
        )
    rows.extend(
        [
            [InlineKeyboardButton(text="💎 Подписка", callback_data="ui:my_sub"),
             InlineKeyboardButton(text="🎁 Рефералка", callback_data="ui:referral")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_profile_panel(chat_id: int, uid: int):
    await send_panel_photo(chat_id, "profile", build_profile_text(uid), reply_markup=profile_kb(uid))


def admin_overview_text() -> str:
    ts = now_ts()
    with db() as c:
        users_total = int(c.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"])
        users_new = int(
            c.execute("SELECT COUNT(*) AS cnt FROM users WHERE created_ts >= ?", (ts - 7 * 86400,)).fetchone()["cnt"]
        )
        subs_active = int(
            c.execute("SELECT COUNT(*) AS cnt FROM subs WHERE expire_ts > ?", (ts,)).fetchone()["cnt"]
        )
        trial_used = int(
            c.execute("SELECT COUNT(*) AS cnt FROM subs WHERE COALESCE(trial_used,0)=1").fetchone()["cnt"]
        )
        paid_row = c.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(usd),0) AS total FROM invoices WHERE status='paid'"
        ).fetchone()
        paid_30 = c.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(usd),0) AS total FROM invoices WHERE status='paid' AND paid_ts >= ?",
            (ts - 30 * 86400,),
        ).fetchone()
        paid_users = int(
            c.execute("SELECT COUNT(DISTINCT user_id) AS cnt FROM invoices WHERE status='paid'").fetchone()["cnt"]
        )
        joins_total = int(c.execute("SELECT COUNT(*) AS cnt FROM logs WHERE level='JOIN_OK'").fetchone()["cnt"])
        joins_failed = int(c.execute("SELECT COUNT(*) AS cnt FROM logs WHERE level='JOIN_FAIL'").fetchone()["cnt"])
        chat_sent = int(c.execute("SELECT COALESCE(SUM(sent),0) AS cnt FROM broadcast_runs").fetchone()["cnt"])
        dm_sent = int(c.execute("SELECT COALESCE(SUM(sent),0) AS cnt FROM dm_broadcast_runs").fetchone()["cnt"])
        wheel_spins = int(c.execute("SELECT COALESCE(SUM(spins_count),0) AS cnt FROM wheel_spins").fetchone()["cnt"])
    conversion = (paid_users / users_total * 100) if users_total else 0.0
    trial_to_paid = (paid_users / trial_used * 100) if trial_used else 0.0
    return (
        "📈 <b>Сводка по боту</b>\n\n"
        f"👥 Пользователей: <b>{users_total}</b> · новых за 7 дней: <b>{users_new}</b>\n"
        f"💎 Активных подписок: <b>{subs_active}</b>\n"
        f"🎁 Пробный брали: <b>{trial_used}</b>\n"
        f"💰 Платящих пользователей: <b>{paid_users}</b> (конверсия {conversion:.1f}%)\n"
        f"🎯 Из пробных в платных: <b>{trial_to_paid:.1f}%</b>\n"
        f"🧾 Оплат всего: <b>{int(paid_row['cnt'])}</b> на <b>${fmt_usd(paid_row['total'])}</b>\n"
        f"📅 За 30 дней: <b>{int(paid_30['cnt'])}</b> на <b>${fmt_usd(paid_30['total'])}</b>\n"
        f"⚙️ Вступлений в чаты: <b>{joins_total}</b> · ошибок: <b>{joins_failed}</b>\n"
        f"📨 Сообщений отправлено: <b>{chat_sent + dm_sent}</b> (чаты {chat_sent} · ЛС {dm_sent})\n"
        f"🎰 Вращений колеса: <b>{wheel_spins}</b>"
    )


def broadcast_menu_kb(uid: int):
    _, _, delay_seconds = get_broadcast_settings(uid)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Изменить текст", callback_data="br:edit_text")],
            [InlineKeyboardButton(text="🖼 Изменить картинку", callback_data="br:edit_image")],
            [InlineKeyboardButton(text=f"⏱ Время рассылки: {broadcast_delay_label(delay_seconds)}", callback_data="br:edit_delay")],
            [InlineKeyboardButton(text="👁 Предпросмотр в Избранном", callback_data="br:preview")],
            [InlineKeyboardButton(text="🎯 Проверить охват", callback_data="br:audience"),
             InlineKeyboardButton(text="📈 История", callback_data="br:history")],
            [InlineKeyboardButton(text="▶️ Запустить", callback_data="br:start"),
             InlineKeyboardButton(text="⛔ Остановить", callback_data="br:stop")],
            [InlineKeyboardButton(text="🗓 Отложенный запуск", callback_data="br:schedule")],
            [InlineKeyboardButton(text="⬅️ Выбор рассылки", callback_data="ui:broadcast_panel")],
        ]
    )


def broadcast_mode_kb(uid: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Рассылка по чатам", callback_data="ui:broadcast_chats")],
            [InlineKeyboardButton(text="👤 Рассылка в личные сообщения", callback_data="ui:broadcast_dm")],
            [InlineKeyboardButton(text=tr(uid, "back"), callback_data="ui:section_tools")],
        ]
    )


def dm_broadcast_menu_kb(uid: int):
    _, _, delay_seconds, usernames, _ = get_dm_broadcast_settings(uid)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"📄 Юзернеймы: {len(usernames)}", callback_data="dm:upload")],
            [InlineKeyboardButton(text="✏️ Изменить текст", callback_data="dm:edit_text")],
            [InlineKeyboardButton(text="🖼 Изменить картинку", callback_data="dm:edit_image")],
            [InlineKeyboardButton(text=f"⏱ Интервал: {dm_broadcast_delay_label(delay_seconds)}", callback_data="dm:edit_delay")],
            [InlineKeyboardButton(text="👁 Предпросмотр в Избранном", callback_data="dm:preview")],
            [InlineKeyboardButton(text="▶️ Запустить в ЛС", callback_data="dm:start"),
             InlineKeyboardButton(text="⛔ Остановить", callback_data="dm:stop")],
            [InlineKeyboardButton(text="⬅️ Выбор рассылки", callback_data="ui:broadcast_panel")],
        ]
    )


async def send_broadcast_mode_panel(chat_id: int, uid: int):
    await send_panel_photo(
        chat_id,
        "broadcast_mode",
        "📣 <b>Рассылка</b>\n\nВыбери, куда отправлять сообщения:",
        reply_markup=broadcast_mode_kb(uid),
    )


async def send_chat_broadcast_panel(chat_id: int, uid: int):
    text, image_path, delay_seconds = get_broadcast_settings(uid)
    img_status = tr(uid, "image_yes") if image_path else tr(uid, "image_no")
    text_status = tr(uid, "text_set") if text else tr(uid, "text_not_set")
    await send_panel_photo(
        chat_id,
        "broadcast_chats",
        tr(
            uid,
            "broadcast_title",
            text_status=text_status,
            img_status=img_status,
            delay=broadcast_delay_label(delay_seconds),
        ),
        reply_markup=broadcast_menu_kb(uid),
    )


async def send_dm_broadcast_panel(chat_id: int, uid: int):
    text, image_path, delay_seconds, usernames, source_file_name = get_dm_broadcast_settings(uid)
    text_status = "задан" if text else "не задан"
    image_status = "есть" if image_path and os.path.exists(image_path) else "нет"
    file_status = html.escape(source_file_name) if source_file_name else "не загружен"
    await send_panel_photo(
        chat_id,
        "broadcast_dm",
        "👤 <b>Рассылка в личные сообщения</b>\n\n"
        f"Файл: <b>{file_status}</b>\n"
        f"Юзернеймов: <b>{len(usernames)}</b>\n"
        f"Текст: <b>{text_status}</b>\n"
        f"Картинка: <b>{image_status}</b>\n"
        f"Интервал: <b>{dm_broadcast_delay_label(delay_seconds)}</b>",
        reply_markup=dm_broadcast_menu_kb(uid),
    )


def auth_code_kb(entered: int = 0, code_length: int = 5, via_app: bool = False, next_type: str = ""):
    code_length = max(5, min(6, int(code_length or 5)))
    entered = max(0, min(code_length, int(entered or 0)))
    indicator = "●" * entered + "○" * (code_length - entered)
    next_label = (
        str(next_type).lower() if isinstance(next_type, str) else _sent_code_type_name(next_type)
    )
    if "sms" in next_label:
        resend_text = "📲 Получить код по SMS"
    elif "call" in next_label:
        resend_text = "📲 Получить код звонком"
    elif next_type:
        resend_text = "📲 Получить другой способ"
    else:
        resend_text = "🔄 Новый код"
    rows = [
        [InlineKeyboardButton(text=f"Код: {indicator}", callback_data="auth:noop")],
        [
            InlineKeyboardButton(text="1", callback_data="auth:digit:1"),
            InlineKeyboardButton(text="2", callback_data="auth:digit:2"),
            InlineKeyboardButton(text="3", callback_data="auth:digit:3"),
        ],
        [
            InlineKeyboardButton(text="4", callback_data="auth:digit:4"),
            InlineKeyboardButton(text="5", callback_data="auth:digit:5"),
            InlineKeyboardButton(text="6", callback_data="auth:digit:6"),
        ],
        [
            InlineKeyboardButton(text="7", callback_data="auth:digit:7"),
            InlineKeyboardButton(text="8", callback_data="auth:digit:8"),
            InlineKeyboardButton(text="9", callback_data="auth:digit:9"),
        ],
        [
            InlineKeyboardButton(text="⌫", callback_data="auth:backspace"),
            InlineKeyboardButton(text="0", callback_data="auth:digit:0"),
            InlineKeyboardButton(text="✅ Войти", callback_data="auth:submit"),
        ],
        [
            InlineKeyboardButton(text=resend_text, callback_data="auth:resend"),
            InlineKeyboardButton(text="❓ Где искать код", callback_data="auth:help"),
        ],
    ]
    if not via_app and next_type:
        rows.append([InlineKeyboardButton(text="📩 Код придёт по SMS — проверить", callback_data="auth:help")])
    rows.append([InlineKeyboardButton(text="🔐 Войти по QR", callback_data="auth:qr")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="auth:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def auth_code_kb_for_state(st: dict, entered: int = 0):
    return auth_code_kb(
        entered,
        int(st.get("code_length", 5) or 5),
        via_app=bool(st.get("code_via_app")),
        next_type=str(st.get("code_next_type", "") or ""),
    )


def auth_help_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📲 Другой способ / новый код", callback_data="auth:resend")],
            [InlineKeyboardButton(text="🔐 Войти по QR", callback_data="auth:qr")],
            [InlineKeyboardButton(text="⬅️ К вводу кода", callback_data="auth:showcode")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="auth:cancel")],
        ]
    )


def auth_entry_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🌐 Прокси для входа", callback_data="auth:proxy")],
            [InlineKeyboardButton(text="🔐 Войти по QR", callback_data="auth:qr")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="auth:cancel")],
        ]
    )


def auth_qr_kb():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить QR", callback_data="auth:qr")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="auth:cancel")],
        ]
    )


async def crypto_api_call(method: str, data: Optional[dict] = None):
    if not CRYPTO_PAY_TOKEN:
        raise RuntimeError("Токен Crypto Pay не настроен. Обратись в поддержку.")
    headers = {"Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN}
    async with aiohttp.ClientSession() as s:
        async with s.post(f"{CRYPTO_API}/{method}", json=data or {}, headers=headers) as r:
            js = await r.json(content_type=None)
            if r.status != 200 or not js.get("ok"):
                raise RuntimeError(str(js))
            return js.get("result")


def crypto_result_items(result) -> list:
    if isinstance(result, list):
        return result
    if isinstance(result, dict):
        items = result.get("items")
        if isinstance(items, list):
            return items
    return []


async def crypto_create_invoice_usd(usd_amount: int, asset: str, payload: str, desc: str) -> dict:
    return await crypto_api_call(
        "createInvoice",
        {
            "currency_type": "fiat",
            "fiat": "USD",
            "amount": f"{float(usd_amount):.2f}",
            "accepted_assets": asset,
            "description": desc,
            "payload": payload,
            "expires_in": 3600,
        },
    )


async def crypto_get_invoices(invoice_ids: List[int]) -> List[dict]:
    if not invoice_ids:
        return []
    result = await crypto_api_call(
        "getInvoices",
        {"invoice_ids": ",".join(str(int(invoice_id)) for invoice_id in invoice_ids)},
    )
    return crypto_result_items(result)


async def crypto_create_check(asset: str, amount: float, pin_to_user_id: int) -> dict:
    return await crypto_api_call(
        "createCheck",
        {
            "asset": asset,
            "amount": f"{float(amount):.2f}",
            "pin_to_user_id": int(pin_to_user_id),
        },
    )


def list_pending_invoice_ids(limit: int = 200) -> List[int]:
    with db() as c:
        rows = c.execute(
            """
            SELECT invoice_id
            FROM invoices
            WHERE status IN ('pending', 'active')
            ORDER BY created_ts ASC, invoice_id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [int(row["invoice_id"]) for row in rows]


def mark_invoice_status(invoice_id: int, status: str):
    with db() as c:
        c.execute("UPDATE invoices SET status=? WHERE invoice_id=?", (status, invoice_id))


async def process_paid_invoice(invoice_id: int, invoice: Optional[dict] = None):
    reward_referrer_id = None
    reward_amount = 0.0
    payer_uid = None
    paid_until = 0
    notify_payer = False
    notify_referrer = False

    with db() as c:
        row = c.execute(
            """
            SELECT
                user_id,
                days,
                usd,
                status,
                COALESCE(reward_given, 0) AS reward_given,
                COALESCE(promo_code, '') AS promo_code
            FROM invoices
            WHERE invoice_id=?
            """,
            (invoice_id,),
        ).fetchone()
        if not row:
            return

        payer_uid = int(row["user_id"])
        days = int(row["days"])
        usd_amount = float(row["usd"])
        promo_code = str(row["promo_code"] or "").strip().upper()

        if row["status"] != "paid":
            base = max(now_ts(), sub_expire(payer_uid))
            paid_until = base + days * 86400
            notify_payer = True
            c.execute(
                """
                INSERT INTO subs (user_id, expire_ts, trial_used)
                VALUES (?,?,COALESCE((SELECT trial_used FROM subs WHERE user_id=?),0))
                ON CONFLICT(user_id) DO UPDATE SET expire_ts=excluded.expire_ts
                """,
                (payer_uid, paid_until, payer_uid),
            )
            c.execute(
                "UPDATE invoices SET status='paid', paid_ts=? WHERE invoice_id=?",
                (now_ts(), invoice_id),
            )
            if promo_code:
                c.execute(
                    "UPDATE promo_codes SET used_ts=? WHERE code=? AND used_ts=0",
                    (now_ts(), promo_code),
                )
                c.execute(
                    "DELETE FROM promo_selected WHERE user_id=? AND code=?",
                    (payer_uid, promo_code),
                )
        else:
            paid_until = sub_expire(payer_uid)

        if not int(row["reward_given"]):
            ref_row = c.execute("SELECT referrer_id FROM users WHERE user_id=?", (payer_uid,)).fetchone()
            reward_referrer_id = int(ref_row["referrer_id"]) if ref_row and ref_row["referrer_id"] else 0
            if reward_referrer_id and reward_referrer_id != payer_uid:
                reward_amount = round(usd_amount * REFERRAL_REWARD_RATE, 2)
                if reward_amount > 0:
                    notify_referrer = True
                    c.execute(
                        """
                        UPDATE users
                        SET
                            ref_balance_usd = COALESCE(ref_balance_usd, 0) + ?,
                            ref_total_earned_usd = COALESCE(ref_total_earned_usd, 0) + ?
                        WHERE user_id=?
                        """,
                        (reward_amount, reward_amount, reward_referrer_id),
                    )
            c.execute("UPDATE invoices SET reward_given=1 WHERE invoice_id=?", (invoice_id,))

    if payer_uid and notify_payer:
        try:
            await bot.send_message(
                payer_uid,
                "🎉 <b>Оплата получена — подписка активна!</b>\n\n"
                f"Действует до: <b>{fmt_ts(paid_until)}</b>\n\n"
                "🎁 Заходи каждый день за бонусом — он добавляет часы к подписке.\n"
                "👥 Приглашай друзей: 10% с каждой их оплаты и бонусные дни за активных друзей.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="🎁 Забрать бонус дня", callback_data="ui:bonus"),
                         InlineKeyboardButton(text="🏆 Профиль", callback_data="ui:profile")],
                        [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
                    ]
                ),
            )
        except Exception:
            pass
        try:
            await notify_referral_milestones(referral_of(payer_uid), payer_uid)
        except Exception:
            pass

    if notify_referrer and reward_referrer_id and reward_amount > 0:
        try:
            await bot.send_message(
                reward_referrer_id,
                "🎁 По реферальной программе зачислен бонус.\n"
                f"Сумма: <b>${fmt_usd(reward_amount)}</b>\n"
                "Открой меню «Реферальная программа», чтобы вывести деньги в CryptoBot.\n"
                "А за активных друзей там же начисляются бонусные дни подписки!",
            )
        except Exception:
            pass


# --- Lifecycle notifications: trial ending, renewal reminders, abandoned invoices ---


def mark_notification_sent(uid: int, kind: str, ref: str = "", ts: Optional[int] = None):
    with db() as c:
        c.execute(
            "INSERT OR IGNORE INTO notifications (user_id, kind, ref, ts) VALUES (?,?,?,?)",
            (uid, kind, str(ref), now_ts() if ts is None else int(ts)),
        )


def notification_sent(uid: int, kind: str, ref: str = "") -> bool:
    with db() as c:
        row = c.execute(
            "SELECT 1 FROM notifications WHERE user_id=? AND kind=? AND ref=?",
            (uid, kind, str(ref)),
        ).fetchone()
    return bool(row)


def collect_due_notifications(current_ts: Optional[int] = None) -> List[dict]:
    """Pick users who should get a lifecycle message right now.

    Read-only helper: returns dicts with user_id, kind, ref, text, reply_markup.
    The caller sends them and marks them as sent.
    """
    ts = now_ts() if current_ts is None else int(current_ts)
    due: List[dict] = []
    plans = get_plans()
    min_usd = min(float(plan["usd"]) for plan in plans.values())
    best_months = max(plans)
    best_price = plans[best_months]["usd"]

    def add_item(item_uid: int, kind: str, ref: str, text: str, kb, dedupe_seconds: Optional[int] = 0):
        """dedupe_seconds=0: exact (user, kind, ref) dedupe; None: once ever; N: once per N seconds."""
        if is_admin(item_uid):
            return
        if dedupe_seconds == 0:
            if notification_sent(item_uid, kind, ref):
                return
        else:
            with db() as c:
                if dedupe_seconds is None:
                    row = c.execute(
                        "SELECT 1 FROM notifications WHERE user_id=? AND kind=? LIMIT 1",
                        (item_uid, kind),
                    ).fetchone()
                else:
                    row = c.execute(
                        "SELECT 1 FROM notifications WHERE user_id=? AND kind=? AND ts >= ? LIMIT 1",
                        (item_uid, kind, ts - int(dedupe_seconds)),
                    ).fetchone()
            if row:
                return
        due.append({"user_id": item_uid, "kind": kind, "ref": ref, "text": text, "reply_markup": kb})

    # 1) Unpaid invoices: gentle reminder while the invoice is still alive.
    with db() as c:
        invoice_rows = c.execute(
            """
            SELECT invoice_id, user_id, usd, asset, created_ts, COALESCE(pay_url, '') AS pay_url
            FROM invoices
            WHERE status IN ('pending', 'active')
              AND created_ts IS NOT NULL
              AND created_ts <= ?
              AND created_ts > ?
              AND COALESCE(pay_url, '') != ''
            ORDER BY created_ts ASC
            LIMIT 100
            """,
            (ts - INVOICE_REMIND_AFTER, ts - INVOICE_LIFETIME),
        ).fetchall()
    for row in invoice_rows:
        invoice_id = int(row["invoice_id"])
        left_minutes = max(1, (int(row["created_ts"]) + INVOICE_LIFETIME - ts) // 60)
        add_item(
            int(row["user_id"]),
            "invoice_remind",
            str(invoice_id),
            "🧾 <b>Счёт ждёт оплаты</b>\n\n"
            f"Подписка за <b>${fmt_usd(row['usd'])}</b> ({row['asset']})\n"
            f"Счёт действует ещё около <b>{left_minutes} мин.</b>\n\n"
            "Оплати сейчас, чтобы не создавать новый счёт.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="💳 Перейти к оплате", url=row["pay_url"])],
                    [InlineKeyboardButton(text="🔄 Я оплатил — проверить", callback_data=f"buy:check:{invoice_id}")],
                ]
            ),
        )

    # 2) Subscription lifecycle messages.
    with db() as c:
        sub_rows = c.execute(
            """
            SELECT
                s.user_id,
                s.expire_ts,
                COALESCE(s.trial_used, 0) AS trial_used,
                CASE WHEN EXISTS (
                    SELECT 1 FROM invoices i WHERE i.user_id = s.user_id AND i.status='paid'
                ) THEN 1 ELSE 0 END AS has_paid
            FROM subs s
            WHERE s.expire_ts > 0
            """
        ).fetchall()
    for row in sub_rows:
        sub_uid = int(row["user_id"])
        exp = int(row["expire_ts"])
        trial = int(row["trial_used"]) == 1 and int(row["has_paid"]) == 0
        left = exp - ts
        ref = str(exp)

        if left > 0 and trial:
            if left <= 3 * 3600:
                add_item(
                    sub_uid,
                    "trial_ending",
                    ref,
                    "⏳ <b>Пробный доступ заканчивается</b>\n\n"
                    f"Осталось: <b>{fmt_left(left)}</b>\n"
                    "Понравилось? Продли подписку, чтобы вход в чаты и рассылки не остановились.\n\n"
                    f"Тарифы: от <b>${fmt_price(min_usd)}/мес</b>, {months_word(best_months)} — <b>${fmt_price(best_price)}</b>.",
                    trial_or_buy_kb(sub_uid),
                    dedupe_seconds=None,
                )
        elif left <= 0 and trial and (ts - exp) < 24 * 3600:
            st = user_growth_stats(sub_uid)
            add_item(
                sub_uid,
                "trial_ended",
                ref,
                "⌛ <b>Пробный доступ закончился</b>\n\n"
                f"За это время: вступлений в чаты — <b>{st['joined']}</b>, аккаунтов — <b>{st['accounts']}</b>.\n"
                "Аккаунты и настройки сохранены — просто продли доступ, чтобы продолжить.\n\n"
                f"Подписка от <b>${fmt_price(min_usd)}/мес</b>, {months_word(best_months)} — <b>${fmt_price(best_price)}</b>.",
                InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="💳 Купить подписку", callback_data="ui:buy")],
                        [InlineKeyboardButton(text="🏆 Профиль", callback_data="ui:profile")],
                    ]
                ),
                dedupe_seconds=None,
            )
        elif left > 0 and not trial:
            if left <= 6 * 3600:
                kind = "paid_ending_6h"
            elif left <= 86400:
                kind = "paid_ending_1d"
            elif left <= 3 * 86400:
                kind = "paid_ending_3d"
            else:
                kind = ""
            if kind:
                add_item(
                    sub_uid,
                    kind,
                    ref,
                    "⏳ <b>Подписка скоро закончится</b>\n\n"
                    f"Осталось: <b>{fmt_left(left)}</b>\n"
                    "Продление добавит дни к текущему сроку — ничего не сгорит.\n\n"
                    f"Тарифы: от <b>${fmt_price(min_usd)}/мес</b>, {months_word(best_months)} — <b>${fmt_price(best_price)}</b>.",
                    InlineKeyboardMarkup(
                        inline_keyboard=[
                            [InlineKeyboardButton(text="💳 Продлить подписку", callback_data="ui:buy")],
                            [InlineKeyboardButton(text="🎁 Забрать бонус дня", callback_data="ui:bonus")],
                        ]
                    ),
                    dedupe_seconds={
                        "paid_ending_3d": 7 * 86400,
                        "paid_ending_1d": 3 * 86400,
                        "paid_ending_6h": 86400,
                    }.get(kind, 86400),
                )
        elif left <= 0 and not trial and (ts - exp) < 24 * 3600:
            add_item(
                sub_uid,
                "paid_ended",
                ref,
                "😢 <b>Подписка закончилась</b>\n\n"
                "Аккаунты, настройки рассылок и статистика сохранены.\n"
                "Продли доступ, чтобы вернуть вход в чаты и рассылки.\n\n"
                f"Тарифы: от <b>${fmt_price(min_usd)}/мес</b>, {months_word(best_months)} — <b>${fmt_price(best_price)}</b>.",
                InlineKeyboardMarkup(
                    inline_keyboard=[[InlineKeyboardButton(text="💳 Продлить подписку", callback_data="ui:buy")]]
                ),
                dedupe_seconds=3 * 86400,
            )

    # 3) Nudge users who never tried the free trial.
    with db() as c:
        nudge_rows = c.execute(
            """
            SELECT u.user_id
            FROM users u
            LEFT JOIN subs s ON s.user_id = u.user_id
            LEFT JOIN invoices i ON i.user_id = u.user_id AND i.status = 'paid'
            WHERE u.created_ts IS NOT NULL
              AND u.created_ts <= ?
              AND u.created_ts > ?
              AND COALESCE(s.trial_used, 0) = 0
              AND COALESCE(s.expire_ts, 0) <= ?
              AND i.invoice_id IS NULL
            LIMIT 100
            """,
            (ts - 24 * 3600, ts - 14 * 86400, ts),
        ).fetchall()
    for row in nudge_rows:
        add_item(
            int(row["user_id"]),
            "trial_nudge",
            "",
            "👋 Ты ещё не пробовал JoinFlow!\n\n"
            "Первые <b>24 часа бесплатно</b>: добавь аккаунт, запусти вход в чаты и оцени рассылку.\n"
            "Без карты и обязательств — просто попробуй.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🎁 Попробовать 24 ч бесплатно", callback_data="ui:trial")],
                    [InlineKeyboardButton(text="💳 Посмотреть тарифы", callback_data="ui:buy")],
                ]
            ),
            dedupe_seconds=None,
        )

    return due


async def run_engagement_notifications(current_ts: Optional[int] = None):
    for item in collect_due_notifications(current_ts):
        item_uid = item["user_id"]
        try:
            await bot.send_message(item_uid, item["text"], reply_markup=item.get("reply_markup"))
        except Exception:
            pass
        try:
            mark_notification_sent(item_uid, item["kind"], item.get("ref", ""), current_ts)
        except Exception:
            pass


async def engagement_loop():
    while True:
        try:
            await run_engagement_notifications()
        except Exception as e:
            print(f"[engagement_loop] {e}")
        await asyncio.sleep(ENGAGEMENT_LOOP_INTERVAL)


async def payments_loop():
    while True:
        try:
            pending_ids = list_pending_invoice_ids()
            for start in range(0, len(pending_ids), 50):
                batch = pending_ids[start:start + 50]
                invoices = await crypto_get_invoices(batch)
                invoices_by_id = {
                    int(item.get("invoice_id")): item
                    for item in invoices
                    if item.get("invoice_id") is not None
                }
                for invoice_id in batch:
                    invoice = invoices_by_id.get(invoice_id)
                    if not invoice:
                        continue
                    status = str(invoice.get("status") or "").lower()
                    if status == "paid":
                        await process_paid_invoice(invoice_id, invoice)
                    elif status == "expired":
                        mark_invoice_status(invoice_id, "expired")
                    elif status == "active":
                        mark_invoice_status(invoice_id, "pending")
        except Exception as e:
            print(f"[payments_loop] {e}")
        await asyncio.sleep(PAYMENTS_POLL_INTERVAL)


def build_account_log_file(uid: int, phone: str, limit: int = 300) -> Optional[str]:
    levels_sql = ",".join("?" for _ in SUBSCRIPTION_LOG_LEVELS)
    levels = tuple(sorted(SUBSCRIPTION_LOG_LEVELS))

    with db() as c:
        start_row = c.execute(
            """
            SELECT id
            FROM logs
            WHERE user_id=? AND phone=? AND level='QUEUE'
            ORDER BY id DESC
            LIMIT 1
            """,
            (uid, phone),
        ).fetchone()
        start_id = int(start_row["id"]) if start_row else 0

        rows = c.execute(
            f"""
            SELECT level, message, ts
            FROM logs
            WHERE user_id=? AND phone=?
              AND level IN ({levels_sql})
              AND id>=?
            ORDER BY id DESC
            LIMIT ?
            """,
            (uid, phone, *levels, start_id, limit),
        ).fetchall()
    if not rows:
        return None

    path = os.path.join(DATA_DIR, f"log_{uid}_{phone.replace('+', '')}_{now_ts()}.txt")
    with open(path, "w", encoding="utf-8") as f:
        for row in reversed(rows):
            f.write(f"[{fmt_ts(int(row['ts']))}] [{row['level']}] {row['message']}\n")
    return path


async def try_join(client: TelegramClient, typ: str, value: str) -> Tuple[bool, str]:
    try:
        if typ == "invite":
            await client(ImportChatInviteRequest(value))
        else:
            await client(JoinChannelRequest(value))
        return True, "ok"
    except UserAlreadyParticipantError:
        return True, "already"
    except InviteRequestSentError:
        return True, "request_sent"
    except FloodWaitError as e:
        wait_s = int(getattr(e, "seconds", 0) or 0)
        return False, f"FloodWait:{wait_s}"
    except (
        ChannelsTooMuchError,
        ChannelInvalidError,
        ChannelPrivateError,
        UsernameInvalidError,
        InviteHashInvalidError,
        InviteHashExpiredError,
    ) as e:
        return False, e.__class__.__name__
    except Exception as e:
        return False, str(e)


def detect_wait_seconds(reason: str) -> Optional[int]:
    if not reason:
        return None
    patterns = [
        r"FloodWait:(\d+)",
        r"FLOOD_WAIT_(\d+)",
        r"wait(?: of)?\s*(\d+)\s*seconds?",
        r"retry after\s*(\d+)",
    ]
    for pattern in patterns:
        m = re.search(pattern, reason, flags=re.IGNORECASE)
        if m:
            return int(m.group(1))
    return None


async def verify_client_ready(client: TelegramClient) -> Tuple[bool, str]:
    try:
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            return False, "Сессия не авторизована"
        await client.get_me()
        return True, "ok"
    except Exception as e:
        return False, str(e)


def is_group_dialog_entity(entity) -> bool:
    if isinstance(entity, types.Chat):
        return True
    if isinstance(entity, types.Channel):
        return bool(getattr(entity, "megagroup", False) or getattr(entity, "gigagroup", False))
    return False


def is_spam_restriction_error(exc: Exception) -> bool:
    if isinstance(exc, PeerFloodError):
        return True

    text = f"{exc.__class__.__name__}: {exc}".lower()
    patterns = (
        "peerflood",
        "too many requests",
        "spam",
        "message was not delivered",
        "can no longer send messages",
        "temporarily limited",
        "limited by telegram",
    )
    return any(pattern in text for pattern in patterns)


def spam_restriction_hint() -> str:
    return (
        "⚠️ Похоже, Telegram ограничил аккаунт на отправку сообщений.\n"
        "Открой <b>@SpamBot</b>, нажми <b>/start</b> и следуй его инструкции для снятия ограничения."
    )


def parse_targets(raw_text: str) -> List[Tuple[str, str]]:
    targets = []
    seen = set()
    token_pattern = re.compile(
        r"(?:https?://)?t\.me/(?P<tme>(?:joinchat/|\+)?[A-Za-z0-9_\-]+)"
        r"|tg://join\?invite=(?P<invite>[A-Za-z0-9_\-]+)"
        r"|tg://resolve\?domain=(?P<domain>[A-Za-z][A-Za-z0-9_]{3,31})"
        r"|(?<![\w.])@(?P<mention>[A-Za-z][A-Za-z0-9_]{3,31})",
        flags=re.IGNORECASE,
    )
    for match in token_pattern.finditer(raw_text or ""):
        tme_value = match.group("tme")
        if tme_value:
            lowered = tme_value.lower()
            if lowered.startswith("joinchat/"):
                typ, val = "invite", tme_value.split("/", 1)[1]
            elif tme_value.startswith("+"):
                typ, val = "invite", tme_value[1:]
            else:
                typ, val = "username", tme_value
                if val.lower() in {"c", "s", "addlist", "share", "iv"}:
                    continue
        elif match.group("invite"):
            typ, val = "invite", match.group("invite")
        else:
            typ, val = "username", match.group("domain") or match.group("mention")

        key = (typ, val.lower())
        if key not in seen:
            seen.add(key)
            targets.append((typ, val))
    return targets


def decode_uploaded_text(raw: bytes) -> str:
    for encoding in ("utf-8", "utf-8-sig", "cp1251", "cp866", "latin-1"):
        try:
            return raw.decode(encoding)
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


def save_subscription_state(uid: int, phone: str, state: dict):
    links = [[str(typ), str(value)] for typ, value in state.get("links", [])]
    with db() as c:
        c.execute(
            """
            INSERT INTO subscription_jobs (
                user_id, phone, links_json, current_index, done_count,
                failed_count, status, retry_after_ts, updated_ts
            ) VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(user_id, phone) DO UPDATE SET
                links_json=excluded.links_json,
                current_index=excluded.current_index,
                done_count=excluded.done_count,
                failed_count=excluded.failed_count,
                status=excluded.status,
                retry_after_ts=excluded.retry_after_ts,
                updated_ts=excluded.updated_ts
            """,
            (
                uid,
                phone,
                json.dumps(links, ensure_ascii=False),
                int(state.get("index", 0)),
                int(state.get("done", 0)),
                int(state.get("failed", 0)),
                str(state.get("status", "stopped")),
                int(state.get("retry_after_ts", 0) or 0),
                now_ts(),
            ),
        )


def load_subscription_state(uid: int, phone: str) -> Optional[dict]:
    with db() as c:
        row = c.execute(
            """
            SELECT links_json, current_index, done_count, failed_count, status, retry_after_ts
            FROM subscription_jobs
            WHERE user_id=? AND phone=?
            """,
            (uid, phone),
        ).fetchone()
    if not row:
        return None
    try:
        links = [tuple(item) for item in json.loads(row["links_json"] or "[]")]
    except (TypeError, ValueError):
        return None
    return {
        "links": links,
        "index": int(row["current_index"] or 0),
        "done": int(row["done_count"] or 0),
        "failed": int(row["failed_count"] or 0),
        "status": row["status"] or "stopped",
        "retry_after_ts": int(row["retry_after_ts"] or 0),
    }


def get_subscription_state(uid: int, phone: str) -> Optional[dict]:
    state = subscription_states.get(uid, {}).get(phone)
    if state:
        return state
    state = load_subscription_state(uid, phone)
    if state:
        subscription_states.setdefault(uid, {})[phone] = state
    return state


async def start_subscription_from_targets(uid: int, chat_id: int, phone: str, targets: List[Tuple[str, str]]):
    key = _task_key(uid, phone)
    task = subscription_tasks.get(key)
    if task and not task.done():
        await bot.send_message(chat_id, "⚠️ Подписка уже выполняется для этого аккаунта")
        return

    state = {
        "links": targets,
        "index": 0,
        "done": 0,
        "failed": 0,
        "status": "running",
        "retry_after_ts": 0,
    }
    subscription_states.setdefault(uid, {})[phone] = state
    save_subscription_state(uid, phone, state)
    log_event(uid, phone, "QUEUE", f"Новая задача: {len(targets)} чатов")
    task = asyncio.create_task(run_subscription(uid, chat_id, phone))
    subscription_tasks[key] = task
    await bot.send_message(chat_id, f"▶️ Подписка запущена для <b>{phone}</b>")


def split_chunks(items: List, chunk_size: int) -> List[List]:
    return [items[i:i + chunk_size] for i in range(0, len(items), chunk_size)]


async def resolve_chat_input_peer(client: TelegramClient, typ: str, value: str):
    if typ == "username":
        try:
            return await client.get_input_entity(value), ""
        except Exception:
            ok, reason = await try_join(client, typ, value)
            if not ok:
                return None, reason
            try:
                return await client.get_input_entity(value), ""
            except Exception as e:
                return None, str(e)

    try:
        invite_info = await client(CheckChatInviteRequest(value))
        if isinstance(invite_info, types.ChatInviteAlready):
            return await client.get_input_entity(invite_info.chat), ""
    except Exception:
        pass

    ok, reason = await try_join(client, typ, value)
    if not ok:
        return None, reason

    try:
        invite_info = await client(CheckChatInviteRequest(value))
        if isinstance(invite_info, types.ChatInviteAlready):
            return await client.get_input_entity(invite_info.chat), ""
    except Exception as e:
        return None, str(e)
    return None, "Не удалось получить чат после входа"


async def get_or_create_add_folder_id(client: TelegramClient, title: str) -> int:
    filters_result = await client(functions.messages.GetDialogFiltersRequest())
    filters = getattr(filters_result, "filters", filters_result)
    used_ids = set()
    existing_id = None

    for item in filters:
        filter_id = getattr(item, "id", None)
        if filter_id is not None:
            used_ids.add(int(filter_id))
        if isinstance(item, types.DialogFilterChatlist) and getattr(item, "title", "") == title:
            existing_id = int(item.id)

    if existing_id is not None:
        return existing_id

    for candidate in range(2, 256):
        if candidate not in used_ids:
            return candidate
    raise RuntimeError("В Telegram не осталось свободных слотов для новых папок.")


async def build_add_folders(uid: int, chat_id: int, phone: str):
    client = await get_client(uid, phone)
    input_peers = []
    seen_peer_ids = set()
    dialogs = await client.get_dialogs(limit=None)

    progress_msg = await bot.send_message(
        chat_id,
        f"📁 Собираю уже вступленные чаты аккаунта <b>{phone}</b> в ADD-папки...",
    )

    for index, dialog in enumerate(dialogs, start=1):
        entity = getattr(dialog, "entity", None)
        if entity is None:
            continue
        if isinstance(entity, types.User):
            continue
        if not isinstance(entity, (types.Chat, types.Channel)):
            continue
        try:
            peer = utils.get_input_peer(entity)
        except Exception:
            continue
        peer_id = utils.get_peer_id(peer)
        if peer_id in seen_peer_ids:
            continue
        seen_peer_ids.add(peer_id)
        input_peers.append(peer)

        if index % 25 == 0:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=progress_msg.message_id,
                    text=(
                        f"📁 Собираю уже вступленные чаты аккаунта <b>{phone}</b>.\n"
                        f"Обработано диалогов: <b>{index}/{len(dialogs)}</b>\n"
                        f"Подготовлено чатов: <b>{len(input_peers)}</b>"
                    ),
                )
            except Exception:
                pass

    if not input_peers:
        await bot.send_message(chat_id, "❌ На этом аккаунте не найдено уже вступленных чатов для ADD-папок.")
        return

    chunks = split_chunks(input_peers, ADD_FOLDER_BATCH_SIZE)
    links = []
    for idx, chunk in enumerate(chunks, start=1):
        title = f"{ADD_FOLDER_TITLE_PREFIX} {idx}"
        title_obj = types.TextWithEntities(title, [])
        filter_id = await get_or_create_add_folder_id(client, title)
        await client(
            functions.messages.UpdateDialogFilterRequest(
                id=filter_id,
                filter=types.DialogFilterChatlist(
                    id=filter_id,
                    title=title_obj,
                    pinned_peers=[],
                    include_peers=chunk,
                    emoticon="📁",
                ),
            )
        )
        exported = await client(
            functions.chatlists.ExportChatlistInviteRequest(
                chatlist=types.InputChatlistDialogFilter(filter_id=filter_id),
                title=title,
                peers=chunk,
            )
        )
        invite_obj = getattr(exported, "invite", exported)
        invite_url = getattr(invite_obj, "url", None)
        if not invite_url:
            raise RuntimeError("Telegram не вернул ссылку на ADD-папку.")
        links.append((title, invite_url, len(chunk)))

    lines = [
        f"✅ ADD-папки готовы для <b>{phone}</b>",
        f"Папок создано: <b>{len(links)}</b>",
        f"Чатов в папках: <b>{len(input_peers)}</b>",
    ]
    lines.append("")
    for title, url, count in links:
        lines.append(f"<b>{title}</b> — {count} чатов")
        lines.append(url)
        lines.append("")

    await bot.send_message(chat_id, "\n".join(lines))


def stats_text(uid: int) -> str:
    lines = ["📊 <b>Статистика</b>"]
    has_any = False

    sub_progress = progress.get(uid, {})
    if sub_progress:
        has_any = True
        lines.extend(["", "<b>Подписки</b>"])
        for phone, st in sub_progress.items():
            done = int(st.get("done", 0))
            failed = int(st.get("failed", 0))
            total = int(st.get("total", 0))
            lines.append(
                f"<b>{phone}</b>\n"
                f"Статус: <b>{st.get('status', '-')}</b>\n"
                f"Успешно: <b>{done}</b>\n"
                f"Неуспешно: <b>{failed}</b>\n"
                f"Подписался на чатов: <b>{done}</b>\n"
                f"Всего чатов в задаче: <b>{total}</b>"
            )

    user_broadcast = admin_broadcast_progress.get(uid)
    if user_broadcast:
        has_any = True
        lines.extend(
            [
                "",
                "<b>Админ-рассылка пользователям бота</b>",
                f"Статус: <b>{user_broadcast.get('status', '-')}</b>",
                f"Всего получателей: <b>{int(user_broadcast.get('total', 0))}</b>",
                f"Отправлено: <b>{int(user_broadcast.get('sent', 0))}</b>",
                f"Не отправилось: <b>{int(user_broadcast.get('failed', 0))}</b>",
            ]
        )

    direct_broadcast = dm_broadcast_progress.get(uid, {})
    if direct_broadcast:
        has_any = True
        lines.extend(["", "<b>Рассылка в личные сообщения</b>"])
        for phone, st in direct_broadcast.items():
            lines.append(
                f"<b>{phone}</b>\n"
                f"Статус: <b>{st.get('status', '-')}</b>\n"
                f"Получателей: <b>{int(st.get('target_users', 0))}</b>\n"
                f"Отправлено: <b>{int(st.get('sent', 0))}</b>\n"
                f"Ошибок: <b>{int(st.get('failed', 0))}</b>"
            )

    chat_broadcast = broadcast_progress.get(uid, {})
    if chat_broadcast:
        has_any = True
        lines.extend(["", "<b>Рассылка По Чатам</b>"])
        for phone, st in chat_broadcast.items():
            lines.append(
                f"<b>{phone}</b>\n"
                f"Статус: <b>{st.get('status', '-')}</b>\n"
                f"Групп найдено: <b>{int(st.get('target_groups', 0))}</b>\n"
                f"Отправлено: <b>{int(st.get('sent', 0))}</b>\n"
                f"Ошибок: <b>{int(st.get('failed', 0))}</b>\n"
                f"Пропущено личек: <b>{int(st.get('skipped_private', 0))}</b>\n"
                f"Пропущено прочих диалогов: <b>{int(st.get('skipped_other', 0))}</b>"
            )

    if not has_any:
        lines.extend(["", "Нет активных задач или сохранённой статистики по рассылке."])

    return "\n".join(lines)


async def ensure_stats_box(uid: int, chat_id: int, force_new: bool = False):
    existing = stats_boxes.get(uid)
    if existing:
        if existing.get("chat_id") == chat_id and not force_new:
            await refresh_stats_box(uid)
            return
        try:
            await bot.delete_message(existing["chat_id"], existing["msg_id"])
        except Exception:
            pass
    text = stats_text(uid)
    msg = await bot.send_message(chat_id, text)
    stats_boxes[uid] = {"chat_id": chat_id, "msg_id": msg.message_id, "last_text": text}


def _stats_day_start(ts: int) -> int:
    return int(
        datetime.fromtimestamp(int(ts))
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )


def user_stats_summary(uid: int, ts: Optional[int] = None, days: int = 14) -> dict:
    """Aggregate everything a user cares about into one structured summary."""
    ts = now_ts() if ts is None else int(ts)
    days = max(3, min(31, int(days)))
    day_start = _stats_day_start(ts)
    with db() as c:
        account_rows = c.execute(
            "SELECT phone, session_path FROM accounts WHERE user_id=?",
            (int(uid),),
        ).fetchall()
        accounts_total = len(account_rows)
        accounts_ready = sum(1 for row in account_rows if account_session_exists(row["session_path"]))

        def log_count(level: str, since: int = 0) -> Tuple[int, int]:
            row = c.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(ts), 0) AS last_ts FROM logs WHERE user_id=? AND level=? AND ts>=?",
                (int(uid), level, int(since)),
            ).fetchone()
            return int(row["cnt"] or 0), int(row["last_ts"] or 0)

        joins_total, last_join_ts = log_count("JOIN_OK")
        joins_today, _ = log_count("JOIN_OK", day_start)
        joins_week, _ = log_count("JOIN_OK", ts - 7 * 86400)
        joins_month, _ = log_count("JOIN_OK", ts - 30 * 86400)
        fails_total, last_fail_ts = log_count("JOIN_FAIL")
        fails_week, _ = log_count("JOIN_FAIL", ts - 7 * 86400)
        attempts = joins_total + fails_total
        success_rate = (joins_total / attempts * 100.0) if attempts else 0.0

        chat_row = c.execute(
            """
            SELECT COUNT(*) AS runs,
                   COALESCE(SUM(target_groups), 0) AS targets,
                   COALESCE(SUM(sent), 0) AS sent,
                   COALESCE(SUM(failed), 0) AS failed,
                   COALESCE(MAX(finished_ts), 0) AS last_ts
            FROM broadcast_runs WHERE user_id=?
            """,
            (int(uid),),
        ).fetchone()
        dm_row = c.execute(
            """
            SELECT COUNT(*) AS runs,
                   COALESCE(SUM(target_users), 0) AS targets,
                   COALESCE(SUM(sent), 0) AS sent,
                   COALESCE(SUM(failed), 0) AS failed,
                   COALESCE(MAX(finished_ts), 0) AS last_ts
            FROM dm_broadcast_runs WHERE user_id=?
            """,
            (int(uid),),
        ).fetchone()
        series_rows = c.execute(
            """
            SELECT strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime') AS day,
                   SUM(CASE WHEN level='JOIN_OK' THEN 1 ELSE 0 END) AS ok,
                   SUM(CASE WHEN level='JOIN_FAIL' THEN 1 ELSE 0 END) AS fail
            FROM logs
            WHERE user_id=? AND level IN ('JOIN_OK', 'JOIN_FAIL') AND ts>=?
            GROUP BY day
            """,
            (int(uid), ts - (days + 1) * 86400),
        ).fetchall()

    series_map = {
        str(row["day"]): (int(row["ok"] or 0), int(row["fail"] or 0))
        for row in series_rows
        if row["day"]
    }
    series = []
    now_dt = datetime.fromtimestamp(ts)
    for offset in range(days - 1, -1, -1):
        day_dt = now_dt - timedelta(days=offset)
        key = day_dt.strftime("%Y-%m-%d")
        ok, fail = series_map.get(key, (0, 0))
        series.append({"date": key, "label": day_dt.strftime("%d.%m"), "joins": ok, "fails": fail})

    wheel_state = get_wheel_state(uid, ts)
    ref = get_referral_summary(uid)
    bonus = get_daily_bonus_state(uid)
    growth = user_growth_stats(uid)
    level_title, next_threshold = profile_level_info(int(growth["score"]))
    expire = int(sub_expire(uid) or 0)
    last_prize_label = ""
    prize_index = wheel_prize_index(wheel_state["last_prize_id"]) if wheel_state["last_prize_id"] else -1
    if prize_index >= 0:
        last_prize_label = str(WHEEL_PRIZES[prize_index]["label"])

    active_tasks = []
    active_statuses = {"running", "scheduled", "paused_flood"}
    for phone, st in (progress.get(uid) or {}).items():
        if str(st.get("status", "")) not in active_statuses:
            continue
        active_tasks.append(
            {
                "kind": "joins",
                "phone": str(phone),
                "status": str(st.get("status", "")),
                "done": int(st.get("done", 0) or 0),
                "sent": 0,
                "failed": int(st.get("failed", 0) or 0),
                "total": int(st.get("total", 0) or 0),
            }
        )
    for phone, st in (broadcast_progress.get(uid) or {}).items():
        if str(st.get("status", "")) not in active_statuses:
            continue
        active_tasks.append(
            {
                "kind": "broadcast",
                "phone": str(phone),
                "status": str(st.get("status", "")),
                "done": int(st.get("sent", 0) or 0),
                "sent": int(st.get("sent", 0) or 0),
                "failed": int(st.get("failed", 0) or 0),
                "total": int(st.get("target_groups", 0) or 0),
            }
        )
    for phone, st in (dm_broadcast_progress.get(uid) or {}).items():
        if str(st.get("status", "")) not in active_statuses:
            continue
        active_tasks.append(
            {
                "kind": "dm",
                "phone": str(phone),
                "status": str(st.get("status", "")),
                "done": int(st.get("sent", 0) or 0),
                "sent": int(st.get("sent", 0) or 0),
                "failed": int(st.get("failed", 0) or 0),
                "total": int(st.get("target_users", 0) or 0),
            }
        )

    return {
        "generated_ts": ts,
        "user_id": int(uid),
        "subscription": {
            "active": bool(sub_active(uid) or is_admin(uid)),
            "expire_ts": expire,
            "expires_at": fmt_ts(expire) if expire > 0 else "",
            "left_seconds": max(0, expire - ts),
        },
        "accounts": {"total": accounts_total, "ready": accounts_ready},
        "joins": {
            "today": joins_today,
            "week": joins_week,
            "month": joins_month,
            "total": joins_total,
            "fails_total": fails_total,
            "fails_week": fails_week,
            "success_rate": round(success_rate, 1),
            "last_ts": last_join_ts,
            "last_ts_text": fmt_ts(last_join_ts) if last_join_ts else "",
            "last_fail_ts": last_fail_ts,
        },
        "series": series,
        "broadcasts": {
            "chats": {
                "runs": int(chat_row["runs"] or 0),
                "targets": int(chat_row["targets"] or 0),
                "sent": int(chat_row["sent"] or 0),
                "failed": int(chat_row["failed"] or 0),
                "last_ts": int(chat_row["last_ts"] or 0),
                "last_ts_text": fmt_ts(int(chat_row["last_ts"] or 0)) if chat_row["last_ts"] else "",
            },
            "dm": {
                "runs": int(dm_row["runs"] or 0),
                "targets": int(dm_row["targets"] or 0),
                "sent": int(dm_row["sent"] or 0),
                "failed": int(dm_row["failed"] or 0),
                "last_ts": int(dm_row["last_ts"] or 0),
                "last_ts_text": fmt_ts(int(dm_row["last_ts"] or 0)) if dm_row["last_ts"] else "",
            },
        },
        "wheel": {
            "active": bool(wheel_state["active"]),
            "can_spin": bool(wheel_state["can_spin"]),
            "spins_count": int(wheel_state["spins_count"]),
            "last_spin_ts": int(wheel_state["last_spin_ts"]),
            "next_spin_ts": int(wheel_state["next_spin_ts"]),
            "remaining": int(wheel_state["remaining"]),
            "last_prize_id": str(wheel_state["last_prize_id"]),
            "last_prize_label": last_prize_label,
        },
        "referrals": {
            "invited": int(ref["invited_count"]),
            "activated": int(ref["activated_count"]),
            "balance_usd": round(float(ref["balance_usd"]), 2),
            "total_earned_usd": round(float(ref["total_earned_usd"]), 2),
        },
        "bonus": {
            "streak": int(bonus["streak"]),
            "total_hours": int(bonus["total_hours"]),
        },
        "profile": {
            "score": int(growth["score"]),
            "level": level_title,
            "next_threshold": next_threshold,
            "days_with_bot": int(growth["days_with_bot"]),
        },
        "active_tasks": active_tasks,
    }


def build_detailed_stats_text(uid: int) -> str:
    s = user_stats_summary(uid)
    sub = s["subscription"]
    joins = s["joins"]
    chats = s["broadcasts"]["chats"]
    dm = s["broadcasts"]["dm"]
    wheel = s["wheel"]
    ref = s["referrals"]
    bonus = s["bonus"]
    profile = s["profile"]
    sub_status = subscription_status_text(uid)
    lines = [
        "📈 <b>Подробная статистика</b>",
        f"<i>Обновлено: {fmt_ts(s['generated_ts'])}</i>",
        "",
        "💎 <b>Подписка</b>",
        f"Статус: <b>{html.escape(sub_status)}</b>",
    ]
    if sub["expire_ts"] > 0:
        lines.append(f"Действует до: <b>{fmt_ts(sub['expire_ts'])}</b>")
    if sub["left_seconds"] > 0:
        lines.append(f"Осталось: <b>{fmt_left(sub['left_seconds'])}</b>")
    lines.extend(
        [
            "",
            "📱 <b>Аккаунты</b>",
            f"Всего: <b>{s['accounts']['total']}</b> · с рабочей сессией: <b>{s['accounts']['ready']}</b>",
            "",
            "🔗 <b>Вступления в чаты</b>",
            f"Сегодня: <b>{joins['today']}</b> · за 7 дней: <b>{joins['week']}</b> · за 30 дней: <b>{joins['month']}</b>",
            f"Всего успешно: <b>{joins['total']}</b> · ошибок: <b>{joins['fails_total']}</b> · успешность: <b>{joins['success_rate']:.1f}%</b>",
            f"Последнее вступление: <b>{html.escape(joins['last_ts_text'] or '—')}</b>",
            "",
            "📣 <b>Рассылки</b>",
            f"По чатам: запусков <b>{chats['runs']}</b> · отправлено <b>{chats['sent']}</b> · ошибок <b>{chats['failed']}</b>",
            f"В ЛС: запусков <b>{dm['runs']}</b> · отправлено <b>{dm['sent']}</b> · ошибок <b>{dm['failed']}</b>",
            "",
            "🎰 <b>Колесо фортуны</b>",
            f"Вращений: <b>{wheel['spins_count']}</b> · последний приз: <b>{html.escape(wheel['last_prize_label'] or '—')}</b>",
        ]
    )
    if wheel["active"]:
        if wheel["can_spin"]:
            lines.append("Вращение: <b>доступно прямо сейчас</b> ✅")
        else:
            lines.append(f"Следующее вращение через: <b>{fmt_left(wheel['remaining'])}</b>")
    else:
        lines.append("Вращение: <b>нужна активная подписка</b> 🔒")
    lines.extend(
        [
            "",
            "👥 <b>Рефералы</b>",
            f"Приглашено: <b>{ref['invited']}</b> · активировали: <b>{ref['activated']}</b> · баланс: <b>${fmt_usd(ref['balance_usd'])}</b>",
            "",
            "🏆 <b>Профиль и активность</b>",
            f"Уровень: <b>{html.escape(str(profile['level']))}</b> · опыт: <b>{profile['score']}</b> · с нами: <b>{profile['days_with_bot']} дн.</b>",
            f"Серия бонусов: <b>{bonus['streak']} дн.</b> · всего бонусов: <b>{bonus['total_hours']} ч</b>",
        ]
    )
    if s["active_tasks"]:
        lines.append("")
        lines.append("⚙️ <b>Активные задачи сейчас</b>")
        labels = {"joins": "Вступление", "broadcast": "Рассылка по чатам", "dm": "Рассылка в ЛС"}
        for task in s["active_tasks"][:6]:
            label = labels.get(task["kind"], task["kind"])
            lines.append(
                f"• {label} · <b>{html.escape(task['phone'])}</b> · {html.escape(task['status'])} · {task['done']}/{task['total']}"
            )
    return "\n".join(lines)


def detailed_stats_kb(uid: int):
    rows = []
    if WEB_ENABLED:
        rows.append(
            [
                web_launch_button(
                    uid,
                    web_launch_text(
                        uid,
                        "📊 Статистика в приложении",
                        "📊 Stats in the app",
                        "🌐 Статистика в браузере",
                        "🌐 Stats in browser",
                    ),
                    "stats",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="🔄 Обновить", callback_data="ui:stats_full"),
            InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_detailed_stats_panel(uid: int, chat_id: int):
    await send_panel_photo(
        chat_id,
        "stats_full",
        build_detailed_stats_text(uid),
        reply_markup=detailed_stats_kb(uid),
    )


async def send_stats_panel(uid: int, chat_id: int):
    try:
        rows = []
        if WEB_ENABLED:
            rows.append(
                [
                    web_launch_button(
                        uid,
                        web_launch_text(
                            uid,
                            "📊 Статистика в приложении",
                            "📊 Stats in the app",
                            "🌐 Веб-статистика",
                            "🌐 Web stats",
                        ),
                        "stats",
                    )
                ]
            )
        rows.append([InlineKeyboardButton(text="📈 Подробная статистика", callback_data="ui:stats_full")])
        rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")])
        await send_panel_photo(
            chat_id,
            "stats",
            "📊 <b>Статистика</b>\n\nАктуальные задачи и результаты показаны ниже.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await ensure_stats_box(uid, chat_id, force_new=True)
    except Exception as e:
        await bot.send_message(chat_id, f"❌ Не удалось открыть статистику: <b>{e}</b>")


async def refresh_stats_box(uid: int):
    box = stats_boxes.get(uid)
    if not box:
        return
    new_text = stats_text(uid)
    if new_text == box.get("last_text"):
        return
    try:
        await bot.edit_message_text(
            chat_id=box["chat_id"],
            message_id=box["msg_id"],
            text=new_text,
        )
        box["last_text"] = new_text
    except Exception:
        try:
            msg = await bot.send_message(box["chat_id"], new_text)
            stats_boxes[uid] = {"chat_id": box["chat_id"], "msg_id": msg.message_id, "last_text": new_text}
        except Exception:
            pass


async def stats_live_loop():
    while True:
        await asyncio.sleep(3)
        for uid in list(stats_boxes.keys()):
            await refresh_stats_box(uid)


def _task_key(uid: int, phone: str) -> str:
    return f"{uid}:{phone}"


BROADCAST_STAT_FIELDS = ("target_groups", "sent", "failed", "skipped_private", "skipped_other")


def get_broadcast_stat_snapshot(uid: int, phone: str) -> dict:
    current = broadcast_progress.get(uid, {}).get(phone, {})
    return {field: int(current.get(field, 0) or 0) for field in BROADCAST_STAT_FIELDS}


def create_broadcast_run(uid: int, phone: str) -> int:
    with db() as c:
        cur = c.execute(
            """
            INSERT INTO broadcast_runs (user_id, phone, status, started_ts)
            VALUES (?,?,?,?)
            """,
            (uid, phone, "running", now_ts()),
        )
        return int(cur.lastrowid)


def update_broadcast_run(run_id: Optional[int], status: str, stats: dict):
    if not run_id:
        return
    with db() as c:
        c.execute(
            """
            UPDATE broadcast_runs
            SET status=?, target_groups=?, sent=?, failed=?, skipped_private=?, skipped_other=?, finished_ts=?
            WHERE id=?
            """,
            (
                status,
                int(stats.get("target_groups", 0) or 0),
                int(stats.get("sent", 0) or 0),
                int(stats.get("failed", 0) or 0),
                int(stats.get("skipped_private", 0) or 0),
                int(stats.get("skipped_other", 0) or 0),
                now_ts() if status != "running" else 0,
                run_id,
            ),
        )


def broadcast_history_text(uid: int, limit: int = 5) -> str:
    with db() as c:
        rows = c.execute(
            """
            SELECT phone, status, target_groups, sent, failed, started_ts
            FROM broadcast_runs
            WHERE user_id=?
            ORDER BY id DESC
            LIMIT ?
            """,
            (uid, max(1, min(int(limit), 10))),
        ).fetchall()
    if not rows:
        return "📈 <b>История рассылок</b>\n\nПока нет завершённых или запущенных рассылок."

    status_labels = {
        "running": "выполняется",
        "finished": "завершена",
        "stopped": "остановлена",
        "paused_flood": "пауза Telegram",
        "spam_blocked": "ограничена Telegram",
        "error": "ошибка",
    }
    lines = ["📈 <b>Последние рассылки</b>", ""]
    for row in rows:
        status = status_labels.get(row["status"], row["status"])
        lines.append(
            f"<b>{html.escape(row['phone'])}</b> · {fmt_ts(int(row['started_ts']))}\n"
            f"Статус: <b>{html.escape(status)}</b> · Отправлено: <b>{int(row['sent'])}/{int(row['target_groups'])}</b> · Ошибок: <b>{int(row['failed'])}</b>"
        )
        lines.append("")
    return "\n".join(lines).rstrip()


async def broadcast_audience_text(uid: int, phone: str) -> str:
    message_text, image_path, delay_seconds = get_broadcast_settings(uid)
    client = await get_client(uid, phone)
    dialogs = await client.get_dialogs(limit=None)
    groups = 0
    private_chats = 0
    other = 0
    for dialog in dialogs:
        entity = getattr(dialog, "entity", None)
        if isinstance(entity, types.User):
            private_chats += 1
        elif is_group_dialog_entity(entity):
            groups += 1
        else:
            other += 1

    estimate_seconds = max(0, groups - 1) * delay_seconds
    ready = bool(message_text or (image_path and os.path.exists(image_path)))
    return (
        "🎯 <b>Проверка охвата</b>\n\n"
        f"Аккаунт: <b>{phone}</b>\n"
        f"Групп для рассылки: <b>{groups}</b>\n"
        f"Личных чатов будет пропущено: <b>{private_chats}</b>\n"
        f"Прочих диалогов будет пропущено: <b>{other}</b>\n"
        f"Задержка: <b>{broadcast_delay_label(delay_seconds)}</b>\n"
        f"Примерное время: <b>{humanize_wait(estimate_seconds)}</b>\n"
        f"Сообщение готово: <b>{'да' if ready else 'нет'}</b>"
    )


async def mark_broadcast_stopped(uid: int, phone: str) -> dict:
    stats = get_broadcast_stat_snapshot(uid, phone)
    broadcast_progress.setdefault(uid, {})[phone] = {"status": "stopped", **stats}
    await refresh_stats_box(uid)
    return stats


async def send_broadcast_stopped_report(chat_id: int, stats: dict):
    await bot.send_message(
        chat_id,
        "🛑 Рассылка остановлена.\n"
        f"Групп найдено: <b>{stats['target_groups']}</b>\n"
        f"Отправлено: <b>{stats['sent']}</b>\n"
        f"Ошибок: <b>{stats['failed']}</b>\n"
        f"Пропущено личек: <b>{stats['skipped_private']}</b>\n"
        f"Пропущено прочих диалогов: <b>{stats['skipped_other']}</b>",
    )


def message_has_custom_emoji(msg: Message) -> bool:
    for entity in msg.entities or []:
        entity_type = getattr(entity, "type", "")
        if entity_type == "custom_emoji" or getattr(entity_type, "value", None) == "custom_emoji":
            return True
    return False


BROADCAST_HTML_TAG_RE = re.compile(
    r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|a|blockquote|tg-emoji|tg-spoiler|span)\b[^>]*>",
    re.IGNORECASE,
)


def broadcast_text_parse_mode(text: str) -> Optional[str]:
    value = text or ""
    if "<tg-emoji" in value.lower():
        return "html"
    if BROADCAST_HTML_TAG_RE.search(value):
        return "html"
    return None


def is_telegram_parse_error(error: Exception) -> bool:
    text = str(error).lower()
    markers = (
        "can't parse entities",
        "cannot parse entities",
        "unsupported start tag",
        "can't find end tag",
        "unclosed start tag",
        "can't find the end",
        "parse_mode",
        "html markup",
        "byte offset",
    )
    return any(marker in text for marker in markers)


async def sleep_with_broadcast_stop(key: str, delay_seconds: int) -> bool:
    end_at = time.monotonic() + max(0, int(delay_seconds))
    while time.monotonic() < end_at:
        if broadcast_stop_flags.get(key):
            return False
        await asyncio.sleep(min(1, end_at - time.monotonic()))
    return not broadcast_stop_flags.get(key)


async def _send_with_parse_fallback(send_callable, parse_mode: Optional[str]):
    """Run a Telethon send call; if Telegram rejects HTML markup, retry as plain text."""
    try:
        return await send_callable(parse_mode)
    except Exception as e:
        if parse_mode and is_telegram_parse_error(e):
            return await send_callable(None)
        raise


async def send_configured_broadcast_message(client: TelegramClient, entity, text: str, image_path: str, parse_mode: Optional[str]):
    text = text or ""
    has_image = bool(image_path and os.path.exists(image_path))
    if has_image:
        # Telegram caps photo captions at 1024 characters: send the picture with a
        # short/empty caption and deliver the long text as a second message.
        caption = text if len(text) <= 1024 else ""

        async def _send_photo(mode):
            kwargs = {"caption": caption}
            if mode and caption:
                kwargs["parse_mode"] = mode
            return await client.send_file(entity, image_path, **kwargs)

        await _send_with_parse_fallback(_send_photo, parse_mode if caption else None)
        if text and not caption:
            async def _send_long_text(mode):
                kwargs = {}
                if mode:
                    kwargs["parse_mode"] = mode
                return await client.send_message(entity, text, **kwargs)

            await _send_with_parse_fallback(_send_long_text, parse_mode)
    elif text:
        async def _send_text(mode):
            kwargs = {}
            if mode:
                kwargs["parse_mode"] = mode
            return await client.send_message(entity, text, **kwargs)

        await _send_with_parse_fallback(_send_text, parse_mode)
    else:
        raise RuntimeError("Сначала задай текст или картинку для рассылки.")


async def send_broadcast_preview(uid: int, chat_id: int, phone: str):
    text, image_path, _ = get_broadcast_settings(uid)
    if not text and not image_path:
        await bot.send_message(chat_id, "❌ Сначала задай текст или картинку для рассылки.")
        return
    client = await get_client(uid, phone)
    await send_configured_broadcast_message(client, "me", text, image_path, broadcast_text_parse_mode(text))
    await bot.send_message(
        chat_id,
        f"✅ Предпросмотр отправлен в <b>Избранное</b> аккаунта <b>{phone}</b>.",
    )


def get_dm_broadcast_stat_snapshot(uid: int, phone: str) -> dict:
    current = dm_broadcast_progress.get(uid, {}).get(phone, {})
    return {
        "target_users": int(current.get("target_users", 0) or 0),
        "sent": int(current.get("sent", 0) or 0),
        "failed": int(current.get("failed", 0) or 0),
    }


def create_dm_broadcast_run(uid: int, phone: str, target_users: int) -> int:
    with db() as c:
        cur = c.execute(
            """
            INSERT INTO dm_broadcast_runs (user_id, phone, status, target_users, started_ts)
            VALUES (?,?,?,?,?)
            """,
            (uid, phone, "running", int(target_users), now_ts()),
        )
        return int(cur.lastrowid)


def update_dm_broadcast_run(run_id: Optional[int], status: str, stats: dict):
    if not run_id:
        return
    with db() as c:
        c.execute(
            """
            UPDATE dm_broadcast_runs
            SET status=?, target_users=?, sent=?, failed=?, finished_ts=?
            WHERE id=?
            """,
            (
                status,
                int(stats.get("target_users", 0) or 0),
                int(stats.get("sent", 0) or 0),
                int(stats.get("failed", 0) or 0),
                now_ts() if status != "running" else 0,
                run_id,
            ),
        )


async def mark_dm_broadcast_stopped(uid: int, phone: str) -> dict:
    stats = get_dm_broadcast_stat_snapshot(uid, phone)
    dm_broadcast_progress.setdefault(uid, {})[phone] = {"status": "stopped", **stats}
    await refresh_stats_box(uid)
    return stats


async def send_dm_broadcast_report(chat_id: int, status: str, stats: dict):
    title = {
        "finished": "✅ Рассылка в ЛС завершена.",
        "stopped": "🛑 Рассылка в ЛС остановлена.",
        "paused_flood": "⏸ Рассылка в ЛС остановлена из-за долгой антифлуд-паузы.",
        "spam_blocked": "❌ Рассылка в ЛС остановлена из-за ограничения Telegram.",
    }.get(status, "ℹ️ Рассылка в ЛС завершена.")
    await bot.send_message(
        chat_id,
        f"{title}\n"
        f"Получателей в файле: <b>{int(stats.get('target_users', 0))}</b>\n"
        f"Отправлено: <b>{int(stats.get('sent', 0))}</b>\n"
        f"Ошибок: <b>{int(stats.get('failed', 0))}</b>",
    )


async def sleep_with_dm_broadcast_stop(key: str, delay_seconds: int) -> bool:
    end_at = time.monotonic() + max(0, int(delay_seconds))
    while time.monotonic() < end_at:
        if dm_broadcast_stop_flags.get(key):
            return False
        await asyncio.sleep(min(1, end_at - time.monotonic()))
    return not dm_broadcast_stop_flags.get(key)


async def send_dm_broadcast_preview(uid: int, chat_id: int, phone: str):
    text, image_path, _, _, _ = get_dm_broadcast_settings(uid)
    if not text and not image_path:
        await bot.send_message(chat_id, "❌ Сначала задай текст или картинку для рассылки в ЛС.")
        return
    client = await get_client(uid, phone)
    await send_configured_broadcast_message(client, "me", text, image_path, broadcast_text_parse_mode(text))
    await bot.send_message(chat_id, f"✅ Предпросмотр рассылки в ЛС отправлен в Избранное аккаунта <b>{phone}</b>.")


async def start_qr_login(uid: int, msg_or_cb_message: Message) -> bool:
    if not API_ID or not API_HASH:
        await msg_or_cb_message.answer("❌ Сначала укажи API_ID и API_HASH через кнопку «⚙️ API».")
        return False

    old_state = pending_add.get(uid)
    proxy_url = str((old_state or {}).get("proxy_url", "") or "")
    if old_state:
        await fail_pending_login(uid, old_state)

    session_path = os.path.join(ACCOUNTS_DIR, f"{uid}_qr_{now_ts()}")
    cleanup_session_files(session_path)
    client = build_login_client(session_path, proxy_url)

    try:
        await client.connect()
        qr_login = await client.qr_login()
        qr_path = build_qr_image(qr_login.url, uid)

        pending_add[uid] = {
            "step": "qr",
            "phone": None,
            "session_path": session_path,
            "client": client,
            "qr_login": qr_login,
            "qr_expires_ts": int(qr_login.expires.timestamp()),
            "phone_code_hash": None,
            "phone_code_sent_ts": 0,
            "resend_count": 0,
            "last_code_error": "",
            "code_via_app": False,
            "code_flood_wait_until": 0,
            "code_next_type": "",
            "code_resend_available_ts": 0,
            "code_buffer": "",
            "code_length": 5,
            "proxy_url": proxy_url,
        }
        qr_login_tasks[uid] = asyncio.create_task(wait_qr_login_finish(uid, msg_or_cb_message.chat.id))

        await msg_or_cb_message.answer_photo(
            photo=FSInputFile(qr_path),
            caption=(
                "🔐 Вход по QR готов.\n"
                "1. Открой Telegram на уже авторизованном устройстве.\n"
                "2. Перейди в Настройки -> Устройства -> Сканировать QR.\n"
                "3. Сканируй код с картинки.\n\n"
                "Если на аккаунте включён 2FA, после сканирования я попрошу пароль."
            ),
            reply_markup=auth_qr_kb(),
        )
        return True
    except Exception as e:
        try:
            await client.disconnect()
        except Exception:
            pass
        cleanup_session_files(session_path)
        pending_add.pop(uid, None)
        await msg_or_cb_message.answer(f"❌ Не удалось подготовить QR-вход: <b>{e}</b>")
        return False


async def request_login_code(uid: int, msg_or_cb_message: Message, force_resend: bool = False) -> bool:
    st = pending_add.get(uid)
    if not st:
        await msg_or_cb_message.answer("❌ Нет активного входа. Нажми «➕ Добавить аккаунт».")
        return False

    client = st.get("client")
    phone = st.get("phone")
    if not client or not phone:
        pending_add.pop(uid, None)
        await msg_or_cb_message.answer("❌ Сессия входа потеряна. Начни заново.")
        return False

    now = now_ts()
    resend_count = int(st.get("resend_count", 0))
    flood_wait_until = int(st.get("code_flood_wait_until", 0))

    if flood_wait_until > now:
        remain = flood_wait_until - now
        await msg_or_cb_message.answer(
            "⏳ Telegram временно ограничил отправку кода для этого входа.\n"
            f"Повтори попытку через: <b>{humanize_wait(remain)}</b>.\n\n"
            "Пока можно:\n"
            "• подождать окончания таймера\n"
            "• или войти через QR",
            reply_markup=auth_entry_kb(),
        )
        return False

    if force_resend:
        resend_available_ts = int(st.get("code_resend_available_ts", 0))
        remain = resend_available_ts - now
        if remain > 0:
            code_length = int(st.get("code_length", 5) or 5)
            await msg_or_cb_message.answer(
                f"⌛ Telegram разрешит другой способ через <b>{humanize_wait(remain)}</b>.\n"
                "Не запрашивай код раньше таймера — это может включить ограничение.",
                reply_markup=auth_code_kb_for_state(st, len(str(st.get("code_buffer", "")))),
            )
            return False
        if not st.get("code_next_type"):
            # Telegram offered no SMS/call fallback: obtain a completely fresh
            # sendCode on a new session instead of dead-ending the user.
            try:
                await rebuild_pending_login_client(uid, st)
            except Exception as e:
                log_event(uid, str(st.get("phone", "")), "AUTH_CODE_FAIL", f"rebuild_failed: {e}")
                await msg_or_cb_message.answer(
                    "❌ Не удалось пересоздать сессию для нового кода.\n"
                    "Нажми «➕ Добавить аккаунт» и попробуй снова или войди через QR.",
                    reply_markup=auth_entry_kb(),
                )
                return False
            client = st.get("client")
            if not client:
                await msg_or_cb_message.answer("❌ Сессия входа потеряна. Начни заново.")
                return False

    if resend_count >= CODE_MAX_RESENDS:
        await msg_or_cb_message.answer(
            "❌ Слишком много запросов кода. Нажми «➕ Добавить аккаунт» и начни заново."
        )
        try:
            await client.disconnect()
        except Exception:
            pass
        pending_add.pop(uid, None)
        return False

    try:
        if not client.is_connected():
            await client.connect()
        # Let Telethon maintain the phone/hash pair and perform the official
        # sendCode -> resendCode transition selected by Telegram.
        sent = await asyncio.wait_for(client.send_code_request(phone), timeout=35)
        phone_code_hash = getattr(sent, "phone_code_hash", None)
        if not phone_code_hash:
            raise RuntimeError("Telegram не вернул phone_code_hash")

        sent_at = now_ts()
        server_timeout = max(0, int(getattr(sent, "timeout", 0) or 0))
        next_type = getattr(sent, "next_type", None)
        st["step"] = "code"
        st["phone_code_hash"] = phone_code_hash
        st["phone_code_sent_ts"] = sent_at
        st["resend_count"] = resend_count + 1
        st["last_code_error"] = ""
        st["code_via_app"] = is_in_app_code_delivery(sent)
        st["code_flood_wait_until"] = 0
        st["code_buffer"] = ""
        st["code_length"] = sent_login_code_length(sent)
        st["code_next_type"] = _sent_code_type_name(next_type)
        st["code_resend_available_ts"] = sent_at + max(CODE_RESEND_COOLDOWN, server_timeout)
        log_event(
            uid,
            phone,
            "AUTH_CODE_SENT",
            "resend={} type={} next={} timeout={}s".format(
                int(force_resend),
                _sent_code_type_name(getattr(sent, "type", None)) or "unknown",
                st["code_next_type"] or "none",
                server_timeout,
            ),
        )

        caption = (
            f"{describe_code_delivery(sent)}\n\n"
            "Введи <b>последний</b> код кнопками ниже и нажми «✅ Войти».\n"
            "Не запрашивай новый код раньше таймера Telegram."
        )
        await send_auth_card(
            msg_or_cb_message,
            "auth_code",
            caption,
            auth_code_kb(
                0,
                st["code_length"],
                via_app=bool(st.get("code_via_app")),
                next_type=str(st.get("code_next_type", "") or ""),
            ),
        )
        return True
    except asyncio.TimeoutError:
        log_event(uid, phone, "AUTH_CODE_FAIL", "Timeout while sending code")
        await msg_or_cb_message.answer(
            "❌ Telegram слишком долго отвечает на запрос кода.\n"
            "Проверь интернет/прокси сервера и попробуй ещё раз через кнопку «🔄 Новый код»."
        )
        return False
    except FloodWaitError as e:
        wait_seconds = max(1, int(getattr(e, "seconds", 0) or 0))
        st["code_flood_wait_until"] = now_ts() + wait_seconds
        st["last_code_error"] = f"FloodWait {wait_seconds}s"
        log_event(uid, phone, "AUTH_CODE_FAIL", f"FloodWaitError {wait_seconds}s")
        await msg_or_cb_message.answer(
            "❌ Telegram временно не даёт отправить код на этот номер.\n"
            f"Нужно подождать: <b>{humanize_wait(wait_seconds)}</b>.\n\n"
            "Это ограничение со стороны Telegram, а не ошибка бота.\n"
            "Пока лучше не жать «Новый код» много раз подряд и попробовать вход через QR.",
            reply_markup=auth_entry_kb(),
        )
        return False
    except AuthRestartError:
        log_event(uid, phone, "AUTH_CODE_FAIL", "AuthRestartError")
        await rebuild_pending_login_client(uid, st)
        if force_resend:
            st["resend_count"] = max(0, resend_count - 1)
        return await request_login_code(uid, msg_or_cb_message, force_resend=False)
    except ApiIdInvalidError:
        log_event(uid, phone, "AUTH_CODE_FAIL", "ApiIdInvalidError")
        await msg_or_cb_message.answer(
            "❌ API_ID/API_HASH отклонены Telegram.\n"
            "Задай актуальные данные через кнопку ⚙️ API и попробуй снова."
        )
        return False
    except SendCodeUnavailableError:
        log_event(uid, phone, "AUTH_CODE_FAIL", "SendCodeUnavailableError")
        await msg_or_cb_message.answer(
            "❌ Telegram сейчас не может отправить код этим способом.\n\n"
            "Что сделать:\n"
            "• нажми «🔄 Новый код» чуть позже;\n"
            "• войди через QR — кнопка «🔐 Войти по QR» ниже;\n"
            "• проверь, что в поле телефона указан номер с кодом страны.",
            reply_markup=auth_entry_kb(),
        )
        return False
    except PhoneNumberBannedError:
        log_event(uid, phone, "AUTH_CODE_FAIL", "PhoneNumberBannedError")
        await msg_or_cb_message.answer("❌ Этот номер заблокирован Telegram. Код для него не придёт.")
        return False
    except PhoneNumberInvalidError:
        try:
            await client.disconnect()
        except Exception:
            pass
        log_event(uid, phone, "AUTH_CODE_FAIL", "PhoneNumberInvalidError")
        pending_add.pop(uid, None)
        await msg_or_cb_message.answer("❌ Номер отклонён Telegram. Проверь номер и начни заново.")
        return False
    except Exception as e:
        err_text = str(e)
        log_event(uid, phone, "AUTH_CODE_FAIL", err_text)
        wait_match = re.search(r"wait of\s+(\d+)\s+seconds", err_text, flags=re.IGNORECASE)
        if wait_match:
            wait_seconds = max(1, int(wait_match.group(1)))
            st["code_flood_wait_until"] = now_ts() + wait_seconds
            await msg_or_cb_message.answer(
                "❌ Telegram временно ограничил отправку кода.\n"
                f"Нужно подождать: <b>{humanize_wait(wait_seconds)}</b>.\n\n"
                "После этого можно запросить код снова или использовать QR-вход.",
                reply_markup=auth_entry_kb(),
            )
            return False
        if force_resend and ("hash" in err_text.lower() or "expired" in err_text.lower()):
            await rebuild_pending_login_client(uid, st)
            return await request_login_code(uid, msg_or_cb_message, force_resend=False)
        await msg_or_cb_message.answer(f"❌ Не удалось отправить код: <b>{e}</b>")
        return False


def reset_login_code_state(st: dict, keep_resend_count: bool = True):
    st["phone_code_hash"] = None
    st["phone_code_sent_ts"] = 0
    st["last_code_error"] = ""
    st["code_via_app"] = False
    st["code_flood_wait_until"] = 0
    st["code_next_type"] = ""
    st["code_resend_available_ts"] = 0
    st["code_buffer"] = ""
    st["code_length"] = 5
    if not keep_resend_count:
        st["resend_count"] = 0


async def submit_login_code(uid: int, msg_or_cb_message: Message, clean_code: str) -> bool:
    st = pending_add.get(uid)
    if not st or st.get("step") != "code":
        await msg_or_cb_message.answer("❌ Сейчас нет активного ввода кода. Начни вход заново.")
        return False

    client = st.get("client")
    phone = st.get("phone")
    phone_code_hash = st.get("phone_code_hash")
    expected_length = int(st.get("code_length", 5) or 5)
    st["code_buffer"] = ""

    if len(clean_code) != expected_length:
        await msg_or_cb_message.answer(
            f"❌ Код должен содержать <b>{expected_length}</b> цифр. Введи его кнопками ниже.",
            reply_markup=auth_code_kb_for_state(st, 0),
        )
        return False
    if not client or not phone or not phone_code_hash:
        pending_add.pop(uid, None)
        await msg_or_cb_message.answer(
            "❌ Сессия авторизации потеряна. Нажми «➕ Добавить аккаунт» и начни заново."
        )
        return False

    try:
        if not client.is_connected():
            await client.connect()
        log_event(
            uid,
            phone,
            "AUTH_CODE_TRY",
            f"len={len(clean_code)} hash=yes resend_count={int(st.get('resend_count', 0))}",
        )
        await client.sign_in(
            phone=phone,
            code=clean_code,
            phone_code_hash=phone_code_hash,
        )
    except SessionPasswordNeededError:
        st["step"] = "2fa"
        await send_auth_card(
            msg_or_cb_message,
            "auth_2fa",
            "🔐 <b>Код принят!</b>\n\nТеперь введи облачный пароль 2FA одним сообщением.",
        )
        return True
    except PhoneCodeInvalidError:
        st["last_code_error"] = "invalid"
        await msg_or_cb_message.answer(
            "❌ Неверный код. Введи кнопками именно последний код из Telegram.",
            reply_markup=auth_code_kb_for_state(st, 0),
        )
        return False
    except PhoneCodeExpiredError:
        st["last_code_error"] = "expired"
        await rebuild_pending_login_client(uid, st)
        await msg_or_cb_message.answer(
            "⌛ Код устарел. Я перезапустил вход и запрашиваю новый код; используй только новое сообщение Telegram."
        )
        await request_login_code(uid, msg_or_cb_message, force_resend=False)
        return False
    except AuthRestartError:
        st["last_code_error"] = "auth_restart"
        await rebuild_pending_login_client(uid, st)
        await msg_or_cb_message.answer(
            "⌛ Telegram перезапустил вход. Запрашиваю новый код; используй только последнее сообщение Telegram."
        )
        await request_login_code(uid, msg_or_cb_message, force_resend=False)
        return False
    except Exception as e:
        st["last_code_error"] = str(e)
        if "PHONE_CODE_EXPIRED" in str(e).upper():
            await rebuild_pending_login_client(uid, st)
            await msg_or_cb_message.answer("⌛ Код устарел. Запрашиваю новый код на чистой login-сессии.")
            await request_login_code(uid, msg_or_cb_message, force_resend=False)
            return False
        await msg_or_cb_message.answer(
            "❌ Не удалось подтвердить код.\n"
            f"Ошибка: <b>{html.escape(str(e))}</b>\n\n"
            "Проверь последний код или нажми «🔄 Новый код».",
            reply_markup=auth_code_kb_for_state(st, 0),
        )
        return False

    log_event(uid, phone, "AUTH_SUCCESS", "Авторизация по номеру завершена")
    await finalize_login_success(uid, st, msg_or_cb_message, phone=phone)
    return True


async def sleep_with_subscription_stop(uid: int, phone: str, seconds: int) -> bool:
    end_at = time.monotonic() + max(0, int(seconds))
    while time.monotonic() < end_at:
        if stop_flags.get(uid, {}).get(phone):
            return False
        await asyncio.sleep(min(1, max(0, end_at - time.monotonic())))
    return not stop_flags.get(uid, {}).get(phone)


async def mark_subscription_stopped(uid: int, chat_id: int, phone: str, state: dict, idx: int, done: int, failed: int):
    total = len(state.get("links", []))
    progress.setdefault(uid, {}).setdefault(phone, {})
    progress[uid][phone].update(
        {
            "done": done,
            "failed": failed,
            "total": total,
            "status": "stopped",
            "activity": "остановлено",
            "sleep_until": 0,
        }
    )
    state.update({"index": idx, "done": done, "failed": failed, "status": "stopped", "retry_after_ts": 0})
    save_subscription_state(uid, phone, state)
    log_event(uid, phone, "STOP", f"Остановлено на {idx}/{total}")
    await refresh_stats_box(uid)
    await bot.send_message(chat_id, f"🛑 Подписка остановлена для <b>{phone}</b>")


async def run_subscription(uid: int, chat_id: int, phone: str):
    state = get_subscription_state(uid, phone)
    if not state:
        await bot.send_message(chat_id, "❌ Нет сохранённой задачи для продолжения")
        return

    key = _task_key(uid, phone)
    links = state["links"]
    total = len(links)
    idx = int(state.get("index", 0))
    done = int(state.get("done", 0))
    failed = int(state.get("failed", 0))

    progress.setdefault(uid, {})
    progress[uid][phone] = {
        "done": done,
        "failed": failed,
        "total": total,
        "status": "running",
        "activity": "подготовка",
        "sleep_until": 0,
    }
    stop_flags.setdefault(uid, {})[phone] = False
    log_event(uid, phone, "START", f"Старт подписки: {idx}/{total}")
    await refresh_stats_box(uid)

    try:
        retry_after_ts = int(state.get("retry_after_ts", 0) or 0)
        if retry_after_ts > now_ts():
            remaining = retry_after_ts - now_ts()
            progress[uid][phone].update(
                {"status": "paused_flood", "activity": "пауза Telegram", "sleep_until": retry_after_ts}
            )
            await refresh_stats_box(uid)
            await bot.send_message(
                chat_id,
                "⏳ Telegram пока не разрешает продолжить эту задачу.\n"
                f"Осталось подождать: <b>{humanize_wait(remaining)}</b>.",
            )
            return
        state["retry_after_ts"] = 0

        client = await get_client(uid, phone)
        ready, reason = await verify_client_ready(client)
        if not ready:
            progress[uid][phone].update({"status": "error", "activity": "ошибка сессии"})
            state.update({"index": idx, "done": done, "failed": failed, "status": "error"})
            save_subscription_state(uid, phone, state)
            log_event(uid, phone, "SESSION_ERROR", f"Сессия не готова: {reason}")
            await refresh_stats_box(uid)
            await bot.send_message(
                chat_id,
                "❌ Не удалось работать с сессией аккаунта.\n"
                f"Причина: <b>{html.escape(str(reason))}</b>\n"
                "Добавь аккаунт заново.",
            )
            return

        while idx < total:
            if stop_flags.get(uid, {}).get(phone):
                await mark_subscription_stopped(uid, chat_id, phone, state, idx, done, failed)
                return

            typ, val = links[idx]
            progress[uid][phone].update({"activity": "подписывается", "sleep_until": 0})
            await refresh_stats_box(uid)

            ok = False
            reason = ""
            max_attempts = 7
            for attempt in range(1, max_attempts + 1):
                ok, reason = await try_join(client, typ, val)
                if ok:
                    break
                wait_s = detect_wait_seconds(reason)
                if wait_s is not None:
                    smart_wait = max(5, wait_s + 2)
                    retry_after_ts = now_ts() + smart_wait
                    log_event(uid, phone, "FLOOD_WAIT", f"Ожидание {smart_wait}с ({reason})")
                    if smart_wait > MAX_AUTO_FLOOD_WAIT:
                        progress[uid][phone].update(
                            {"status": "paused_flood", "activity": "пауза Telegram", "sleep_until": retry_after_ts}
                        )
                        state.update(
                            {
                                "index": idx,
                                "done": done,
                                "failed": failed,
                                "status": "paused_flood",
                                "retry_after_ts": retry_after_ts,
                            }
                        )
                        save_subscription_state(uid, phone, state)
                        await refresh_stats_box(uid)
                        await bot.send_message(
                            chat_id,
                            "⏸ Telegram запросил долгую антифлуд-паузу, поэтому задача безопасно сохранена.\n"
                            f"Аккаунт: <b>{phone}</b>\n"
                            f"Повторить можно через: <b>{humanize_wait(smart_wait)}</b>.",
                        )
                        return
                    progress[uid][phone].update({"activity": "антифлуд пауза", "sleep_until": retry_after_ts})
                    await refresh_stats_box(uid)
                    if not await sleep_with_subscription_stop(uid, phone, smart_wait):
                        await mark_subscription_stopped(uid, chat_id, phone, state, idx, done, failed)
                        return
                    continue

                transient_hints = (
                    "timeout",
                    "timed out",
                    "connection",
                    "temporarily",
                    "too many requests",
                    "server error",
                    "rpc call fail",
                )
                if attempt < max_attempts and any(h in reason.lower() for h in transient_hints):
                    backoff = min(2 * attempt, 20)
                    log_event(uid, phone, "SLEEP", f"Повтор через {backoff}с: {reason}")
                    progress[uid][phone].update(
                        {"activity": "повторная попытка", "sleep_until": now_ts() + backoff}
                    )
                    await refresh_stats_box(uid)
                    if not await sleep_with_subscription_stop(uid, phone, backoff):
                        await mark_subscription_stopped(uid, chat_id, phone, state, idx, done, failed)
                        return
                    continue
                break

            if ok:
                done += 1
                progress[uid][phone]["done"] = done
                suffix = " (заявка отправлена)" if reason == "request_sent" else ""
                log_event(uid, phone, "JOIN_OK", f"{typ}:{val}{suffix}")
            else:
                failed += 1
                progress[uid][phone]["failed"] = failed
                log_event(uid, phone, "JOIN_FAIL", f"{typ}:{val} | {reason}")

            idx += 1
            state.update(
                {"index": idx, "done": done, "failed": failed, "status": "running", "retry_after_ts": 0}
            )
            save_subscription_state(uid, phone, state)
            await refresh_stats_box(uid)
            if idx < total:
                sleep_for = random.randint(MIN_DELAY_BETWEEN_JOINS, MAX_DELAY_BETWEEN_JOINS)
                log_event(uid, phone, "SLEEP", f"Пауза {sleep_for}с")
                progress[uid][phone].update({"activity": "сон", "sleep_until": now_ts() + sleep_for})
                await refresh_stats_box(uid)
                if not await sleep_with_subscription_stop(uid, phone, sleep_for):
                    await mark_subscription_stopped(uid, chat_id, phone, state, idx, done, failed)
                    return

        progress[uid][phone].update(
            {"status": "finished", "activity": "завершено", "sleep_until": 0, "failed": failed}
        )
        state.update(
            {"index": total, "done": done, "failed": failed, "status": "finished", "retry_after_ts": 0}
        )
        save_subscription_state(uid, phone, state)
        log_event(uid, phone, "DONE", f"Успешно {done}, ошибок {failed}, всего {total}")
        await refresh_stats_box(uid)
        await bot.send_message(chat_id, f"✅ Завершено\nУспешно: <b>{done}</b>\nОшибок: <b>{failed}</b>")
    except asyncio.CancelledError:
        await mark_subscription_stopped(uid, chat_id, phone, state, idx, done, failed)
    except Exception as e:
        progress.setdefault(uid, {}).setdefault(phone, {})
        progress[uid][phone].update(
            {"status": "error", "activity": "ошибка", "sleep_until": 0, "failed": failed}
        )
        state.update({"index": idx, "done": done, "failed": failed, "status": "error"})
        save_subscription_state(uid, phone, state)
        log_event(uid, phone, "CRASH", str(e))
        await refresh_stats_box(uid)
        await bot.send_message(chat_id, f"❌ Ошибка задачи для <b>{phone}</b>: <b>{html.escape(str(e))}</b>")
    finally:
        if subscription_tasks.get(key) is asyncio.current_task():
            subscription_tasks.pop(key, None)


async def run_dm_broadcast(uid: int, chat_id: int, phone: str):
    key = _task_key(uid, phone)
    run_id: Optional[int] = None
    try:
        text, image_path, delay_seconds, usernames, _ = get_dm_broadcast_settings(uid)
        if not usernames:
            await bot.send_message(chat_id, "❌ Сначала загрузи файл с юзернеймами.")
            return
        if not text and not (image_path and os.path.exists(image_path)):
            await bot.send_message(chat_id, "❌ Сначала задай текст или картинку для рассылки в ЛС.")
            return

        total = len(usernames)
        run_id = create_dm_broadcast_run(uid, phone, total)
        parse_mode = broadcast_text_parse_mode(text)
        client = await get_client(uid, phone)
        sent = 0
        failed = 0
        dm_broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "running",
            "target_users": total,
            "sent": 0,
            "failed": 0,
        }
        await refresh_stats_box(uid)

        for index, username in enumerate(usernames):
            if dm_broadcast_stop_flags.get(key):
                stats = await mark_dm_broadcast_stopped(uid, phone)
                update_dm_broadcast_run(run_id, "stopped", stats)
                await send_dm_broadcast_report(chat_id, "stopped", stats)
                return

            delivered = False
            for _ in range(2):
                try:
                    entity = await client.get_entity(username)
                    if not isinstance(entity, types.User) or bool(getattr(entity, "bot", False)):
                        raise RuntimeError("Получатель не является личным аккаунтом")
                    await send_configured_broadcast_message(client, entity, text, image_path, parse_mode)
                    sent += 1
                    delivered = True
                    log_event(uid, phone, "DM_SENT", f"@{username}")
                    break
                except FloodWaitError as e:
                    wait_s = max(3, int(getattr(e, "seconds", 0) or 0) + 2)
                    if wait_s > MAX_BROADCAST_FLOOD_WAIT:
                        dm_broadcast_progress.setdefault(uid, {})[phone] = {
                            "status": "paused_flood",
                            "target_users": total,
                            "sent": sent,
                            "failed": failed,
                        }
                        stats = get_dm_broadcast_stat_snapshot(uid, phone)
                        update_dm_broadcast_run(run_id, "paused_flood", stats)
                        await refresh_stats_box(uid)
                        await send_dm_broadcast_report(chat_id, "paused_flood", stats)
                        return
                    if not await sleep_with_dm_broadcast_stop(key, wait_s):
                        stats = await mark_dm_broadcast_stopped(uid, phone)
                        update_dm_broadcast_run(run_id, "stopped", stats)
                        await send_dm_broadcast_report(chat_id, "stopped", stats)
                        return
                except Exception as e:
                    if is_spam_restriction_error(e):
                        dm_broadcast_progress.setdefault(uid, {})[phone] = {
                            "status": "spam_blocked",
                            "target_users": total,
                            "sent": sent,
                            "failed": failed,
                        }
                        stats = get_dm_broadcast_stat_snapshot(uid, phone)
                        update_dm_broadcast_run(run_id, "spam_blocked", stats)
                        await refresh_stats_box(uid)
                        await send_dm_broadcast_report(chat_id, "spam_blocked", stats)
                        return
                    log_event(uid, phone, "DM_FAIL", f"@{username}: {e}")
                    break

            if not delivered:
                failed += 1

            dm_broadcast_progress.setdefault(uid, {})[phone] = {
                "status": "running",
                "target_users": total,
                "sent": sent,
                "failed": failed,
            }
            if index % 10 == 0 or index + 1 == total:
                await refresh_stats_box(uid)

            if index + 1 < total and not await sleep_with_dm_broadcast_stop(key, delay_seconds):
                stats = await mark_dm_broadcast_stopped(uid, phone)
                update_dm_broadcast_run(run_id, "stopped", stats)
                await send_dm_broadcast_report(chat_id, "stopped", stats)
                return

        dm_broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "finished",
            "target_users": total,
            "sent": sent,
            "failed": failed,
        }
        stats = get_dm_broadcast_stat_snapshot(uid, phone)
        update_dm_broadcast_run(run_id, "finished", stats)
        await refresh_stats_box(uid)
        await send_dm_broadcast_report(chat_id, "finished", stats)
    except asyncio.CancelledError:
        stats = await mark_dm_broadcast_stopped(uid, phone)
        update_dm_broadcast_run(run_id, "stopped", stats)
        await send_dm_broadcast_report(chat_id, "stopped", stats)
    except Exception as e:
        current = get_dm_broadcast_stat_snapshot(uid, phone)
        dm_broadcast_progress.setdefault(uid, {})[phone] = {"status": "error", **current}
        update_dm_broadcast_run(run_id, "error", current)
        await refresh_stats_box(uid)
        await bot.send_message(chat_id, f"❌ Ошибка рассылки в ЛС: <b>{html.escape(str(e))}</b>")
    finally:
        if dm_broadcast_tasks.get(key) is asyncio.current_task():
            dm_broadcast_tasks.pop(key, None)
            dm_broadcast_stop_flags.pop(key, None)


async def run_scheduled_broadcast(
    schedule_id: int,
    uid: int,
    chat_id: int,
    phone: str,
    run_at: int,
):
    key = _task_key(uid, phone)
    try:
        broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "scheduled",
            "target_groups": 0,
            "sent": 0,
            "failed": 0,
            "skipped_private": 0,
            "skipped_other": 0,
            "run_at": int(run_at),
        }
        wait_seconds = max(0, int(run_at) - now_ts())
        if not await sleep_with_broadcast_stop(key, wait_seconds):
            update_scheduled_broadcast(schedule_id, "cancelled")
            return
        if not sub_active(uid) and not is_admin(uid):
            update_scheduled_broadcast(schedule_id, "subscription_expired")
            await bot.send_message(chat_id, "❌ Отложенная рассылка отменена: подписка больше не активна.")
            return
        if not account_exists(uid, phone):
            update_scheduled_broadcast(schedule_id, "account_missing")
            await bot.send_message(chat_id, f"❌ Отложенная рассылка отменена: аккаунт <b>{phone}</b> не найден.")
            return

        update_scheduled_broadcast(schedule_id, "running")
        await bot.send_message(chat_id, f"🗓 Наступило время запуска. Начинаю рассылку с <b>{phone}</b>.")
        await run_broadcast(uid, chat_id, phone)
        final_status = str(broadcast_progress.get(uid, {}).get(phone, {}).get("status", "finished"))
        update_scheduled_broadcast(schedule_id, final_status)
    except asyncio.CancelledError:
        update_scheduled_broadcast(schedule_id, "cancelled")
        raise
    except Exception as e:
        update_scheduled_broadcast(schedule_id, "error")
        await bot.send_message(
            chat_id,
            f"❌ Не удалось запустить отложенную рассылку: <b>{html.escape(str(e))}</b>",
        )
    finally:
        scheduled_broadcast_tasks.pop(schedule_id, None)
        if broadcast_tasks.get(key) is asyncio.current_task():
            broadcast_tasks.pop(key, None)
            broadcast_stop_flags.pop(key, None)


def start_scheduled_broadcast_task(
    schedule_id: int,
    uid: int,
    chat_id: int,
    phone: str,
    run_at: int,
):
    key = _task_key(uid, phone)
    broadcast_stop_flags[key] = False
    task = asyncio.create_task(
        run_scheduled_broadcast(schedule_id, uid, chat_id, phone, run_at)
    )
    scheduled_broadcast_tasks[schedule_id] = task
    broadcast_tasks[key] = task
    return task


async def restore_scheduled_broadcasts():
    for item in list_pending_scheduled_broadcasts():
        uid = int(item["user_id"])
        phone = str(item["phone"])
        key = _task_key(uid, phone)
        if broadcast_tasks.get(key):
            update_scheduled_broadcast(int(item["id"]), "duplicate_cancelled")
            continue
        start_scheduled_broadcast_task(
            int(item["id"]),
            uid,
            int(item["chat_id"]),
            phone,
            int(item["run_at"]),
        )


async def run_broadcast(uid: int, chat_id: int, phone: str):
    key = f"{uid}:{phone}"
    run_id: Optional[int] = None
    try:
        text, image_path, delay_seconds = get_broadcast_settings(uid)
        if image_path and not os.path.exists(image_path):
            image_path = ""
        if not text and not image_path:
            await bot.send_message(chat_id, "❌ Сначала задай текст или картинку для рассылки.")
            return

        run_id = create_broadcast_run(uid, phone)
        parse_mode = broadcast_text_parse_mode(text)
        client = await get_client(uid, phone)
        dialogs = await client.get_dialogs()
        sent = 0
        failed = 0
        skipped_private = 0
        skipped_other = 0
        target_groups = 0
        broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "running",
            "target_groups": 0,
            "sent": 0,
            "failed": 0,
            "skipped_private": 0,
            "skipped_other": 0,
        }
        await refresh_stats_box(uid)

        for d in dialogs:
            if broadcast_stop_flags.get(key):
                broadcast_progress.setdefault(uid, {})[phone] = {
                    "status": "running",
                    "target_groups": target_groups,
                    "sent": sent,
                    "failed": failed,
                    "skipped_private": skipped_private,
                    "skipped_other": skipped_other,
                }
                stats = await mark_broadcast_stopped(uid, phone)
                update_broadcast_run(run_id, "stopped", stats)
                await send_broadcast_stopped_report(chat_id, stats)
                return

            entity = getattr(d, "entity", None)
            if entity is None:
                skipped_other += 1
                continue
            if isinstance(entity, types.User):
                skipped_private += 1
                continue
            if not is_group_dialog_entity(entity):
                skipped_other += 1
                continue
            target_groups += 1
            broadcast_progress.setdefault(uid, {})[phone].update(
                {
                    "status": "running",
                    "target_groups": target_groups,
                    "sent": sent,
                    "failed": failed,
                    "skipped_private": skipped_private,
                    "skipped_other": skipped_other,
                }
            )

            delivered = False
            for delivery_attempt in range(2):
                try:
                    await send_configured_broadcast_message(client, entity, text, image_path, parse_mode)
                    sent += 1
                    delivered = True
                    break
                except FloodWaitError as e:
                    wait_s = max(3, int(getattr(e, "seconds", 0) or 0) + 2)
                    if wait_s > MAX_BROADCAST_FLOOD_WAIT:
                        broadcast_progress.setdefault(uid, {})[phone] = {
                            "status": "paused_flood",
                            "target_groups": target_groups,
                            "sent": sent,
                            "failed": failed,
                            "skipped_private": skipped_private,
                            "skipped_other": skipped_other,
                        }
                        await refresh_stats_box(uid)
                        update_broadcast_run(run_id, "paused_flood", get_broadcast_stat_snapshot(uid, phone))
                        await bot.send_message(
                            chat_id,
                            "⏸ Рассылка остановлена: Telegram запросил долгую антифлуд-паузу.\n"
                            f"Аккаунт: <b>{phone}</b>\n"
                            f"Подожди <b>{humanize_wait(wait_s)}</b> перед новым запуском.",
                        )
                        return
                    if not await sleep_with_broadcast_stop(key, wait_s):
                        stats = await mark_broadcast_stopped(uid, phone)
                        update_broadcast_run(run_id, "stopped", stats)
                        await send_broadcast_stopped_report(chat_id, stats)
                        return
                except Exception as e:
                    if is_spam_restriction_error(e):
                        await bot.send_message(
                            chat_id,
                            "❌ Рассылка остановлена из-за ограничения Telegram.\n"
                            f"Аккаунт: <b>{phone}</b>\n\n"
                            f"{spam_restriction_hint()}",
                        )
                        broadcast_progress.setdefault(uid, {})[phone] = {
                            "status": "spam_blocked",
                            "target_groups": target_groups,
                            "sent": sent,
                            "failed": failed,
                            "skipped_private": skipped_private,
                            "skipped_other": skipped_other,
                        }
                        await refresh_stats_box(uid)
                        update_broadcast_run(run_id, "spam_blocked", get_broadcast_stat_snapshot(uid, phone))
                        return
                    log_event(
                        uid,
                        phone,
                        "BROADCAST_FAIL",
                        f"{getattr(entity, 'title', '') or getattr(entity, 'id', '')}: {e}",
                    )
                    break

            if not delivered:
                failed += 1
                broadcast_progress.setdefault(uid, {})[phone].update(
                    {
                        "status": "running",
                        "target_groups": target_groups,
                        "sent": sent,
                        "failed": failed,
                        "skipped_private": skipped_private,
                        "skipped_other": skipped_other,
                    }
                )
                await refresh_stats_box(uid)
                # Pace even after failures so Telegram does not see a burst of requests.
                if not await sleep_with_broadcast_stop(key, delay_seconds):
                    stats = await mark_broadcast_stopped(uid, phone)
                    update_broadcast_run(run_id, "stopped", stats)
                    await send_broadcast_stopped_report(chat_id, stats)
                    return
                continue

            broadcast_progress.setdefault(uid, {})[phone].update(
                {
                    "status": "running",
                    "target_groups": target_groups,
                    "sent": sent,
                    "failed": failed,
                    "skipped_private": skipped_private,
                    "skipped_other": skipped_other,
                }
            )
            await refresh_stats_box(uid)
            if not await sleep_with_broadcast_stop(key, delay_seconds):
                stats = await mark_broadcast_stopped(uid, phone)
                update_broadcast_run(run_id, "stopped", stats)
                await send_broadcast_stopped_report(chat_id, stats)
                return

        broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "finished",
            "target_groups": target_groups,
            "sent": sent,
            "failed": failed,
            "skipped_private": skipped_private,
            "skipped_other": skipped_other,
        }
        update_broadcast_run(run_id, "finished", get_broadcast_stat_snapshot(uid, phone))
        await refresh_stats_box(uid)
        await bot.send_message(
            chat_id,
            "✅ Рассылка завершена.\n"
            f"Групп найдено: <b>{target_groups}</b>\n"
            f"Отправлено: <b>{sent}</b>\n"
            f"Ошибок: <b>{failed}</b>\n"
            f"Пропущено личек: <b>{skipped_private}</b>\n"
            f"Пропущено прочих диалогов: <b>{skipped_other}</b>",
        )
    except asyncio.CancelledError:
        stats = await mark_broadcast_stopped(uid, phone)
        update_broadcast_run(run_id, "stopped", stats)
        await send_broadcast_stopped_report(chat_id, stats)
    except Exception as e:
        current = broadcast_progress.get(uid, {}).get(phone, {})
        broadcast_progress.setdefault(uid, {})[phone] = {
            "status": "error",
            "target_groups": int(current.get("target_groups", 0)),
            "sent": int(current.get("sent", 0)),
            "failed": int(current.get("failed", 0)),
            "skipped_private": int(current.get("skipped_private", 0)),
            "skipped_other": int(current.get("skipped_other", 0)),
        }
        update_broadcast_run(run_id, "error", get_broadcast_stat_snapshot(uid, phone))
        await refresh_stats_box(uid)
        await bot.send_message(chat_id, f"❌ Ошибка рассылки: <b>{html.escape(str(e))}</b>")
    finally:
        if broadcast_tasks.get(key) is asyncio.current_task():
            broadcast_tasks.pop(key, None)
            broadcast_stop_flags.pop(key, None)


@dp.message(Command("start"))
async def cmd_start(msg: Message):
    uid = msg.from_user.id
    created_ts = now_ts()
    referrer_id = parse_start_referrer(msg.text or "")
    linked_referrer = False
    is_new_user = False
    with db() as c:
        existing = c.execute("SELECT user_id FROM users WHERE user_id=?", (uid,)).fetchone()
        c.execute("INSERT OR IGNORE INTO users (user_id, created_ts) VALUES (?,?)", (uid, created_ts))
        c.execute(
            """
            UPDATE users
            SET
                created_ts = COALESCE(created_ts, ?),
                username = ?,
                first_name = ?,
                last_name = ?
            WHERE user_id=?
            """,
            (
                created_ts,
                (msg.from_user.username or "").lower() or None,
                msg.from_user.first_name,
                msg.from_user.last_name,
                uid,
            ),
        )
    save_user_profile(msg.from_user)
    if not existing:
        is_new_user = True
        linked_referrer = attach_referrer_if_possible(uid, referrer_id)

    welcome_text = tr(uid, "welcome")
    if linked_referrer:
        welcome_text += tr(uid, "ref_linked")

    await send_panel_photo(msg.chat.id, "welcome", welcome_text, reply_markup=main_kb(uid))
    try:
        await bot.send_message(msg.chat.id, tr(uid, "welcome_cta"), reply_markup=welcome_cta_kb(uid))
    except Exception:
        pass

    if is_new_user:
        await notify_admins_about_new_user(msg.from_user)

    if linked_referrer and referrer_id:
        try:
            await bot.send_message(
                referrer_id,
                "👥 У тебя новый реферал.\n"
                f"Пользователь: <code>{uid}</code>",
            )
        except Exception:
            pass


@dp.message(Command("myid"))
async def cmd_myid(msg: Message):
    await msg.answer(f"Твой ID: <code>{msg.from_user.id}</code>")


@dp.message(Command("add_admin"))
async def cmd_add_admin(msg: Message):
    if not is_admin(msg.from_user.id):
        await msg.answer("⛔ Нет доступа")
        return
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await msg.answer("Формат: <code>/add_admin USER_ID</code>")
        return
    new_admin = int(parts[1])
    add_admin(new_admin)
    await msg.answer(f"✅ Админ добавлен: <code>{new_admin}</code>")


@dp.message(Command("grant_sub"))
async def cmd_grant_sub(msg: Message):
    if not is_admin(msg.from_user.id):
        await msg.answer("⛔ Нет доступа")
        return
    parts = (msg.text or "").split()
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await msg.answer("Формат: <code>/grant_sub USER_ID DAYS</code>")
        return
    target_uid = int(parts[1])
    days = int(parts[2])
    new_exp = grant_subscription_days(target_uid, days)
    await msg.answer(f"✅ Подписка выдана пользователю <code>{target_uid}</code> до <b>{fmt_ts(new_exp)}</b>")
    try:
        await bot.send_message(target_uid, f"✅ Администратор выдал подписку до <b>{fmt_ts(new_exp)}</b>")
    except Exception:
        pass


@dp.message(Command("revoke_sub"))
async def cmd_revoke_sub(msg: Message):
    if not is_admin(msg.from_user.id):
        await msg.answer("⛔ Нет доступа")
        return
    parts = (msg.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await msg.answer("Формат: <code>/revoke_sub USER_ID</code>")
        return
    target_uid = int(parts[1])
    revoke_subscription(target_uid)
    await msg.answer(f"✅ Подписка забрана у пользователя <code>{target_uid}</code>")
    try:
        await bot.send_message(target_uid, "⚠️ Администратор отключил вашу подписку.")
    except Exception:
        pass


@dp.message(F.text.in_({"📂 Меню", "📂 Menu"}))
async def menu(msg: Message):
    await send_panel_photo(msg.chat.id, "menu", localized_menu_caption(msg.from_user.id), reply_markup=quick_menu_kb(msg.from_user.id))


@dp.message(F.text.in_({"🎡 Колесо", "🎡 Wheel"}))
async def menu_wheel(msg: Message):
    await send_wheel_panel(msg.chat.id, msg.from_user.id)


@dp.message(F.text.in_({"📊 Статистика", "📊 Statistics"}))
async def menu_stats(msg: Message):
    uid = msg.from_user.id
    await send_stats_panel(uid, msg.chat.id)


@dp.message(F.text.in_({"🆘 Поддержка", "🆘 Support"}))
async def menu_support(msg: Message):
    await send_panel_photo(msg.chat.id, "support", tr(msg.from_user.id, "support_text"))


@dp.message(F.text.in_({"🌐 Язык", "🌐 Language"}))
async def menu_language(msg: Message):
    await send_panel_photo(
        msg.chat.id,
        "language",
        tr(msg.from_user.id, "language_title"),
        reply_markup=language_kb(msg.from_user.id),
    )


@dp.message(F.text.in_({"📣 Рассылка", "📣 Рассылка по чатам", "📣 Broadcast", "📣 Broadcast to chats"}))
async def menu_broadcast(msg: Message):
    uid = msg.from_user.id
    if not sub_active(uid) and not is_admin(uid):
        await send_paywall(msg.chat.id, uid, "📣 Рассылка")
        return
    await send_broadcast_mode_panel(msg.chat.id, uid)


@dp.message(F.text.in_({"🛠 Админ-панель", "🛠 Admin panel"}))
async def admin_panel(msg: Message):
    if not is_admin(msg.from_user.id):
        await msg.answer("⛔ Нет доступа")
        return
    await msg.answer(
        "🛠 <b>Админ-панель</b>\n"
        "Команды:\n"
        "• <code>/grant_sub USER_ID DAYS</code> — выдать подписку\n"
        "• <code>/revoke_sub USER_ID</code> — забрать подписку\n"
        "• <code>/add_admin USER_ID</code> — добавить админа\n"
        "• Кнопка <b>«📨 Рассылка пользователям»</b> — отправить сообщение всем, кто нажимал /start"
    )


@dp.callback_query()
async def callbacks(cb: CallbackQuery):
    uid = cb.from_user.id
    data = cb.data or ""
    save_user_profile(cb.from_user)
    await cb.answer()
    if data != "buy:promo":
        pending_promo_code.discard(uid)

    if data == "ui:home":
        await send_panel_photo(cb.message.chat.id, "menu", localized_menu_caption(uid), reply_markup=quick_menu_kb(uid))

    elif data == "ui:section_billing" and get_user_lang(uid) == "en":
        await send_panel_photo(
            cb.message.chat.id,
            "billing",
            localized_section_caption(uid, "section_billing_title", "section_billing_sub"),
            reply_markup=section_billing_kb(uid),
        )

    elif data == "ui:section_accounts" and get_user_lang(uid) == "en":
        await send_panel_photo(
            cb.message.chat.id,
            "accounts",
            localized_section_caption(uid, "section_accounts_title", "section_accounts_sub"),
            reply_markup=section_accounts_kb(uid),
        )

    elif data == "ui:section_actions" and get_user_lang(uid) == "en":
        await send_panel_photo(
            cb.message.chat.id,
            "actions",
            localized_section_caption(uid, "section_actions_title", "section_actions_sub"),
            reply_markup=section_actions_kb(uid),
        )

    elif data == "ui:section_tools" and get_user_lang(uid) == "en":
        await send_panel_photo(
            cb.message.chat.id,
            "tools",
            localized_section_caption(uid, "section_tools_title", "section_tools_sub"),
            reply_markup=section_tools_kb(uid),
        )

    elif data == "ui:section_admin" and get_user_lang(uid) == "en":
        if not is_admin(uid):
            await cb.message.answer("⛔ No access")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "admin",
            localized_section_caption(uid, "section_admin_title", "section_admin_sub"),
            reply_markup=section_admin_kb(uid),
        )

    elif data == "ui:section_billing":
        await send_panel_photo(
            cb.message.chat.id,
            "billing",
            section_caption("💳 <b>Подписка и рефералка</b>", "Здесь покупка, пробный доступ, текущая подписка и реферальный баланс."),
            reply_markup=section_billing_kb(uid),
        )

    elif data == "ui:section_accounts":
        await send_panel_photo(
            cb.message.chat.id,
            "accounts",
            section_caption("➕ <b>Аккаунты</b>", "Добавление аккаунта, настройка API, логи и управление сохранёнными сессиями."),
            reply_markup=section_accounts_kb(uid),
        )

    elif data == "ui:section_actions":
        await send_panel_photo(
            cb.message.chat.id,
            "actions",
            section_caption("🚀 <b>Запуск и чаты</b>", "Основные действия с аккаунтами: запуск, пауза, продолжение, ADD-папки и очистка."),
            reply_markup=section_actions_kb(uid),
        )

    elif data == "ui:section_tools":
        await send_panel_photo(
            cb.message.chat.id,
            "tools",
            section_caption("🛠 <b>Сервис</b>", "Вспомогательные разделы: рассылка, статистика и связь с поддержкой."),
            reply_markup=section_tools_kb(uid),
        )

    elif data == "ui:section_admin":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "admin",
            section_caption("🛠 <b>Админ-раздел</b>", "Выдача и отзыв подписки, рассылка пользователям и служебные действия."),
            reply_markup=section_admin_kb(uid),
        )

    elif data == "ui:language":
        await send_panel_photo(
            cb.message.chat.id,
            "language",
            tr(uid, "language_title"),
            reply_markup=language_kb(uid),
        )

    elif data.startswith("lang:set:"):
        lang = data.split(":")[-1]
        set_user_lang(uid, lang)
        await cb.message.answer(tr(uid, "language_saved"), reply_markup=main_kb(uid))

    elif data == "ui:broadcast_panel":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        await send_broadcast_mode_panel(cb.message.chat.id, uid)

    elif data == "ui:broadcast_chats":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        await send_chat_broadcast_panel(cb.message.chat.id, uid)

    elif data == "ui:broadcast_dm":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        await send_dm_broadcast_panel(cb.message.chat.id, uid)

    elif data == "ui:support_panel":
        await send_panel_photo(cb.message.chat.id, "support", SUPPORT_TEXT)

    elif data == "ui:stats_panel":
        await send_stats_panel(uid, cb.message.chat.id)

    elif data == "ui:stats_full":
        await send_detailed_stats_panel(uid, cb.message.chat.id)

    elif data == "ui:web_panel":
        if not WEB_ENABLED:
            await cb.message.answer("🌐 Веб-версия сейчас отключена.")
            return
        mini = web_is_public_https()
        rows = [
            [
                web_launch_button(
                    uid,
                    "🎡 Колесо" if mini else "🌐 Колесо в браузере",
                    "wheel",
                )
            ],
            [
                web_launch_button(
                    uid,
                    "📊 Статистика" if mini else "🌐 Статистика в браузере",
                    "stats",
                )
            ],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
        ]
        lines = [
            "🌐 <b>Веб-версия JoinFlow</b>",
            "",
            "🎡 <b>Колесо фортуны</b> — крутится по-настоящему: анимация, звук и конфетти при вращении. Приз начисляется сразу после остановки.",
            "📊 <b>Статистика</b> — карточки, график вступлений за 14 дней и сводка по рассылкам.",
            "",
        ]
        if mini:
            lines += [
                "📱 Это <b>мини-приложение</b>: синяя кнопка <b>«🎡 Колесо»</b> внизу чата открывает его в один тап прямо внутри Telegram.",
                "Кнопки ниже тоже открывают мини-приложение.",
            ]
        else:
            lines += [
                "Кнопки ниже открывают твою личную ссылку. Не передавай её другим — она даёт доступ к твоим данным.",
                "",
                f"ℹ️ Сейчас ссылка ведёт на <code>http://127.0.0.1:{WEB_PORT}</code> — она открывается на этом компьютере. "
                "Для телефона нужен публичный HTTPS-адрес: включи <code>WEB_TUNNEL_AUTOSTART=1</code> (бесплатный туннель Tunnelmole) "
                "или укажи <code>WEB_PUBLIC_URL</code>.",
            ]
        await send_panel_photo(
            cb.message.chat.id,
            "web",
            "\n".join(lines),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )

    elif data == "ui:add_acc":
        old_state = pending_add.get(uid)
        if old_state:
            await fail_pending_login(uid, old_state)
        pending_add[uid] = {"step": "phone", "proxy_url": ""}
        await send_panel_photo(
            cb.message.chat.id,
            "auth_phone",
            "📞 <b>Добавление аккаунта</b>\n\n"
            "Введи номер телефона одним сообщением, например <code>+7 999 123-45-67</code>.\n\n"
            "После этого Telegram пришлёт код входа. Если аккаунт уже открыт на телефоне или ПК, "
            "код появится <b>внутри Telegram</b> — в официальном чате «Telegram» (галочка, ID 777000). "
            "Код можно ввести кнопками или отправить сообщением в этот чат.\n\n"
            "Другие способы входа:\n"
            "• 🔐 Войти по QR\n"
            "• 📄 отправить файл <code>.session</code>\n"
            "• 🗂 отправить ZIP с папкой <code>tdata</code>",
            reply_markup=auth_entry_kb(),
        )

    elif data == "ui:proxy":
        await send_panel_photo(
            cb.message.chat.id,
            "proxy",
            "🌐 <b>Прокси аккаунтов</b>\n\nВыбери аккаунт. У каждого клиента и каждого аккаунта сохраняется свой отдельный прокси.",
            reply_markup=proxy_account_kb(uid),
        )

    elif data.startswith("proxyacc:"):
        phone = data.split(":", 1)[1]
        if not account_exists(uid, phone):
            await cb.message.answer("❌ Аккаунт не найден")
            return
        summary = html.escape(proxy_summary(get_account_proxy(uid, phone)))
        await send_panel_photo(
            cb.message.chat.id,
            "proxy",
            f"🌐 <b>Прокси аккаунта {phone}</b>\n\nТекущая настройка: <b>{summary}</b>",
            reply_markup=proxy_details_kb(uid, phone),
        )

    elif data.startswith("proxyset:"):
        phone = data.split(":", 1)[1]
        if not account_exists(uid, phone):
            await cb.message.answer("❌ Аккаунт не найден")
            return
        pending_proxy[uid] = phone
        await send_panel_photo(
            cb.message.chat.id,
            "proxy",
            "Пришли прокси одним сообщением. Поддерживаемые форматы:\n\n"
            "<code>socks5://login:password@host:port</code>\n"
            "<code>http://login:password@host:port</code>\n"
            "<code>host:port:login:password</code>\n"
            "<code>host:port</code> — будет использован SOCKS5\n\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data.startswith("proxycheck:"):
        phone = data.split(":", 1)[1]
        if not account_exists(uid, phone):
            await cb.message.answer("❌ Аккаунт не найден")
            return
        if not get_account_proxy(uid, phone):
            await cb.message.answer("⚠️ Для этого аккаунта прокси не настроен")
            return
        wait_message = await cb.message.answer("🔎 Проверяю подключение аккаунта через его прокси...")
        try:
            await disconnect_cached_client(uid, phone)
            client = await get_client(uid, phone)
            me = await client.get_me()
            label = account_phone_label(getattr(me, "phone", None), getattr(me, "id", None))
            await wait_message.edit_text(f"✅ Прокси работает. Telegram-аккаунт <b>{label}</b> подключён.")
        except Exception as e:
            await wait_message.edit_text(f"❌ Не удалось подключиться через прокси: <b>{html.escape(str(e))}</b>")

    elif data.startswith("proxydel:"):
        phone = data.split(":", 1)[1]
        if not set_account_proxy(uid, phone, ""):
            await cb.message.answer("❌ Аккаунт не найден")
            return
        pending_proxy.pop(uid, None)
        await disconnect_cached_client(uid, phone)
        await send_panel_photo(
            cb.message.chat.id,
            "proxy",
            f"✅ Прокси аккаунта <b>{phone}</b> удалён. Будет использоваться прямое подключение.",
        )

    elif data == "auth:proxy":
        st = pending_add.get(uid)
        if not st or st.get("step") not in {"phone", "login_proxy"}:
            await cb.message.answer(
                "❌ Прокси можно задать до запроса кода. Отмени текущий вход и начни заново."
            )
            return
        st["step"] = "login_proxy"
        await cb.message.answer(
            "🌐 Пришли прокси для входа одним сообщением.\n\n"
            "Поддерживаются:\n"
            "<code>socks5://login:password@host:port</code>\n"
            "<code>http://login:password@host:port</code>\n"
            "<code>host:port:login:password</code>\n\n"
            "Чтобы вернуться без прокси, напиши <code>без прокси</code>."
        )

    elif data == "auth:noop":
        return

    elif data.startswith("auth:digit:"):
        st = pending_add.get(uid)
        digit = data.rsplit(":", 1)[-1]
        if not st or st.get("step") != "code" or digit not in "0123456789":
            await cb.message.answer("❌ Ввод кода уже не активен. Начни вход заново.")
            return
        code_length = int(st.get("code_length", 5) or 5)
        code_buffer = str(st.get("code_buffer", ""))
        if len(code_buffer) < code_length:
            code_buffer += digit
            st["code_buffer"] = code_buffer
        try:
            await cb.message.edit_reply_markup(
                reply_markup=auth_code_kb_for_state(st, len(code_buffer))
            )
        except Exception:
            pass

    elif data == "auth:backspace":
        st = pending_add.get(uid)
        if not st or st.get("step") != "code":
            await cb.message.answer("❌ Ввод кода уже не активен. Начни вход заново.")
            return
        code_length = int(st.get("code_length", 5) or 5)
        code_buffer = str(st.get("code_buffer", ""))[:-1]
        st["code_buffer"] = code_buffer
        try:
            await cb.message.edit_reply_markup(
                reply_markup=auth_code_kb_for_state(st, len(code_buffer))
            )
        except Exception:
            pass

    elif data == "auth:submit":
        st = pending_add.get(uid)
        if not st or st.get("step") != "code":
            await cb.message.answer("❌ Ввод кода уже не активен. Начни вход заново.")
            return
        code_length = int(st.get("code_length", 5) or 5)
        code_buffer = str(st.get("code_buffer", ""))
        if len(code_buffer) != code_length:
            await cb.message.answer(
                f"❌ Введи все <b>{code_length}</b> цифр кода кнопками ниже.",
                reply_markup=auth_code_kb_for_state(st, len(code_buffer)),
            )
            return
        await submit_login_code(uid, cb.message, code_buffer)

    elif data == "auth:cancel":
        st = pending_add.get(uid)
        if st:
            await fail_pending_login(uid, st)
        await cb.message.answer("❌ Вход отменён")

    elif data == "auth:qr":
        await start_qr_login(uid, cb.message)

    elif data == "auth:help":
        await send_panel_photo(
            cb.message.chat.id,
            "auth_help",
            auth_code_help_text(),
            reply_markup=auth_help_kb(),
        )

    elif data == "auth:showcode":
        st = pending_add.get(uid)
        if not st or st.get("step") not in {"code", "2fa"}:
            await cb.message.answer("❌ Ввод кода уже не активен. Начни вход заново.")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "auth_code",
            "🔐 <b>Ввод кода</b>\n\n"
            "Введи последний код из Telegram кнопками ниже или отправь его сообщением в этот чат.\n\n"
            "Если код не пришёл — нажми «❓ Где искать код» или «🔄 Новый код».",
            reply_markup=auth_code_kb_for_state(st, len(str(st.get("code_buffer", "")))),
        )

    elif data == "auth:resend":
        st = pending_add.get(uid)
        if not st or st.get("step") not in {"code", "2fa"}:
            await cb.message.answer("❌ Сейчас нет активного ввода кода")
            return
        await request_login_code(uid, cb.message, force_resend=True)

    elif data == "ui:buy":
        await send_buy_panel(cb.message.chat.id, uid)

    elif data.startswith("buy:plan:"):
        try:
            months = int(data.split(":")[2])
        except ValueError:
            months = 0
        if months not in get_plans():
            await cb.message.answer("❌ Неизвестный тариф")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "plan",
            plan_details_text(months, uid),
            reply_markup=buy_asset_kb(months),
        )

    elif data.startswith("buy:asset:"):
        parts = data.split(":")
        if len(parts) != 4:
            await cb.message.answer("❌ Неизвестный тариф")
            return
        _, _, months_raw, asset = parts
        try:
            months = int(months_raw)
        except ValueError:
            months = 0
        plans = get_plans()
        if months not in plans:
            await cb.message.answer("❌ Неизвестный тариф")
            return
        if asset not in ASSETS:
            await cb.message.answer("❌ Неизвестная валюта")
            return
        plan = plans[months]
        promo = get_selected_promo(uid)
        final_usd = apply_promo_to_price(plan["usd"], promo)
        promo_code = promo["code"] if promo else ""
        try:
            inv = await crypto_create_invoice_usd(
                usd_amount=final_usd,
                asset=asset,
                payload=f"sub:{uid}:{months}:{asset}:{now_ts()}",
                desc=f"Подписка {months} мес." + (f" (промо −{int(promo['percent'])}%)" if promo else ""),
            )
            invoice_id = int(inv["invoice_id"])
            pay_url = str(inv.get("bot_invoice_url") or inv.get("pay_url") or "")
            with db() as c:
                c.execute(
                    """
                    INSERT OR REPLACE INTO invoices
                        (invoice_id, user_id, days, usd, asset, status, created_ts, pay_url, promo_code)
                    VALUES (?,?,?,?,?,?,?,?,?)
                    """,
                    (invoice_id, uid, plan["days"], final_usd, asset, "pending", now_ts(), pay_url, promo_code),
                )
            saving = plan_saving_percent(plan)
            extra = f" · выгода −{saving}%" if saving else ""
            promo_line = ""
            if promo:
                promo_line = (
                    f"🎟 Промокод: <code>{html.escape(promo['code'])}</code> "
                    f"(−{int(promo['percent'])}%) — вместо ${fmt_price(plan['usd'])}\n"
                )
            await send_panel_photo(
                cb.message.chat.id,
                "invoice",
                "🧾 <b>Счёт создан</b>\n\n"
                f"Тариф: <b>{months_word(months)}</b>{extra}\n"
                f"{promo_line}"
                f"К оплате: <b>${fmt_price(final_usd)}</b> ({asset})\n\n"
                "Оплата зачисляется автоматически — обычно в течение 1–2 минут после подтверждения сети.\n"
                "Счёт действует 1 час.",
                reply_markup=buy_invoice_kb(pay_url, invoice_id) if pay_url else buy_asset_kb(months),
            )
        except Exception as e:
            await cb.message.answer(
                "❌ Не удалось создать счёт для оплаты.\n"
                f"Ошибка: <b>{e}</b>\n"
                f"Напиши в поддержку: {SUPPORT_CONTACT}"
            )

    elif data == "buy:promo":
        pending_promo_code.add(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "promo",
            "🎟 <b>Ввод промокода</b>\n\nПришли промокод сообщением — например, <code>JF-AB12CD</code>.\n"
            "Скидка применится к следующей покупке.\n\nДля отмены напиши <code>отмена</code>.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="⬅️ К тарифам", callback_data="ui:buy")]]
            ),
        )

    elif data == "buy:promo_clear":
        pending_promo_code.discard(uid)
        clear_selected_promo(uid)
        await send_buy_panel(cb.message.chat.id, uid, "✅ Промокод убран — цены снова обычные.")

    elif data.startswith("buy:check:"):
        try:
            check_id = int(data.split(":", 2)[2])
        except ValueError:
            await cb.message.answer("❌ Счёт не найден")
            return
        with db() as c:
            inv_row = c.execute(
                "SELECT user_id, status FROM invoices WHERE invoice_id=?",
                (check_id,),
            ).fetchone()
        if not inv_row or int(inv_row["user_id"]) != uid:
            await cb.message.answer("❌ Счёт не найден")
            return
        if inv_row["status"] == "paid":
            await cb.message.answer("✅ Этот счёт уже оплачен — подписка активна.")
            return
        try:
            invoices = await crypto_get_invoices([check_id])
        except Exception as e:
            await cb.message.answer(f"❌ Не удалось проверить оплату: <b>{html.escape(str(e))}</b>")
            return
        inv_obj = None
        for item in invoices:
            if item.get("invoice_id") is not None and int(item.get("invoice_id")) == check_id:
                inv_obj = item
                break
        status = str((inv_obj or {}).get("status") or "").lower()
        if status == "paid":
            await process_paid_invoice(check_id, inv_obj)
            return
        if status == "expired":
            mark_invoice_status(check_id, "expired")
            await cb.message.answer(
                "⌛ Счёт истёк. Создай новый — это займёт пару секунд.",
                reply_markup=buy_plan_kb(uid),
            )
            return
        await cb.message.answer(
            "⏳ Платёж пока не поступил.\n"
            "Обычно зачисление занимает до 1–2 минут после подтверждения сети — "
            "нажми «🔄 Я оплатил — проверить» ещё раз чуть позже."
        )

    elif data == "dm:upload":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_dm_username_file.add(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "dm_file",
            "📄 Пришли файл <code>.txt</code> или <code>.csv</code> с юзернеймами — или просто отправь список сообщением.\n"
            "Можно по одному в строке, через запятую, в виде <code>@username</code> или <code>https://t.me/username</code>.\n\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data == "dm:edit_text":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_dm_broadcast_text.add(uid)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "dm_text",
            "✏️ Отправь текст для рассылки в личные сообщения.\n\nДля отмены напиши <code>отмена</code>.",
        )

    elif data == "dm:edit_image":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_dm_broadcast_image.add(uid)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "dm_image",
            "🖼 Отправь картинку для рассылки в ЛС одним фото.\n\nДля отмены напиши <code>отмена</code>.",
        )

    elif data == "dm:edit_delay":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_dm_broadcast_delay.add(uid)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        _, _, delay_seconds, _, _ = get_dm_broadcast_settings(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "dm_delay",
            "⏱ Отправь интервал между личными сообщениями в секундах.\n"
            f"Сейчас стоит: <b>{dm_broadcast_delay_label(delay_seconds)}</b>\n"
            f"Допустимый диапазон: <b>{MIN_DM_BROADCAST_DELAY}-{MAX_DM_BROADCAST_DELAY}</b> сек.\n\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data == "dm:start":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        text, image_path, _, usernames, _ = get_dm_broadcast_settings(uid)
        if not usernames:
            await cb.message.answer("❌ Сначала загрузи файл с юзернеймами.")
            return
        if not text and not (image_path and os.path.exists(image_path)):
            await cb.message.answer("❌ Сначала задай текст или картинку.")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "dm_start",
            "▶️ <b>Запуск рассылки в ЛС</b>\n\nВыбери аккаунт, с которого пойдёт рассылка в ЛС:",
            reply_markup=accounts_kb(uid, "dmacc"),
        )

    elif data == "dm:preview":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "👁 Предпросмотр рассылки")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "dm_preview",
            "👁 <b>Предпросмотр ЛС</b>\n\nВыбери аккаунт — предпросмотр придёт в его Избранное:",
            reply_markup=accounts_kb(uid, "dmpreview"),
        )

    elif data == "dm:stop":
        await send_panel_photo(
            cb.message.chat.id,
            "dm_stop",
            "⛔ <b>Остановка рассылки в ЛС</b>\n\nВыбери аккаунт:",
            reply_markup=accounts_kb(uid, "dmstop"),
        )

    elif data.startswith("dmacc:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        phone = data.split(":", 1)[1]
        key = _task_key(uid, phone)
        task = dm_broadcast_tasks.get(key)
        if task and not task.done():
            await cb.message.answer("⚠️ Рассылка в ЛС уже выполняется на этом аккаунте.")
            return
        chat_task = broadcast_tasks.get(key)
        if chat_task and not chat_task.done():
            await cb.message.answer("⚠️ На этом аккаунте уже выполняется рассылка по чатам.")
            return
        dm_broadcast_stop_flags[key] = False
        task = asyncio.create_task(run_dm_broadcast(uid, cb.message.chat.id, phone))
        dm_broadcast_tasks[key] = task
        _, _, delay_seconds, usernames, _ = get_dm_broadcast_settings(uid)
        await cb.message.answer(
            f"▶️ Рассылка в ЛС запущена с аккаунта <b>{phone}</b>\n"
            f"Получателей: <b>{len(usernames)}</b>\n"
            f"Интервал: <b>{dm_broadcast_delay_label(delay_seconds)}</b>"
        )

    elif data.startswith("dmpreview:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "👁 Предпросмотр рассылки")
            return
        phone = data.split(":", 1)[1]
        try:
            await send_dm_broadcast_preview(uid, cb.message.chat.id, phone)
        except Exception as e:
            await cb.message.answer(f"❌ Не удалось отправить предпросмотр: <b>{html.escape(str(e))}</b>")

    elif data.startswith("dmstop:"):
        phone = data.split(":", 1)[1]
        key = _task_key(uid, phone)
        dm_broadcast_stop_flags[key] = True
        task = dm_broadcast_tasks.get(key)
        if task and not task.done():
            task.cancel()
            await cb.message.answer(f"🛑 Остановка рассылки в ЛС запрошена для <b>{phone}</b>")
        else:
            await cb.message.answer(f"ℹ️ Активной рассылки в ЛС для <b>{phone}</b> нет")

    elif data == "br:edit_text":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_broadcast_text.add(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        pending_broadcast_schedule.discard(uid)
        pending_broadcast_schedule_account.pop(uid, None)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "br_text",
            "✏️ Отправь новый текст для рассылки.\n\n"
            "Можно использовать HTML-разметку: <code>&lt;b&gt;жирный&lt;/b&gt;</code>, "
            "<code>&lt;i&gt;курсив&lt;/i&gt;</code>, <code>&lt;a href=\"...\"&gt;ссылка&lt;/a&gt;</code>.\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data == "br:edit_image":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_broadcast_image.add(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_delay.discard(uid)
        pending_broadcast_schedule.discard(uid)
        pending_broadcast_schedule_account.pop(uid, None)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "br_image",
            "🖼 Отправь картинку для рассылки одним фото.\n\nДля отмены напиши <code>отмена</code>.",
        )

    elif data == "br:edit_delay":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        pending_broadcast_delay.add(uid)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_schedule.discard(uid)
        pending_broadcast_schedule_account.pop(uid, None)
        pending_dm_username_file.discard(uid)
        pending_dm_broadcast_text.discard(uid)
        pending_dm_broadcast_image.discard(uid)
        pending_dm_broadcast_delay.discard(uid)
        _, _, delay_seconds = get_broadcast_settings(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "br_delay",
            "⏱ Отправь задержку между сообщениями в минутах.\n"
            f"Сейчас стоит: <b>{broadcast_delay_label(delay_seconds)}</b>\n"
            f"Допустимый диапазон: <b>{MIN_BROADCAST_DELAY_MINUTES}-{MAX_BROADCAST_DELAY_MINUTES}</b> мин.\n\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data == "br:start":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "br_start",
            "▶️ <b>Запуск рассылки</b>\n\nВыбери аккаунт для рассылки:",
            reply_markup=accounts_kb(uid, "bracc"),
        )

    elif data == "br:schedule":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "🗓 Отложенная рассылка")
            return
        text_value, image_path, _ = get_broadcast_settings(uid)
        if not text_value and not (image_path and os.path.exists(image_path)):
            await cb.message.answer("❌ Сначала задай текст или картинку для рассылки.")
            return
        pending_broadcast_schedule.add(uid)
        pending_broadcast_schedule_account.pop(uid, None)
        pending_broadcast_text.discard(uid)
        pending_broadcast_image.discard(uid)
        pending_broadcast_delay.discard(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "br_schedule",
            "🗓 Через сколько минут запустить рассылку?\n\n"
            "Можно указать точное время: <code>60</code>\n"
            "Или окно: <code>30-90</code> — бот один раз выберет случайный момент внутри окна и сразу покажет точное время запуска.\n\n"
            "Для отмены напиши <code>отмена</code>.",
        )

    elif data == "br:audience":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "🎯 Проверка охвата")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "br_audience",
            "🎯 <b>Проверка охвата</b>\n\nВыбери аккаунт для расчёта охвата:",
            reply_markup=accounts_kb(uid, "braudience"),
        )

    elif data == "br:history":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📈 История рассылок")
            return
        await send_panel_photo(cb.message.chat.id, "br_history", broadcast_history_text(uid))

    elif data == "br:preview":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "👁 Предпросмотр рассылки")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "br_preview",
            "👁 <b>Предпросмотр рассылки</b>\n\nВыбери аккаунт — макет придёт в его Избранное:",
            reply_markup=accounts_kb(uid, "brpreview"),
        )

    elif data == "br:stop":
        await send_panel_photo(
            cb.message.chat.id,
            "br_stop",
            "⛔ <b>Остановка рассылки</b>\n\nВыбери аккаунт для остановки:",
            reply_markup=accounts_kb(uid, "brstop"),
        )

    elif data.startswith("bracc:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "📣 Рассылка")
            return
        phone = data.split(":", 1)[1]
        key = f"{uid}:{phone}"
        task = broadcast_tasks.get(key)
        if task and not task.done():
            await cb.message.answer("⚠️ Рассылка уже выполняется на этом аккаунте.")
            return
        dm_task = dm_broadcast_tasks.get(key)
        if dm_task and not dm_task.done():
            await cb.message.answer("⚠️ На этом аккаунте уже выполняется рассылка в личные сообщения.")
            return
        broadcast_stop_flags[key] = False
        task = asyncio.create_task(run_broadcast(uid, cb.message.chat.id, phone))
        broadcast_tasks[key] = task
        await cb.message.answer(f"▶️ Рассылка запущена для <b>{phone}</b>")

    elif data.startswith("brschedule:"):
        if not sub_active(uid) and not is_admin(uid):
            pending_broadcast_schedule_account.pop(uid, None)
            await cb.message.answer("❌ Подписка больше не активна.")
            return
        delay_seconds = pending_broadcast_schedule_account.pop(uid, None)
        if delay_seconds is None:
            await cb.message.answer("❌ Время запуска потеряно. Настрой отложенный запуск заново.")
            return
        phone = data.split(":", 1)[1]
        key = _task_key(uid, phone)
        task = broadcast_tasks.get(key)
        if task and not task.done():
            await cb.message.answer("⚠️ Для этого аккаунта уже есть активная или отложенная рассылка.")
            return
        dm_task = dm_broadcast_tasks.get(key)
        if dm_task and not dm_task.done():
            await cb.message.answer("⚠️ На этом аккаунте уже выполняется рассылка в личные сообщения.")
            return
        run_at = now_ts() + int(delay_seconds)
        schedule_id = create_scheduled_broadcast(uid, cb.message.chat.id, phone, run_at)
        start_scheduled_broadcast_task(schedule_id, uid, cb.message.chat.id, phone, run_at)
        await cb.message.answer(
            f"✅ Рассылка для <b>{phone}</b> запланирована.\n"
            f"Точное время запуска: <b>{fmt_ts(run_at)}</b>.\n"
            "Остановить её можно обычной кнопкой «⛔ Остановить»."
        )

    elif data.startswith("brpreview:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "👁 Предпросмотр рассылки")
            return
        phone = data.split(":", 1)[1]
        try:
            await send_broadcast_preview(uid, cb.message.chat.id, phone)
        except Exception as e:
            await cb.message.answer(f"❌ Не удалось отправить предпросмотр: <b>{html.escape(str(e))}</b>")

    elif data.startswith("braudience:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "🎯 Проверка охвата")
            return
        phone = data.split(":", 1)[1]
        wait_message = await cb.message.answer("🎯 Считаю группы и примерное время...")
        try:
            await wait_message.edit_text(await broadcast_audience_text(uid, phone))
        except Exception as e:
            await wait_message.edit_text(f"❌ Не удалось проверить охват: <b>{html.escape(str(e))}</b>")

    elif data.startswith("brstop:"):
        phone = data.split(":", 1)[1]
        key = f"{uid}:{phone}"
        broadcast_stop_flags[key] = True
        task = broadcast_tasks.get(key)
        if task and not task.done():
            await mark_broadcast_stopped(uid, phone)
            task.cancel()
            await cb.message.answer(f"🛑 Остановка запрошена для <b>{phone}</b>")
        else:
            await cb.message.answer(f"ℹ️ Активной рассылки для <b>{phone}</b> нет")

    elif data == "ui:trial":
        if trial_used(uid):
            plans = get_plans()
            best_months = max(plans)
            await send_panel_photo(
                cb.message.chat.id,
                "trial",
                "⌛ <b>Пробный период уже использован</b>\n\n"
                f"Подписка — от <b>${fmt_price(min_plan_usd())}/мес</b>, "
                f"{months_word(best_months)} всего <b>${fmt_price(plans[best_months]['usd'])}</b>.\n"
                "Плюс ежедневный бонус часов и бонусные дни за друзей.",
                reply_markup=trial_or_buy_kb(uid),
            )
        else:
            exp = grant_trial(uid)
            await send_panel_photo(
                cb.message.chat.id,
                "trial",
                "🎁 <b>Пробный доступ активирован!</b>\n\n"
                f"Он действует до: <b>{fmt_ts(exp)}</b>\n\n"
                "С чего начать:\n"
                "1. Добавь аккаунт\n"
                "2. Отправь ссылки на чаты — бот вступит сам\n"
                "3. Загляни в «📣 Рассылка»\n\n"
                "💡 Каждый день забирай бонус в меню — он добавляет часы к доступу.",
                reply_markup=trial_activated_kb(uid),
            )
            try:
                await notify_referral_milestones(referral_of(uid), uid)
            except Exception:
                pass

    elif data == "ui:my_sub":
        exp = sub_expire(uid)
        left = exp - now_ts()
        if left <= 0 and not is_admin(uid):
            text = (
                "👤 <b>Моя подписка</b>\n\n"
                f"Статус: <b>{subscription_status_text(uid)}</b>\n\n"
                "Подключи доступ, чтобы вернуть вход в чаты, рассылки и статистику."
            )
            await send_panel_photo(cb.message.chat.id, "my_sub", text, reply_markup=trial_or_buy_kb(uid))
        else:
            until_line = (
                f"Действует до: <b>{fmt_ts(exp)}</b>\n" if left > 0 else "Срок: <b>без ограничений</b>\n"
            )
            text = (
                "👤 <b>Моя подписка</b>\n\n"
                f"Статус: <b>{subscription_status_text(uid)}</b>\n"
                f"{until_line}\n"
                "💡 Продление добавляет дни к текущему сроку.\n"
                "🎁 Ежедневный бонус добавляет часы к подписке."
            )
            promo_line = promo_summary_line(uid)
            if promo_line:
                text += "\n" + promo_line
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="💳 Продлить подписку", callback_data="ui:buy")],
                    [InlineKeyboardButton(text="🎁 Бонус дня", callback_data="ui:bonus"),
                     InlineKeyboardButton(text="🎰 Колесо", callback_data="ui:wheel")],
                    [InlineKeyboardButton(text="⬅️ В меню", callback_data="ui:home")],
                ]
            )
            await send_panel_photo(cb.message.chat.id, "my_sub", text, reply_markup=kb)

    elif data == "ui:bonus":
        await handle_daily_bonus_claim(cb.message.chat.id, uid)

    elif data == "ui:profile":
        await send_profile_panel(cb.message.chat.id, uid)

    elif data == "ui:wheel":
        await send_wheel_panel(cb.message.chat.id, uid)

    elif data == "wheel:spin":
        await handle_wheel_spin(cb, uid)

    elif data == "ui:admin_overview":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        await send_panel_photo(cb.message.chat.id, "overview", admin_overview_text())

    elif data == "ui:referral":
        await send_referral_panel(cb.message.chat.id, uid)

    elif data == "ref:withdraw":
        if uid in ref_withdraw_in_progress:
            await cb.message.answer("⏳ Вывод уже создаётся. Подожди несколько секунд.")
            return

        summary = get_referral_summary(uid)
        balance_usd = round(float(summary["balance_usd"]), 2)
        if balance_usd < MIN_REF_WITHDRAW_USD:
            await cb.message.answer(
                "❌ Недостаточно средств для вывода.\n"
                f"Сейчас доступно: <b>${fmt_usd(balance_usd)}</b>\n"
                f"Минимум: <b>${fmt_usd(MIN_REF_WITHDRAW_USD)}</b>"
            )
            return

        ref_withdraw_in_progress.add(uid)
        try:
            check = await crypto_create_check(REF_WITHDRAW_ASSET, balance_usd, uid)
            check_id = int(check.get("check_id") or 0)
            check_url = check.get("bot_check_url") or ""
            if not check_url:
                raise RuntimeError("Crypto Pay не вернул ссылку на чек")

            with db() as c:
                current = c.execute(
                    "SELECT COALESCE(ref_balance_usd, 0) AS balance_usd FROM users WHERE user_id=?",
                    (uid,),
                ).fetchone()
                current_balance = float(current["balance_usd"]) if current else 0.0
                if current_balance + 1e-9 < balance_usd:
                    raise RuntimeError("Баланс изменился. Открой реферальный раздел и попробуй снова.")

                c.execute(
                    """
                    UPDATE users
                    SET
                        ref_balance_usd = COALESCE(ref_balance_usd, 0) - ?,
                        ref_withdrawn_usd = COALESCE(ref_withdrawn_usd, 0) + ?
                    WHERE user_id=?
                    """,
                    (balance_usd, balance_usd, uid),
                )
                c.execute(
                    """
                    INSERT INTO ref_withdrawals (user_id, amount_usd, asset, amount_asset, check_id, check_url, status, created_ts)
                    VALUES (?,?,?,?,?,?,?,?)
                    """,
                    (
                        uid,
                        balance_usd,
                        REF_WITHDRAW_ASSET,
                        f"{balance_usd:.2f}",
                        check_id,
                        check_url,
                        "created",
                        now_ts(),
                    ),
                )

            kb = InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="💸 Открыть чек в CryptoBot", url=check_url)]]
            )
            await cb.message.answer(
                "✅ Вывод создан.\n"
                f"Сумма: <b>{balance_usd:.2f} {REF_WITHDRAW_ASSET}</b>\n"
                "Нажми кнопку ниже и активируй чек в @CryptoBot.",
                reply_markup=kb,
            )
        except Exception as e:
            await cb.message.answer(
                "❌ Не удалось создать вывод в CryptoBot.\n"
                f"Ошибка: <b>{e}</b>\n\n"
                "Проверь баланс приложения в Crypto Pay и попробуй ещё раз."
            )
        finally:
            ref_withdraw_in_progress.discard(uid)

    elif data == "ui:grant_sub":
        if not is_admin(uid):
            await cb.message.answer("⛔ Только для админов")
        else:
            pending_admin_sub_action[uid] = {"action": "grant", "step": "target"}
            await send_panel_photo(
                cb.message.chat.id,
                "admin_grant",
                "📄 Пришли <code>@username</code> или <code>ID</code> пользователя, которому нужно выдать подписку.\n\n"
                "Для отмены напиши: <code>отмена</code>",
            )

    elif data == "ui:revoke_sub":
        if not is_admin(uid):
            await cb.message.answer("⛔ Только для админов")
        else:
            pending_admin_sub_action[uid] = {"action": "revoke", "step": "target"}
            await send_panel_photo(
                cb.message.chat.id,
                "admin_revoke",
                "🧾 Пришли <code>@username</code> или <code>ID</code> пользователя, у которого нужно забрать подписку.\n\n"
                "Для отмены напиши: <code>отмена</code>",
            )

    elif data == "ui:user_broadcast":
        if not is_admin(uid):
            await cb.message.answer("⛔ Только для админов")
            return
        task = admin_user_broadcast_tasks.get(uid)
        if task and not task.done():
            await cb.message.answer("⚠️ Рассылка по пользователям уже выполняется.")
            return
        pending_admin_broadcast_text.add(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "admin_broadcast",
            "📨 Отправь текст для рассылки пользователям, которые нажимали <code>/start</code>.\n\n"
            "Для отмены напиши: <code>отмена</code>",
        )

    elif data == "ui:admin_prices":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "prices",
            admin_prices_text(),
            reply_markup=admin_prices_kb(),
        )

    elif data.startswith("admin:price:"):
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        try:
            months = int(data.split(":", 2)[2])
        except ValueError:
            months = 0
        if months not in get_plans():
            await cb.message.answer("❌ Неизвестный тариф")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "price_edit",
            admin_plan_text(months),
            reply_markup=admin_plan_kb(months),
        )

    elif data.startswith("admin:pricedit:"):
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        parts = data.split(":")
        if len(parts) != 4 or parts[3] not in {"usd", "old"}:
            await cb.message.answer("❌ Неизвестное действие")
            return
        try:
            months = int(parts[2])
        except ValueError:
            months = 0
        plans = get_plans()
        if months not in plans:
            await cb.message.answer("❌ Неизвестный тариф")
            return
        field = parts[3]
        pending_admin_price[uid] = {"months": months, "field": field}
        if field == "usd":
            await send_panel_photo(
                cb.message.chat.id,
                "price_edit",
                f"💵 Пришли новую цену тарифа «{months_word(months)}» в долларах.\n"
                f"Сейчас: <b>${fmt_price(plans[months]['usd'])}</b>\n\n"
                "Можно с копейками: <code>9</code> или <code>9.99</code>.\n"
                "Для отмены напиши <code>отмена</code>.",
            )
        else:
            await send_panel_photo(
                cb.message.chat.id,
                "price_edit",
                f"🏷 Пришли старую (зачёркнутую) цену тарифа «{months_word(months)}» в долларах.\n"
                f"Текущая цена: <b>${fmt_price(plans[months]['usd'])}</b> — старая цена должна быть больше неё.\n\n"
                "Напиши <code>0</code>, чтобы убрать скидку.\n"
                "Для отмены напиши <code>отмена</code>.",
            )

    elif data.startswith("admin:pricedel:"):
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        try:
            months = int(data.split(":", 2)[2])
        except ValueError:
            months = 0
        if months not in get_plans():
            await cb.message.answer("❌ Неизвестный тариф")
            return
        pending_admin_price.pop(uid, None)
        try:
            set_plan_price(months, clear_discount=True)
        except ValueError as e:
            await cb.message.answer(admin_price_error_text(str(e), months))
            return
        await send_panel_photo(
            cb.message.chat.id,
            "price_edit",
            f"✅ Скидка на тариф «{months_word(months)}» убрана.\n\n" + admin_plan_text(months),
            reply_markup=admin_plan_kb(months),
        )

    elif data.startswith("admin:pricereset:"):
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        try:
            months = int(data.split(":", 2)[2])
        except ValueError:
            months = 0
        if months not in get_plans():
            await cb.message.answer("❌ Неизвестный тариф")
            return
        pending_admin_price.pop(uid, None)
        reset_plan_prices(months)
        await send_panel_photo(
            cb.message.chat.id,
            "price_edit",
            f"♻️ Тариф «{months_word(months)}» сброшен к стандартной цене.\n\n" + admin_plan_text(months),
            reply_markup=admin_plan_kb(months),
        )

    elif data == "admin:prices:reset":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        await cb.message.answer(
            "♻️ Сбросить все цены к стандартным?",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="✅ Да, сбросить", callback_data="admin:prices:reset_yes")],
                    [InlineKeyboardButton(text="⬅️ Отмена", callback_data="ui:admin_prices")],
                ]
            ),
        )

    elif data == "admin:prices:reset_yes":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
            return
        pending_admin_price.pop(uid, None)
        reset_plan_prices()
        await send_panel_photo(
            cb.message.chat.id,
            "prices",
            "♻️ Все цены сброшены к стандартным.\n\n" + admin_prices_text(),
            reply_markup=admin_prices_kb(),
        )

    elif data == "ui:admin":
        if not is_admin(uid):
            await cb.message.answer("⛔ Нет доступа")
        else:
            await send_panel_photo(
                cb.message.chat.id,
                "admin_help",
                "🛠 <b>Админ-панель</b>\n"
                "Команды:\n"
                "• <code>/grant_sub USER_ID DAYS</code>\n"
                "• <code>/revoke_sub USER_ID</code>\n"
                "• <code>/add_admin USER_ID</code>\n"
                "• Кнопка <b>«📨 Рассылка пользователям»</b> — отправить текст по базе пользователей\n"
                "• Кнопка <b>«💰 Цены и тарифы»</b> — менять цены и скидки тарифов",
            )

    elif data == "ui:api":
        if not is_admin(uid):
            await cb.message.answer("⛔ Настройка общего API доступна только администратору.")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "api",
            "Отправь в чат:\n"
            "<code>API_ID API_HASH</code>\n\n"
            "Пример:\n"
            "<code>123456 0123456789abcdef0123456789abcdef</code>",
        )

    elif data == "ui:start_sub":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "start_join",
            "🚀 <b>Запуск входа в чаты</b>\n\nВыбери аккаунт:",
            reply_markup=accounts_kb(uid, "sub"),
        )

    elif data == "ui:add_folders":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "folders",
            "📁 <b>ADD-папки</b>\n\nВыбери аккаунт для ADD-папок:",
            reply_markup=accounts_kb(uid, "folderacc"),
        )

    elif data == "ui:resume_sub":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "resume",
            "▶️ <b>Продолжение задач</b>\n\nВыбери аккаунт для продолжения:",
            reply_markup=accounts_kb(uid, "resume"),
        )

    elif data == "ui:clear":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "clear",
            "🗑 <b>Очистка чатов</b>\n\nВыбери аккаунт:",
            reply_markup=accounts_kb(uid, "clear"),
        )

    elif data == "ui:logs":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        await send_panel_photo(
            cb.message.chat.id,
            "logs",
            "📄 <b>Логи аккаунта</b>\n\nВыбери аккаунт для выгрузки лога:",
            reply_markup=accounts_kb(uid, "log"),
        )

    elif data == "ui:account_health":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "🩺 Проверка аккаунтов")
            return
        wait_message = await send_panel_photo(
            cb.message.chat.id, "health", "🩺 Проверяю сессии и доступные группы..."
        )
        try:
            result_text = await account_health_text(uid)
            if wait_message is not None and len(result_text) <= 1024:
                await wait_message.edit_caption(caption=result_text)
            elif wait_message is not None:
                await bot.send_message(cb.message.chat.id, result_text)
                await wait_message.edit_caption(
                    caption="🩺 Проверка завершена — подробный отчёт в сообщении ниже."
                )
        except Exception as e:
            failure = f"❌ Не удалось выполнить проверку: <b>{html.escape(str(e))}</b>"
            if wait_message is not None:
                await wait_message.edit_caption(caption=failure)

    elif data == "ui:del_acc":
        await send_panel_photo(
            cb.message.chat.id,
            "delete_account",
            "🗑 <b>Удаление аккаунта</b>\n\nВыбери аккаунт для удаления:",
            reply_markup=accounts_kb(uid, "del"),
        )

    elif data == "ui:prune_old":
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        deleted, checked = await prune_missing_session_accounts(uid)
        await send_panel_photo(
            cb.message.chat.id,
            "prune",
            "🧹 Проверка завершена.\n"
            f"Аккаунтов проверено: <b>{checked}</b>\n"
            f"Удалено без файла сессии: <b>{deleted}</b>\n\n"
            "Рабочие сессии и аккаунты других клиентов не затронуты.",
        )

    elif data == "ui:stop":
        await send_panel_photo(
            cb.message.chat.id,
            "stop",
            "⛔ <b>Остановка задач</b>\n\nВыбери аккаунт:",
            reply_markup=accounts_kb(uid, "stop"),
        )

    elif data.startswith("del:"):
        phone = data.split(":", 1)[1]
        ok = delete_account(uid, phone)
        if ok:
            await cb.message.answer(f"✅ Аккаунт <b>{phone}</b> удалён")
        else:
            await cb.message.answer("❌ Не удалось удалить аккаунт")

    elif data.startswith("stop:"):
        phone = data.split(":", 1)[1]
        stop_flags.setdefault(uid, {})[phone] = True
        if uid in progress and phone in progress[uid]:
            progress[uid][phone]["status"] = "stopped"
            progress[uid][phone]["activity"] = "остановлено"
            progress[uid][phone]["sleep_until"] = 0
        state = get_subscription_state(uid, phone)
        if state:
            state["status"] = "stopped"
            state["retry_after_ts"] = 0
            save_subscription_state(uid, phone, state)
        await refresh_stats_box(uid)
        await cb.message.answer(f"🛑 Задача для аккаунта <b>{phone}</b> остановлена")

    elif data.startswith("sub:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        pending_sub[uid] = phone
        stop_flags.setdefault(uid, {})[phone] = False
        await cb.message.answer(
            "Отправь ссылки t.me списком или пришли <code>.txt</code>/<code>.csv</code> файл со ссылками."
        )

    elif data.startswith("folderacc:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        await cb.message.answer(
            f"📁 Начинаю собирать уже вступленные чаты аккаунта <b>{phone}</b> в ADD-папки по {ADD_FOLDER_BATCH_SIZE}."
        )
        await build_add_folders(uid, cb.message.chat.id, phone)

    elif data.startswith("resume:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        state = get_subscription_state(uid, phone)
        if not state:
            await cb.message.answer("❌ Для этого аккаунта нет сохранённой задачи")
            return
        if state.get("status") == "finished":
            await cb.message.answer("ℹ️ Подписка уже завершена для этого аккаунта")
            return
        retry_after_ts = int(state.get("retry_after_ts", 0) or 0)
        if retry_after_ts > now_ts():
            await cb.message.answer(
                "⏳ Telegram ещё держит антифлуд-паузу.\n"
                f"Попробуй через <b>{humanize_wait(retry_after_ts - now_ts())}</b>."
            )
            return
        key = _task_key(uid, phone)
        task = subscription_tasks.get(key)
        if task and not task.done():
            await cb.message.answer("⚠️ Подписка уже выполняется")
            return
        task = asyncio.create_task(run_subscription(uid, cb.message.chat.id, phone))
        subscription_tasks[key] = task
        await cb.message.answer(f"▶️ Продолжаю подписку для <b>{phone}</b>")

    elif data.startswith("clear:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        confirm_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="🗑 Да, очистить", callback_data=f"clearconfirm:{phone}")],
                [InlineKeyboardButton(text="Отмена", callback_data="ui:home")],
            ]
        )
        await cb.message.answer(
            f"⚠️ Удалить <b>все диалоги и выйти из чатов</b> аккаунта <b>{phone}</b>?\n"
            "Это действие нельзя отменить.",
            reply_markup=confirm_kb,
        )

    elif data.startswith("clearconfirm:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        client = await get_client(uid, phone)
        dialogs = await client.get_dialogs()
        deleted = 0
        for d in dialogs:
            try:
                await client.delete_dialog(d.entity)
                deleted += 1
                await asyncio.sleep(0.2)
            except Exception:
                pass
        await cb.message.answer(f"✅ Удалено чатов: {deleted}")

    elif data.startswith("log:"):
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(cb.message.chat.id, uid, "Действия с аккаунтами и чатами")
            return
        phone = data.split(":", 1)[1]
        log_path = build_account_log_file(uid, phone)
        if not log_path:
            await cb.message.answer(f"📭 Логов для аккаунта <b>{phone}</b> пока нет")
            return
        await cb.message.answer_document(
            document=FSInputFile(log_path),
            caption=f"📄 Логи аккаунта <b>{phone}</b>",
        )


@dp.message(F.document)
async def document_input(msg: Message):
    uid = msg.from_user.id
    name = (msg.document.file_name or "").lower()
    is_links_file = name.endswith(".txt") or name.endswith(".csv")

    if uid in pending_dm_username_file:
        if not sub_active(uid) and not is_admin(uid):
            pending_dm_username_file.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if not is_links_file:
            await msg.answer("❌ Пришли файл <code>.txt</code> или <code>.csv</code> с юзернеймами.")
            return
        try:
            tg_file = await bot.get_file(msg.document.file_id)
            data = await bot.download_file(tg_file.file_path)
            raw = data.read() if hasattr(data, "read") else data.getvalue()
            file_text = decode_uploaded_text(raw)
            usernames = parse_dm_usernames(file_text)
        except Exception as e:
            await msg.answer(f"❌ Не удалось прочитать файл с юзернеймами: <b>{html.escape(str(e))}</b>")
            return
        if not usernames:
            await msg.answer(
                "❌ В файле не найдено корректных юзернеймов.\n"
                "Пример строки: <code>@username</code>"
            )
            return
        set_dm_broadcast_targets(uid, usernames, msg.document.file_name or name)
        pending_dm_username_file.discard(uid)
        await msg.answer(
            f"✅ Файл сохранён отдельно для твоей рассылки.\nНайдено юзернеймов: <b>{len(usernames)}</b>.",
            reply_markup=dm_broadcast_menu_kb(uid),
        )
        return

    if uid in pending_sub:
        phone = pending_sub.pop(uid)
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(msg.chat.id, uid, "🚀 Запуск входа в чаты")
            return
        if not is_links_file:
            await msg.answer("❌ Для списка чатов пришли файл <code>.txt</code> или <code>.csv</code> со ссылками.")
            return
        try:
            tg_file = await bot.get_file(msg.document.file_id)
            data = await bot.download_file(tg_file.file_path)
            raw = data.read() if hasattr(data, "read") else data.getvalue()
            file_text = decode_uploaded_text(raw)
        except Exception as e:
            await msg.answer(f"❌ Не удалось прочитать файл со ссылками: <b>{e}</b>")
            return

        targets = parse_targets(file_text)
        if not targets:
            await msg.answer("❌ В файле не найдено валидных ссылок t.me или @username.")
            return
        await start_subscription_from_targets(uid, msg.chat.id, phone, targets)
        return

    is_session = name.endswith(".session")
    is_zip = name.endswith(".zip")
    is_rar = name.endswith(".rar")
    if not (is_session or is_zip or is_rar or "tdata" in name or "session" in name):
        return

    if is_rar:
        await msg.answer(
            "❌ Формат RAR не поддерживается.\n"
            "Пришли файл <code>.session</code> или ZIP-архив с папкой <code>tdata</code>.",
            reply_markup=auth_entry_kb(),
        )
        return

    try:
        if is_session:
            await msg.answer("📥 Импортирую session, подожди немного...")
            await import_session_document(uid, msg)
            return

        if is_zip or "tdata" in name or "session" in name:
            await msg.answer("📦 Проверяю архив и импортирую аккаунт...")
            await import_zip_document(uid, msg)
            return
    except Exception as e:
        await msg.answer(
            "❌ Не удалось импортировать аккаунт.\n"
            f"Ошибка: <b>{e}</b>\n\n"
            "Можно попробовать другой файл, QR-вход или вход по номеру.",
            reply_markup=auth_entry_kb(),
        )
        return


@dp.message(F.photo)
async def broadcast_photo_input(msg: Message):
    uid = msg.from_user.id
    if uid in pending_dm_broadcast_image:
        if not sub_active(uid) and not is_admin(uid):
            pending_dm_broadcast_image.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        try:
            tg_file = await bot.get_file(msg.photo[-1].file_id)
            data = await bot.download_file(tg_file.file_path)
            raw = data.read() if hasattr(data, "read") else data.getvalue()
            path = os.path.join(DATA_DIR, f"dm_broadcast_{uid}_{now_ts()}.jpg")
            with open(path, "wb") as f:
                f.write(raw)
            set_dm_broadcast_image(uid, path)
            await msg.answer("✅ Картинка для рассылки в ЛС сохранена.", reply_markup=dm_broadcast_menu_kb(uid))
        except Exception as e:
            await msg.answer(f"❌ Не удалось сохранить картинку: <b>{html.escape(str(e))}</b>")
        finally:
            pending_dm_broadcast_image.discard(uid)
        return
    if uid not in pending_broadcast_image:
        return
    if not sub_active(uid) and not is_admin(uid):
        pending_broadcast_image.discard(uid)
        await send_paywall(msg.chat.id, uid, "📣 Рассылка")
        return
    try:
        tg_file = await bot.get_file(msg.photo[-1].file_id)
        data = await bot.download_file(tg_file.file_path)
        raw = data.read() if hasattr(data, "read") else data.getvalue()
        path = os.path.join(DATA_DIR, f"broadcast_{uid}_{now_ts()}.jpg")
        with open(path, "wb") as f:
            f.write(raw)
        set_broadcast_image(uid, path)
        await msg.answer("✅ Картинка рассылки сохранена.")
    except Exception as e:
        await msg.answer(f"❌ Не удалось сохранить картинку: <b>{e}</b>")
    finally:
        pending_broadcast_image.discard(uid)


@dp.message(F.text)
async def fallback(msg: Message):
    global API_ID, API_HASH

    uid = msg.from_user.id
    text = msg.text.strip()
    save_user_profile(msg.from_user)

    normalized_text = normalize_button_text(text)
    if "статист" in normalized_text or "statistics" in normalized_text:
        await send_stats_panel(uid, msg.chat.id)
        return

    if uid in pending_dm_username_file:
        if not sub_active(uid) and not is_admin(uid):
            pending_dm_username_file.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_dm_username_file.discard(uid)
            await msg.answer("✅ Загрузка списка юзернеймов отменена.")
            return
        pasted_usernames = parse_dm_usernames(text)
        if pasted_usernames:
            set_dm_broadcast_targets(uid, pasted_usernames, "сообщение в чате")
            pending_dm_username_file.discard(uid)
            await msg.answer(
                f"✅ Юзернеймы сохранены.\nНайдено получателей: <b>{len(pasted_usernames)}</b>.",
                reply_markup=dm_broadcast_menu_kb(uid),
            )
            return
        await msg.answer(
            "📄 Пришли файл <code>.txt</code> или <code>.csv</code> с юзернеймами — "
            "или просто отправь список юзернеймов текстом (например <code>@username</code>).\n"
            "Для отмены напиши <code>отмена</code>."
        )
        return

    if uid in pending_dm_broadcast_image:
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_dm_broadcast_image.discard(uid)
            await msg.answer("✅ Изменение картинки отменено.")
        else:
            await msg.answer("🖼 Сейчас ожидаю фотографию. Для отмены напиши <code>отмена</code>.")
        return

    if uid in pending_promo_code:
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_promo_code.discard(uid)
            await send_buy_panel(msg.chat.id, uid, "✅ Ввод промокода отменён.")
            return
        promo, error = select_promo(uid, text)
        if promo:
            pending_promo_code.discard(uid)
            await send_panel_photo(
                msg.chat.id,
                "promo",
                f"✅ Промокод <code>{html.escape(promo['code'])}</code> применён!\n"
                f"Скидка <b>−{int(promo['percent'])}%</b> на любой тариф.\n"
                f"Действует до: <b>{fmt_ts(int(promo['expires_ts']))}</b>\n\n"
                "Цены со скидкой уже показаны в разделе подписки.",
                reply_markup=buy_plan_kb(uid),
            )
            return
        await send_panel_photo(
            msg.chat.id,
            "promo",
            promo_error_text(error) + "\n\nПришли другой промокод или напиши <code>отмена</code>.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="⬅️ К тарифам", callback_data="ui:buy")]]
            ),
        )
        return

    admin_price_state = pending_admin_price.get(uid)
    if admin_price_state:
        if not is_admin(uid):
            pending_admin_price.pop(uid, None)
            await msg.answer("⛔ Только для админов")
            return
        if text.lower() in {"отмена", "/cancel"}:
            pending_admin_price.pop(uid, None)
            await msg.answer("✅ Изменение цены отменено.")
            return
        value = parse_price_input(text)
        if value is None:
            await msg.answer(
                "❌ Нужно число в долларах, например: <code>9</code> или <code>9.99</code>.\n"
                "Для отмены напиши <code>отмена</code>."
            )
            return
        months = int(admin_price_state["months"])
        field = admin_price_state.get("field")
        plans = get_plans()
        if months not in plans:
            pending_admin_price.pop(uid, None)
            await msg.answer("❌ Тариф больше не существует.")
            return
        before_plan = plans[months]
        try:
            if field == "usd":
                updated = set_plan_price(months, usd=value)
                note = (
                    f"✅ Новая цена тарифа «{months_word(months)}»: "
                    f"<b>${fmt_price(updated['usd'])}</b> (было ${fmt_price(before_plan['usd'])})"
                )
                if "old_usd" in before_plan and "old_usd" not in updated:
                    note += "\n⚠️ Скидка убрана: новая цена выше старой зачёркнутой цены."
            else:
                if value <= 0:
                    updated = set_plan_price(months, clear_discount=True)
                    note = f"✅ Скидка на тариф «{months_word(months)}» убрана."
                else:
                    updated = set_plan_price(months, old_usd=value)
                    note = (
                        f"✅ Старая цена тарифа «{months_word(months)}»: "
                        f"<b>${fmt_price(updated.get('old_usd') or 0)}</b> — "
                        f"скидка <b>−{plan_saving_percent(updated)}%</b>"
                    )
        except ValueError as e:
            await msg.answer(admin_price_error_text(str(e), months))
            return
        pending_admin_price.pop(uid, None)
        await send_panel_photo(
            msg.chat.id,
            "billing",
            note + "\n\n" + admin_plan_text(months),
            reply_markup=admin_plan_kb(months),
        )
        return

    admin_sub_state = pending_admin_sub_action.get(uid)
    if admin_sub_state:
        if not is_admin(uid):
            pending_admin_sub_action.pop(uid, None)
            await msg.answer("⛔ Только для админов")
            return

        if text.lower() in {"отмена", "/cancel"}:
            pending_admin_sub_action.pop(uid, None)
            await msg.answer("✅ Действие с подпиской отменено.")
            return

        if admin_sub_state.get("step") == "target":
            try:
                target_uid, target_label = await resolve_admin_target_user(text)
            except Exception as e:
                await msg.answer(
                    f"❌ {e}\n\n"
                    "Пришли <code>@username</code> или <code>ID</code>, либо напиши <code>отмена</code>."
                )
                return

            action = admin_sub_state.get("action")
            if action == "grant":
                pending_admin_sub_action[uid] = {
                    "action": "grant",
                    "step": "days",
                    "target_uid": target_uid,
                    "target_label": target_label,
                }
                await msg.answer(
                    f"👤 Пользователь найден: <b>{target_label}</b>\n"
                    "Теперь пришли, на сколько дней выдать подписку."
                )
                return

            revoke_subscription(target_uid)
            pending_admin_sub_action.pop(uid, None)
            await msg.answer(f"✅ Подписка забрана у пользователя <b>{target_label}</b>.")
            try:
                await bot.send_message(target_uid, "⚠️ Администратор отключил вашу подписку.")
            except Exception:
                pass
            return

        if admin_sub_state.get("step") == "days":
            if not text.isdigit():
                await msg.answer("❌ Пришли количество дней числом, например: <code>30</code>.")
                return
            days = int(text)
            if days <= 0 or days > 3650:
                await msg.answer("❌ Количество дней должно быть от <b>1</b> до <b>3650</b>.")
                return

            target_uid = int(admin_sub_state["target_uid"])
            target_label = admin_sub_state["target_label"]
            new_exp = grant_subscription_days(target_uid, days)
            pending_admin_sub_action.pop(uid, None)
            await msg.answer(
                f"✅ Подписка выдана пользователю <b>{target_label}</b>\n"
                f"Срок: <b>{days}</b> дн.\n"
                f"Активна до: <b>{fmt_ts(new_exp)}</b>"
            )
            try:
                await bot.send_message(
                    target_uid,
                    f"✅ Администратор выдал подписку до <b>{fmt_ts(new_exp)}</b>"
                )
            except Exception:
                pass
            return

    if uid in pending_admin_broadcast_text:
        if not is_admin(uid):
            pending_admin_broadcast_text.discard(uid)
            await msg.answer("⛔ Только для админов")
            return
        if text.lower() in {"отмена", "/cancel"}:
            pending_admin_broadcast_text.discard(uid)
            await msg.answer("✅ Рассылка по пользователям отменена.")
            return
        if not text:
            await msg.answer("⚠️ Отправь непустой текст для рассылки или напиши <code>отмена</code>.")
            return
        task = admin_user_broadcast_tasks.get(uid)
        if task and not task.done():
            pending_admin_broadcast_text.discard(uid)
            await msg.answer("⚠️ Рассылка по пользователям уже выполняется.")
            return

        pending_admin_broadcast_text.discard(uid)
        admin_user_broadcast_tasks[uid] = asyncio.create_task(
            run_admin_user_broadcast(uid, msg.chat.id, text)
        )
        await msg.answer("▶️ Запускаю рассылку по пользователям. После завершения пришлю отчёт.")
        return

    if uid in pending_dm_broadcast_delay:
        if not sub_active(uid) and not is_admin(uid):
            pending_dm_broadcast_delay.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_dm_broadcast_delay.discard(uid)
            await msg.answer("✅ Настройка интервала отменена.")
            return
        if not text.isdigit():
            await msg.answer(
                f"❌ Отправь интервал числом от <b>{MIN_DM_BROADCAST_DELAY}</b> до <b>{MAX_DM_BROADCAST_DELAY}</b> секунд."
            )
            return
        delay_seconds = int(text)
        if delay_seconds < MIN_DM_BROADCAST_DELAY or delay_seconds > MAX_DM_BROADCAST_DELAY:
            await msg.answer(
                f"❌ Интервал должен быть от <b>{MIN_DM_BROADCAST_DELAY}</b> до <b>{MAX_DM_BROADCAST_DELAY}</b> секунд."
            )
            return
        set_dm_broadcast_delay(uid, delay_seconds)
        pending_dm_broadcast_delay.discard(uid)
        await msg.answer(
            f"✅ Интервал рассылки в ЛС сохранён: <b>{dm_broadcast_delay_label(delay_seconds)}</b>.",
            reply_markup=dm_broadcast_menu_kb(uid),
        )
        return

    if uid in pending_dm_broadcast_text:
        if not sub_active(uid) and not is_admin(uid):
            pending_dm_broadcast_text.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_dm_broadcast_text.discard(uid)
            await msg.answer("✅ Изменение текста отменено.")
            return
        dm_text = msg.html_text.strip() if message_has_custom_emoji(msg) else text
        set_dm_broadcast_text(uid, dm_text)
        pending_dm_broadcast_text.discard(uid)
        await msg.answer("✅ Текст рассылки в ЛС сохранён.", reply_markup=dm_broadcast_menu_kb(uid))
        return

    if uid in pending_broadcast_schedule:
        if not sub_active(uid) and not is_admin(uid):
            pending_broadcast_schedule.discard(uid)
            await send_paywall(msg.chat.id, uid, "🗓 Отложенная рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_broadcast_schedule.discard(uid)
            pending_broadcast_schedule_account.pop(uid, None)
            await msg.answer("✅ Отложенный запуск отменён.")
            return
        try:
            minimum, maximum = parse_schedule_delay_window(text)
        except ValueError as e:
            await msg.answer(f"❌ {html.escape(str(e))}")
            return
        chosen_minutes = random.randint(minimum, maximum)
        pending_broadcast_schedule.discard(uid)
        pending_broadcast_schedule_account[uid] = chosen_minutes * 60
        choice_note = (
            f"Случайно выбрано внутри окна: <b>{chosen_minutes} мин</b>.\n"
            if minimum != maximum
            else f"Задержка до запуска: <b>{chosen_minutes} мин</b>.\n"
        )
        await msg.answer(
            f"🗓 {choice_note}Теперь выбери аккаунт для отложенной рассылки:",
            reply_markup=accounts_kb(uid, "brschedule"),
        )
        return

    if uid in pending_broadcast_delay:
        if not sub_active(uid) and not is_admin(uid):
            pending_broadcast_delay.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_broadcast_delay.discard(uid)
            await msg.answer("✅ Изменение времени рассылки отменено.", reply_markup=broadcast_menu_kb(uid))
            return
        if not text.isdigit():
            await msg.answer(
                f"❌ Отправь время в минутах числом от <b>{MIN_BROADCAST_DELAY_MINUTES}</b> до <b>{MAX_BROADCAST_DELAY_MINUTES}</b>."
            )
            return
        delay_minutes = int(text)
        if delay_minutes < MIN_BROADCAST_DELAY_MINUTES or delay_minutes > MAX_BROADCAST_DELAY_MINUTES:
            await msg.answer(
                f"❌ Время должно быть от <b>{MIN_BROADCAST_DELAY_MINUTES}</b> до <b>{MAX_BROADCAST_DELAY_MINUTES}</b> минут."
            )
            return
        delay_seconds = minutes_to_broadcast_delay(delay_minutes)
        set_broadcast_delay(uid, delay_seconds)
        pending_broadcast_delay.discard(uid)
        await msg.answer(
            f"✅ Время рассылки сохранено: <b>{broadcast_delay_label(delay_seconds)}</b>.",
            reply_markup=broadcast_menu_kb(uid),
        )
        return

    if uid in pending_broadcast_text:
        if not sub_active(uid) and not is_admin(uid):
            pending_broadcast_text.discard(uid)
            await send_paywall(msg.chat.id, uid, "📣 Рассылка")
            return
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_broadcast_text.discard(uid)
            await msg.answer("✅ Изменение текста рассылки отменено.", reply_markup=broadcast_menu_kb(uid))
            return
        broadcast_text = msg.html_text.strip() if message_has_custom_emoji(msg) else text
        set_broadcast_text(uid, broadcast_text)
        pending_broadcast_text.discard(uid)
        await msg.answer(
            "✅ Текст рассылки сохранён. HTML-разметка применится при отправке.",
            reply_markup=broadcast_menu_kb(uid),
        )
        return

    if uid in pending_proxy:
        phone = pending_proxy[uid]
        if text.lower() in {"отмена", "cancel", "/cancel"}:
            pending_proxy.pop(uid, None)
            await msg.answer("✅ Настройка прокси отменена")
            return
        try:
            canonical, _ = parse_proxy_url(text)
        except ValueError as e:
            await msg.answer(f"❌ {html.escape(str(e))}\nПроверь формат и отправь прокси ещё раз либо напиши <code>отмена</code>.")
            return
        if not set_account_proxy(uid, phone, canonical):
            pending_proxy.pop(uid, None)
            await msg.answer("❌ Аккаунт не найден")
            return
        pending_proxy.pop(uid, None)
        await disconnect_cached_client(uid, phone)
        await msg.answer(
            f"✅ Прокси сохранён отдельно для аккаунта <b>{phone}</b>.\n"
            f"Настройка: <b>{html.escape(proxy_summary(canonical))}</b>\n\n"
            "Проверить его можно через «Аккаунты» → «Прокси».",
            reply_markup=section_accounts_kb(uid),
        )
        return

    if re.match(r"^\d+\s+[0-9a-fA-F]{32}$", text):
        if not is_admin(uid):
            await msg.answer("⛔ Настройка общего Telegram API доступна только администратору.")
            return
        parts = text.split()
        API_ID = int(parts[0])
        API_HASH = parts[1]
        save_settings(API_ID, API_HASH)
        await msg.answer("✅ API сохранены")
        return

    if uid in pending_add:
        st = pending_add[uid]

        if text.lower() in {"отмена", "/cancel"}:
            await fail_pending_login(uid, st)
            await msg.answer("❌ Вход отменён")
            return

        if text.lower() in {"qr", "/qr", "войти по qr"}:
            await start_qr_login(uid, msg)
            return

        if text.lower() in {"новый код", "new code", "/resend"} and st.get("step") in {"code", "2fa"}:
            await request_login_code(uid, msg, force_resend=True)
            return

        if st.get("step") == "qr":
            await msg.answer(
                "⌛ Сейчас ожидаю сканирование QR-кода.\n"
                "Если код истёк, нажми «🔐 Войти по QR» ещё раз.",
                reply_markup=auth_qr_kb(),
            )
            return

        if st.get("step") == "login_proxy":
            if text.lower() in {"без прокси", "no proxy", "direct"}:
                st["proxy_url"] = ""
                st["step"] = "phone"
                await msg.answer(
                    "✅ Для входа выбрано прямое подключение. Теперь введи номер телефона.",
                    reply_markup=auth_entry_kb(),
                )
                return
            try:
                canonical, _ = parse_proxy_url(text)
            except ValueError as e:
                await msg.answer(
                    f"❌ {html.escape(str(e))}\nПроверь формат или напиши <code>без прокси</code>."
                )
                return
            await msg.answer("🔎 Проверяю подключение к Telegram через этот прокси...")
            try:
                await verify_login_proxy(uid, canonical)
            except Exception as e:
                await msg.answer(
                    "❌ Прокси не смог подключиться к Telegram. Он не будет сохранён.\n"
                    f"Ошибка: <b>{html.escape(str(e))}</b>\n\n"
                    "Пришли другой прокси или напиши <code>без прокси</code>."
                )
                return
            st["proxy_url"] = canonical
            st["step"] = "phone"
            await msg.answer(
                "✅ Прокси сохранён для авторизации и будет закреплён за аккаунтом после входа.\n"
                f"Прокси: <b>{html.escape(proxy_summary(canonical))}</b>\n\n"
                "Теперь введи номер телефона.",
                reply_markup=auth_entry_kb(),
            )
            return

        if st.get("step") == "phone":
            phone = normalize_phone(text)
            if not phone:
                await msg.answer(
                    "❌ Неверный формат телефона.\n"
                    "Отправь номер в обычном виде, нажми «🔐 Войти по QR»,\n"
                    "или пришли файл <code>.session</code> / ZIP с <code>tdata</code>.",
                    reply_markup=auth_entry_kb(),
                )
                return

            safety_pause = login_code_request_pause(phone)
            if safety_pause > 0:
                log_event(
                    uid,
                    phone,
                    "AUTH_CODE_PAUSED",
                    f"Локальная защита от частых запросов: {safety_pause}s",
                )
                await msg.answer(
                    "⏳ Telegram принял несколько запросов подряд, но перестал создавать новые сообщения с кодом.\n"
                    "Чтобы не продлевать это ограничение, новый запрос сейчас не отправлен.\n\n"
                    f"Повтори ввод номера через: <b>{humanize_wait(safety_pause)}</b>.\n"
                    "Не нажимай запрос повторно раньше этого времени. Если аккаунт уже открыт на телефоне, "
                    "можно войти через QR.",
                    reply_markup=auth_entry_kb(),
                )
                return

            if not API_ID or not API_HASH:
                await msg.answer("❌ Сначала укажи API_ID и API_HASH через кнопку ⚙️ API")
                return

            old_client = st.get("client")
            if old_client:
                try:
                    await old_client.disconnect()
                except Exception:
                    pass

            session_path = os.path.join(ACCOUNTS_DIR, f"{uid}_{phone}")
            login_proxy_url = str(st.get("proxy_url", "") or "")
            client = build_login_client(session_path, login_proxy_url)

            try:
                await client.connect()

                if await client.is_user_authorized():
                    clients.setdefault(uid, {})[phone] = client
                    await finalize_login_success(
                        uid,
                        {
                            "client": client,
                            "session_path": session_path,
                            "phone": phone,
                            "proxy_url": login_proxy_url,
                        },
                        msg,
                        phone=phone,
                    )
                    return

                await client.disconnect()
                cleanup_session_files(session_path)
                client = build_login_client(session_path, login_proxy_url)
                await client.connect()

                pending_add[uid] = {
                    "step": "code",
                    "phone": phone,
                    "session_path": session_path,
                    "client": client,
                    "phone_code_hash": None,
                    "phone_code_sent_ts": 0,
                    "resend_count": 0,
                    "last_code_error": "",
                    "code_via_app": False,
                    "code_flood_wait_until": 0,
                    "code_next_type": "",
                    "code_resend_available_ts": 0,
                    "code_buffer": "",
                    "code_length": 5,
                    "proxy_url": login_proxy_url,
                }
                log_event(
                    uid,
                    phone,
                    "AUTH_START",
                    f"Начало авторизации, proxy={'yes' if bool(login_proxy_url) else 'no'}",
                )

                await request_login_code(uid, msg, force_resend=False)
                return

            except PhoneNumberInvalidError:
                try:
                    await client.disconnect()
                except Exception:
                    pass
                log_event(uid, phone, "AUTH_START_FAIL", "PhoneNumberInvalidError")
                pending_add.pop(uid, None)
                await msg.answer(
                    "❌ Telegram отклонил номер (PhoneNumberInvalid).\n"
                    "Проверь формат номера и попробуй снова."
                )
                return
            except Exception as e:
                try:
                    await client.disconnect()
                except Exception:
                    pass
                log_event(uid, phone, "AUTH_START_FAIL", str(e))
                pending_add.pop(uid, None)
                await msg.answer(f"❌ Не удалось начать вход: <b>{e}</b>")
                return

        if st.get("step") == "code":
            clean_code = extract_login_code_from_text(text)
            if not clean_code:
                await send_panel_photo(
                    msg.chat.id,
                    "auth_code",
                    "❌ <b>Не вижу код в сообщении.</b>\n\n"
                    "Пришли только цифры кода (5–6 цифр), например <code>12345</code>, "
                    "или введи его кнопками ниже и нажми «✅ Войти».",
                    reply_markup=auth_code_kb_for_state(st, 0),
                )
                return

            await submit_login_code(uid, msg, clean_code)
            return

        if st.get("step") in {"2fa", "2fa_qr"}:
            client = st.get("client")
            phone = st.get("phone")
            if not client or not phone:
                if st.get("step") == "2fa_qr" and client:
                    phone = None
                else:
                    pending_add.pop(uid, None)
                    await msg.answer("❌ Сессия авторизации потеряна. Нажми «➕ Добавить аккаунт» и начни заново.")
                    return

            try:
                if not client.is_connected():
                    await client.connect()

                await client.sign_in(password=text)
                await finalize_login_success(uid, st, msg, phone=phone)
            except PhonePasswordFloodError:
                await msg.answer(
                    "❌ Слишком много попыток ввода 2FA.\n"
                    "Подожди немного и попробуй снова позже."
                )
            except Exception as e:
                await msg.answer(f"❌ Не удалось подтвердить 2FA: <b>{e}</b>")
            return

    if uid in pending_sub:
        phone = pending_sub.pop(uid)
        if not sub_active(uid) and not is_admin(uid):
            await send_paywall(msg.chat.id, uid, "🚀 Запуск входа в чаты")
            return
        links = parse_targets(text)
        if not links:
            await msg.answer("❌ Нет валидных ссылок")
            return
        await start_subscription_from_targets(uid, msg.chat.id, phone, links)


# --- Web version: animated Wheel of Fortune + statistics in a browser ---
WEB_LANDING_TEMPLATE = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="theme-color" content="#080c1c">
<title>JoinFlow — веб-версия</title>
<style>
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;color:#e2e8f0;
  font-family:"Segoe UI",system-ui,-apple-system,Arial,sans-serif;
  background:radial-gradient(900px 620px at 15% 5%,rgba(99,102,241,.32),transparent 60%),radial-gradient(820px 560px at 90% 90%,rgba(217,70,239,.2),transparent 58%),#070b18}
.card{max-width:580px;width:100%;background:rgba(15,23,42,.85);border:1px solid rgba(148,163,184,.25);
  border-radius:26px;padding:36px 32px;box-shadow:0 30px 80px rgba(0,0,0,.45)}
.logo{display:inline-flex;align-items:center;gap:12px;font-weight:800;font-size:18px;margin-bottom:18px}
.logo span{width:46px;height:46px;border-radius:15px;background:linear-gradient(135deg,#6366f1,#d946ef);
  display:flex;align-items:center;justify-content:center;color:#fff;font-weight:900;box-shadow:0 10px 30px rgba(99,102,241,.45)}
h1{margin:0 0 14px;font-size:30px;line-height:1.16}
p{margin:0 0 13px;color:#a5b4d4;line-height:1.58;font-size:16px}
.err{background:rgba(239,68,68,.14);border:1px solid rgba(239,68,68,.42);color:#fecaca;
  padding:13px 15px;border-radius:15px;margin-bottom:18px;font-size:14.5px;line-height:1.5}
.steps{display:flex;flex-direction:column;gap:10px;margin:20px 0 8px}
.step{display:flex;gap:12px;align-items:flex-start;padding:12px 14px;border-radius:15px;
  background:rgba(30,41,59,.55);border:1px solid rgba(148,163,184,.16);font-size:14.5px;line-height:1.45}
.step b{color:#fff}
.num{flex:0 0 auto;width:26px;height:26px;border-radius:50%;display:flex;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#6366f1,#d946ef);font-size:13px;font-weight:800;color:#fff}
.foot{margin-top:18px;color:#7c8fb5;font-size:12.5px}
</style>
</head>
<body>
<div class="card">
  <div class="logo"><span>JF</span> JoinFlow · веб-версия</div>
  <h1>Колесо фортуны и статистика в браузере</h1>
  __ERROR_BLOCK__
  <p>Веб-версия привязана к твоему аккаунту в Telegram-боте и открывается по личной ссылке.</p>
  <div class="steps">
    <div class="step"><span class="num">1</span><div>Открой Telegram-бот <b>JoinFlow</b> и нажми кнопку <b>«🌐 Колесо в браузере»</b> или <b>«🌐 Веб-версия»</b>.</div></div>
    <div class="step"><span class="num">2</span><div>Перейди по полученной ссылке — откроется это же приложение с твоим доступом.</div></div>
    <div class="step"><span class="num">3</span><div>Нажми <b>«Крутить колесо»</b> — колесо закрутится по-настоящему и остановится на твоём призе.</div></div>
  </div>
  <p class="foot">Ссылка персональная. Не передавай её другим — она даёт доступ к твоим данным и призам.</p>
</div>
</body>
</html>
"""

WEB_APP_TEMPLATE = r"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#080c1c">
<meta name="referrer" content="no-referrer">
<title>JoinFlow · Колесо фортуны</title>
<script src="https://telegram.org/js/telegram-web-app.js?65"></script>
<style>
:root{
  --bg:#070b18; --panel:rgba(15,23,42,.82); --panel-2:rgba(30,41,59,.55);
  --line:rgba(148,163,184,.22); --text:#e8edf9; --muted:#94a3c4;
  --indigo:#6366f1; --fuchsia:#d946ef; --green:#22c55e; --amber:#f59e0b; --red:#ef4444;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  min-height:100vh; color:var(--text);
  font-family:"Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  background:var(--bg); overflow-x:hidden;
}
.hidden{display:none!important}
.bg{
  position:fixed; inset:0; z-index:-2; pointer-events:none;
  background:
    radial-gradient(900px 620px at 12% -6%, rgba(99,102,241,.30), transparent 60%),
    radial-gradient(820px 560px at 96% 2%, rgba(217,70,239,.22), transparent 58%),
    radial-gradient(760px 520px at 50% 108%, rgba(14,165,233,.18), transparent 60%),
    linear-gradient(180deg,#080c1c 0%,#070b18 55%,#050812 100%);
}
.topbar{
  max-width:1180px; margin:0 auto; padding:20px 20px 8px;
  display:flex; align-items:center; justify-content:space-between; gap:14px; flex-wrap:wrap;
}
.brand{display:flex; align-items:center; gap:12px; font-size:18px}
.brand-logo{
  width:42px; height:42px; border-radius:14px; display:inline-flex; align-items:center; justify-content:center;
  background:linear-gradient(135deg,var(--indigo),var(--fuchsia)); color:#fff; font-weight:900; letter-spacing:.5px;
  box-shadow:0 10px 30px rgba(99,102,241,.45);
}
.brand b{display:block; font-size:18px; line-height:1.1}
.brand small{display:block; color:var(--muted); font-size:12px; letter-spacing:.4px; text-transform:uppercase}
.user-chip{
  padding:9px 15px; border-radius:999px; border:1px solid var(--line);
  background:rgba(15,23,42,.72); font-size:14px; color:#dbe4f7; max-width:100%;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.tabs{
  max-width:1180px; margin:12px auto 0; padding:0 20px;
  display:flex; gap:10px; flex-wrap:wrap; justify-content:center;
}
.tab{
  appearance:none; border:1px solid var(--line); background:rgba(15,23,42,.65); color:#c7d2ec;
  font:600 15px/1 "Segoe UI",system-ui,sans-serif; padding:13px 20px; border-radius:14px; cursor:pointer;
  min-width:190px; text-align:center;
  transition:transform .15s ease, background .2s ease, border-color .2s ease, color .2s ease;
}
.tab:hover{transform:translateY(-1px); border-color:rgba(148,163,184,.5)}
.tab.active{
  color:#fff; border-color:transparent;
  background:linear-gradient(135deg,rgba(99,102,241,.95),rgba(217,70,239,.9));
  box-shadow:0 12px 32px rgba(124,58,237,.35);
}
main{max-width:1180px; margin:0 auto; padding:18px 20px 40px}
.panel{animation:fadeUp .32s ease both}
@keyframes fadeUp{from{opacity:0; transform:translateY(8px)}to{opacity:1; transform:none}}
.wheel-grid{display:grid; grid-template-columns:minmax(0,1.15fr) minmax(280px,.85fr); gap:22px; align-items:start}
.wheel-stage{
  position:relative; display:flex; flex-direction:column; align-items:center; gap:16px;
  padding:18px 14px 22px; border-radius:28px; border:1px solid var(--line);
  background:linear-gradient(180deg,rgba(15,23,42,.72),rgba(10,15,32,.86));
  box-shadow:0 30px 80px rgba(0,0,0,.38); overflow:hidden;
}
.stage-glow{
  position:absolute; inset:-30% -10% auto; height:70%; pointer-events:none;
  background:radial-gradient(closest-side,rgba(124,58,237,.30),transparent 72%);
  filter:blur(8px);
}
.wheel-box{position:relative; width:min(560px,84vw); aspect-ratio:1/1; z-index:1}
#wheelCanvas{width:100%; height:100%; display:block; touch-action:manipulation}
.hub-btn{
  position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
  width:17.5%; aspect-ratio:1/1; border-radius:50%; cursor:pointer;
  border:3px solid rgba(253,224,71,.95); color:#fff;
  background:radial-gradient(circle at 32% 26%,#4f46e5 0%,#1e1b4b 55%,#0b1024 100%);
  font:800 clamp(8px,1.55vw,15px)/1.05 "Segoe UI",system-ui,sans-serif; letter-spacing:.4px;
  box-shadow:0 10px 26px rgba(0,0,0,.55), inset 0 2px 10px rgba(255,255,255,.18);
  transition:transform .14s ease, filter .2s ease, opacity .2s ease;
  padding:0; z-index:2;
}
.hub-btn:hover:not(:disabled){transform:translate(-50%,-50%) scale(1.06); filter:brightness(1.14)}
.hub-btn:active:not(:disabled){transform:translate(-50%,-50%) scale(.97)}
.hub-btn:disabled{cursor:not-allowed; opacity:.86}
.hub-btn.pulse{animation:hubPulse 1.9s ease-in-out infinite}
@keyframes hubPulse{
  0%,100%{box-shadow:0 10px 26px rgba(0,0,0,.55), 0 0 0 0 rgba(253,224,71,.52)}
  50%{box-shadow:0 10px 26px rgba(0,0,0,.55), 0 0 0 14px rgba(253,224,71,0)}
}
.spin-btn{
  appearance:none; border:0; cursor:pointer; color:#fff; font:800 18px/1 "Segoe UI",system-ui,sans-serif;
  padding:17px 34px; border-radius:18px; letter-spacing:.2px;
  background:linear-gradient(135deg,#6366f1 0%,#a855f7 52%,#ec4899 100%);
  box-shadow:0 16px 42px rgba(139,92,246,.45), inset 0 1px 0 rgba(255,255,255,.35);
  transition:transform .15s ease, box-shadow .2s ease, filter .2s ease, opacity .2s ease;
  z-index:1;
}
.spin-btn:hover:not(:disabled){transform:translateY(-2px); box-shadow:0 20px 50px rgba(139,92,246,.55)}
.spin-btn:active:not(:disabled){transform:translateY(0) scale(.985)}
.spin-btn:disabled{cursor:not-allowed; opacity:.55; filter:saturate(.7); box-shadow:none}
.status-line{
  min-height:22px; color:var(--muted); font-size:14px; text-align:center; max-width:520px; z-index:1;
}
.side-col{display:flex; flex-direction:column; gap:16px}
.card{
  border:1px solid var(--line); border-radius:22px; padding:20px;
  background:linear-gradient(180deg,rgba(15,23,42,.78),rgba(11,16,34,.86));
  box-shadow:0 20px 56px rgba(0,0,0,.28);
}
.card-kicker{
  font-size:11px; letter-spacing:1.4px; text-transform:uppercase; color:#8aa0c9; font-weight:700; margin-bottom:10px;
}
.status-card{position:relative; overflow:hidden}
.status-card::after{
  content:""; position:absolute; right:-50px; top:-60px; width:180px; height:180px; border-radius:50%;
  background:radial-gradient(closest-side,rgba(99,102,241,.35),transparent 70%); pointer-events:none;
}
.sub-badge{
  display:inline-flex; align-items:center; padding:8px 13px; border-radius:999px;
  font-weight:700; font-size:13.5px; border:1px solid var(--line); background:rgba(30,41,59,.7);
}
.sub-badge.ok{color:#bbf7d0; border-color:rgba(34,197,94,.45); background:rgba(22,101,52,.32)}
.sub-badge.off{color:#fecaca; border-color:rgba(239,68,68,.4); background:rgba(127,29,29,.3)}
.timer{margin-top:14px; font-weight:700; font-size:16px; line-height:1.35}
.timer-bar{height:9px; margin-top:12px; border-radius:999px; background:rgba(148,163,184,.18); overflow:hidden}
.timer-fill{
  height:100%; width:0%; border-radius:999px;
  background:linear-gradient(90deg,#22c55e,#38bdf8,#a855f7); transition:width .45s linear;
}
.hint{margin-top:12px; color:var(--muted); font-size:13px; line-height:1.5}
.prize-list{list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:8px}
.prize-list li{
  display:flex; align-items:center; gap:10px; padding:9px 11px; border-radius:13px;
  background:rgba(30,41,59,.5); border:1px solid rgba(148,163,184,.12); font-size:14px;
}
.dot{width:12px; height:12px; border-radius:50%; flex:0 0 auto; box-shadow:0 0 12px currentColor}
.plabel{font-weight:700; flex:1}
.pchance{color:var(--muted); font-size:13px; font-variant-numeric:tabular-nums}
.stats-head{display:flex; align-items:center; justify-content:space-between; gap:16px; flex-wrap:wrap; margin:4px 2px 16px}
.stats-head h2{margin:0; font-size:24px}
.stats-head p{margin:5px 0 0; color:var(--muted); font-size:13.5px}
.ghost-btn{
  appearance:none; cursor:pointer; color:#dbe7ff; font:700 14px/1 "Segoe UI",system-ui,sans-serif;
  padding:12px 18px; border-radius:13px; border:1px solid var(--line); background:rgba(15,23,42,.7);
  transition:transform .15s ease, border-color .2s ease, opacity .2s ease;
}
.ghost-btn:hover{transform:translateY(-1px); border-color:rgba(148,163,184,.55)}
.ghost-btn:disabled{opacity:.5; cursor:default}
.cards{display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:14px; margin-bottom:16px}
.stat-card{
  display:flex; gap:13px; align-items:flex-start; padding:17px 16px; border-radius:19px;
  border:1px solid var(--line); background:linear-gradient(180deg,rgba(15,23,42,.8),rgba(11,16,34,.88));
  box-shadow:0 14px 38px rgba(0,0,0,.22);
}
.stat-icon{
  width:42px; height:42px; border-radius:13px; display:flex; align-items:center; justify-content:center;
  background:rgba(99,102,241,.18); border:1px solid rgba(99,102,241,.35); font-size:20px; flex:0 0 auto;
}
.stat-body{min-width:0}
.stat-title{font-size:12px; letter-spacing:.7px; text-transform:uppercase; color:#8fa3ca; font-weight:700}
.stat-value{font-size:24px; font-weight:800; margin-top:4px; line-height:1.15; overflow-wrap:anywhere}
.stat-sub{font-size:12.5px; color:var(--muted); margin-top:4px; line-height:1.4; overflow-wrap:anywhere}
.stat-card.tone-ok .stat-icon{background:rgba(34,197,94,.16); border-color:rgba(34,197,94,.4)}
.stat-card.tone-off .stat-icon{background:rgba(239,68,68,.14); border-color:rgba(239,68,68,.38)}
.stat-card.tone-warn .stat-icon{background:rgba(245,158,11,.16); border-color:rgba(245,158,11,.4)}
.chart-card{margin-bottom:16px}
.card-head{display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-bottom:12px}
.card h3{margin:0 0 12px; font-size:17px}
.card-head h3{margin:0}
.legend{display:flex; align-items:center; gap:8px; color:var(--muted); font-size:12.5px}
.lg{width:10px; height:10px; border-radius:3px; display:inline-block; margin-left:8px}
.lg.ok{background:#22c55e}
.lg.fail{background:#ef4444}
.chart{display:flex; align-items:flex-end; gap:6px; height:210px; padding-top:6px}
.bar-col{flex:1; min-width:0; display:flex; flex-direction:column; align-items:center; gap:5px; height:100%; justify-content:flex-end}
.bar-count{font-size:11px; color:#93c5fd; height:14px; line-height:14px; font-variant-numeric:tabular-nums}
.bar-stack{
  width:100%; max-width:36px; height:152px; display:flex; flex-direction:column; justify-content:flex-end;
  gap:2px; align-items:stretch;
}
.bar{border-radius:5px; min-height:0}
.bar.ok{background:linear-gradient(180deg,#34d399,#059669)}
.bar.fail{background:linear-gradient(180deg,#f87171,#b91c1c)}
.bar-label{font-size:11px; color:var(--muted); height:15px; line-height:15px; white-space:nowrap}
.two-col{display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:16px; margin-bottom:16px}
.kv-list{display:flex; flex-direction:column; gap:2px}
.kv-row{display:flex; align-items:center; justify-content:space-between; gap:14px; padding:9px 2px; border-bottom:1px dashed rgba(148,163,184,.16); font-size:14px}
.kv-row:last-child{border-bottom:0}
.kv-label{color:var(--muted)}
.kv-value{font-weight:700; text-align:right; overflow-wrap:anywhere}
.foot{text-align:center; color:#6f83a8; font-size:12.5px; padding:8px 16px 28px}
.modal{position:fixed; inset:0; z-index:80; display:flex; align-items:center; justify-content:center; padding:20px}
.modal-backdrop{position:absolute; inset:0; background:rgba(3,6,16,.76); backdrop-filter:blur(5px)}
.modal-card{
  position:relative; width:min(440px,100%); border-radius:26px; padding:28px 24px 24px; text-align:center;
  border:1px solid rgba(148,163,184,.32);
  background:linear-gradient(180deg,rgba(24,32,60,.98),rgba(10,14,30,.99));
  box-shadow:0 34px 100px rgba(0,0,0,.65), 0 0 0 1px rgba(253,224,71,.12) inset;
  animation:popIn .28s cubic-bezier(.2,.9,.3,1.25) both;
}
@keyframes popIn{from{opacity:0; transform:scale(.9) translateY(10px)}to{opacity:1; transform:none}}
.modal-emoji{font-size:56px; line-height:1; margin-bottom:8px; filter:drop-shadow(0 8px 22px rgba(253,224,71,.35))}
.modal-kicker{font-size:11px; letter-spacing:1.6px; text-transform:uppercase; color:#94a3c4; font-weight:700}
.modal-card h2{margin:6px 0 10px; font-size:27px; line-height:1.15}
.modal-text{margin:0 0 14px; color:#c8d4ef; font-size:15px; line-height:1.5}
.promo-box{
  border:1px dashed rgba(253,224,71,.55); border-radius:17px; padding:14px; margin:4px 0 14px;
  background:rgba(253,224,71,.08);
}
.promo-label{font-size:11px; letter-spacing:1.3px; text-transform:uppercase; color:#fde68a; font-weight:700; margin-bottom:8px}
.promo-row{display:flex; align-items:center; gap:10px; justify-content:center; flex-wrap:wrap}
.promo-row code{
  font:800 21px/1 "Consolas","Courier New",monospace; letter-spacing:1.5px; color:#fff;
  padding:9px 13px; border-radius:11px; background:rgba(0,0,0,.36); border:1px solid rgba(255,255,255,.14);
  user-select:all; overflow-wrap:anywhere;
}
.copy-btn{
  appearance:none; cursor:pointer; border:0; border-radius:11px; padding:11px 14px;
  font:700 13px/1 "Segoe UI",system-ui,sans-serif; color:#111827;
  background:linear-gradient(135deg,#fde047,#f59e0b);
}
.copy-btn:hover{filter:brightness(1.06)}
.promo-note{margin-top:9px; color:#c7d2ec; font-size:12.5px; line-height:1.45}
.modal-extra{color:#9fb0d4; font-size:13.5px; line-height:1.55; margin-bottom:14px}
.modal-extra:empty{display:none}
.modal-btn{width:100%; padding:15px 22px; font-size:16px; margin-top:2px}
.toast{
  position:fixed; left:50%; bottom:26px; transform:translateX(-50%); z-index:95; max-width:min(560px,92vw);
  padding:13px 18px; border-radius:14px; border:1px solid rgba(148,163,184,.35);
  background:rgba(15,23,42,.96); color:#eef3ff; font-size:14px; font-weight:600; line-height:1.4;
  box-shadow:0 18px 50px rgba(0,0,0,.5); text-align:center;
  animation:toastIn .22s ease both;
}
@keyframes toastIn{from{opacity:0; transform:translate(-50%,8px)}to{opacity:1; transform:translate(-50%,0)}}
.confetti{position:fixed; inset:0; width:100vw; height:100vh; pointer-events:none; z-index:70}
@media (max-width:900px){
  .wheel-grid{grid-template-columns:1fr}
  .side-col{order:2}
  .wheel-stage{padding:12px 10px 18px}
}
@media (max-width:560px){
  .topbar{padding:14px 14px 6px}
  .brand small{display:none}
  .tabs{padding:0 14px}
  .tab{flex:1; min-width:0; padding:12px 10px; font-size:14px}
  main{padding:14px 12px 30px}
  .spin-btn{width:100%; font-size:17px; padding:16px 18px}
  .chart{gap:3px}
  .bar-label{font-size:10px}
  .stat-value{font-size:21px}
  .modal-card{padding:24px 18px 20px}
}
@media (prefers-reduced-motion:reduce){
  .hub-btn.pulse{animation:none}
  .panel{animation:none}
}
.noauth{
  position:fixed; inset:0; z-index:120; display:flex; align-items:center; justify-content:center;
  padding:22px; background:rgba(5,8,18,.94); backdrop-filter:blur(8px);
}
.noauth-card{
  max-width:430px; width:100%; padding:30px 24px; border-radius:24px; text-align:center;
  border:1px solid var(--line); background:linear-gradient(180deg,rgba(15,23,42,.96),rgba(11,16,34,.98));
  box-shadow:0 30px 80px rgba(0,0,0,.5);
}
.noauth-emoji{font-size:44px; margin-bottom:10px}
.noauth-card h2{margin:0 0 10px; font-size:22px}
.noauth-card p{margin:8px 0 0; color:#c7d2ec; font-size:14.5px; line-height:1.55}
.noauth-hint{color:#fca5a5!important}
</style>
</head>
<body data-initial-tab="__TAB__">
<div class="bg"></div>
<header class="topbar">
  <div class="brand">
    <span class="brand-logo">JF</span>
    <span><b>JoinFlow</b><small>веб-версия · колесо и статистика</small></span>
  </div>
  <div class="user-chip" id="userChip">Загрузка…</div>
</header>
<nav class="tabs" role="tablist" aria-label="Разделы">
  <button class="tab" id="tabBtnWheel" data-tab="wheel" role="tab" type="button">🎡 Колесо фортуны</button>
  <button class="tab" id="tabBtnStats" data-tab="stats" role="tab" type="button">📊 Статистика</button>
</nav>
<main>
  <section id="panel-wheel" class="panel">
    <div class="wheel-grid">
      <div class="wheel-stage">
        <div class="stage-glow"></div>
        <div class="wheel-box">
          <canvas id="wheelCanvas" width="560" height="560" aria-label="Колесо фортуны"></canvas>
          <button id="hubBtn" class="hub-btn" type="button" aria-label="Крутить колесо">КРУТИТЬ</button>
        </div>
        <button id="spinBtn" class="spin-btn" type="button">🎡 Крутить колесо</button>
        <div id="statusLine" class="status-line">Загружаем колесо…</div>
      </div>
      <aside class="side-col">
        <div class="card status-card">
          <div class="card-kicker">Твой статус</div>
          <div id="subBadge" class="sub-badge">…</div>
          <div id="spinTimer" class="timer">…</div>
          <div class="timer-bar"><div id="timerFill" class="timer-fill"></div></div>
          <div class="hint">Одно бесплатное вращение каждые 24 часа. Приз начисляется сразу после остановки колеса.</div>
        </div>
        <div class="card">
          <div class="card-kicker">Сектора и шансы</div>
          <ul id="prizeList" class="prize-list"></ul>
        </div>
      </aside>
    </div>
  </section>

  <section id="panel-stats" class="panel hidden">
    <div class="stats-head">
      <div>
        <h2>📊 Статистика</h2>
        <p id="statsUpdated">Загрузка…</p>
      </div>
      <button id="refreshStats" class="ghost-btn" type="button">🔄 Обновить</button>
    </div>
    <div id="statsCards" class="cards"></div>
    <div class="card chart-card">
      <div class="card-head">
        <h3>Вступления в чаты за 14 дней</h3>
        <div class="legend"><span class="lg ok"></span>успешно<span class="lg fail"></span>ошибки</div>
      </div>
      <div id="chart" class="chart"></div>
    </div>
    <div class="two-col">
      <div class="card">
        <h3>📣 Рассылки</h3>
        <div id="broadcastStats" class="kv-list"></div>
      </div>
      <div class="card">
        <h3>👥 Рефералы и профиль</h3>
        <div id="extraStats" class="kv-list"></div>
      </div>
    </div>
    <div class="card hidden" id="tasksCard">
      <h3>⚙️ Активные задачи</h3>
      <div id="tasksList" class="kv-list"></div>
    </div>
  </section>
</main>
<footer class="foot">JoinFlow · персональная ссылка — не передавай её другим</footer>

<div id="modal" class="modal hidden" aria-hidden="true">
  <div class="modal-backdrop" id="modalBackdrop"></div>
  <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
    <div class="modal-emoji" id="modalEmoji">🎉</div>
    <div class="modal-kicker">Колесо остановилось</div>
    <h2 id="modalTitle">Приз</h2>
    <p id="modalText" class="modal-text"></p>
    <div id="promoBox" class="promo-box hidden">
      <div class="promo-label">Твой промокод</div>
      <div class="promo-row">
        <code id="promoCode"></code>
        <button id="copyPromo" class="copy-btn" type="button">Скопировать</button>
      </div>
      <div id="promoNote" class="promo-note"></div>
    </div>
    <div id="modalExtra" class="modal-extra"></div>
    <button id="modalClose" class="spin-btn modal-btn" type="button">Отлично!</button>
  </div>
</div>
<div id="noAuth" class="noauth hidden">
  <div class="noauth-card">
    <div class="noauth-emoji">🔒</div>
    <h2>Открой через Telegram</h2>
    <p>Это мини-приложение JoinFlow. Открой бота и нажми синюю кнопку <b>«🎡 Колесо»</b> внизу чата или кнопку <b>«🎡 Колесо в приложении»</b> под сообщением.</p>
    <p id="noAuthHint" class="noauth-hint"></p>
  </div>
</div>
<div id="toast" class="toast hidden"></div>
<canvas id="confetti" class="confetti"></canvas>

<script>
(function () {
  'use strict';
  var TOKEN = "__TOKEN__";
  function readTelegramInitData() {
    try {
      if (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) {
        return String(window.Telegram.WebApp.initData);
      }
    } catch (e) {}
    try {
      var raw = String(window.location.hash || '').replace(/^#/, '');
      if (!raw) return '';
      var params = new URLSearchParams(raw);
      return params.get('tgWebAppData') || '';
    } catch (e) { return ''; }
  }
  var TG_INIT = readTelegramInitData();
  function authHeaders(extra) {
    var headers = extra || {};
    if (TOKEN) headers['X-Web-Token'] = TOKEN;
    if (TG_INIT) headers['X-Telegram-Init-Data'] = TG_INIT;
    return headers;
  }
  var BODY_TAB = document.body.getAttribute('data-initial-tab') || 'wheel';
  function $(id) { return document.getElementById(id); }
  function initTelegramWebApp() {
    try {
      var tg = window.Telegram && window.Telegram.WebApp;
      if (!tg) return;
      tg.ready();
      tg.expand();
      if (tg.setHeaderColor) tg.setHeaderColor('#080c1c');
      if (tg.setBackgroundColor) tg.setBackgroundColor('#070b18');
      if (tg.disableVerticalSwipes) tg.disableVerticalSwipes();
    } catch (e) {}
  }
  function showNoAuth(message) {
    var box = $('noAuth');
    if (box) box.classList.remove('hidden');
    var hint = $('noAuthHint');
    if (hint) hint.textContent = message || '';
    var status = $('statusLine');
    if (status) status.textContent = 'Открой приложение через Telegram-бот.';
  }

  var PRIZE_EMOJI = { hours: '⏳', days: '📅', balance: '💸', promo: '🎟' };
  var canvas = $('wheelCanvas');
  var ctx = canvas.getContext('2d');
  var SIZE = 560;
  var state = {
    prizes: [],
    wheel: null,
    user: null,
    serverOffset: 0,
    rotation: 0,
    winnerIndex: -1,
    spinning: false,
    canSpin: false,
    active: false,
    loaded: false,
    lastTickAt: 0,
    stats: null,
    statsLoaded: false,
    activeTab: BODY_TAB === 'stats' ? 'stats' : 'wheel'
  };

  function setupCanvas() {
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(SIZE * dpr);
    canvas.height = Math.round(SIZE * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function serverNow() { return Date.now() / 1000 + state.serverOffset; }

  function roundRect(c, x, y, w, h, r) {
    var rr = Math.min(r, w / 2, h / 2);
    c.beginPath();
    c.moveTo(x + rr, y);
    c.arcTo(x + w, y, x + w, y + h, rr);
    c.arcTo(x + w, y + h, x, y + h, rr);
    c.arcTo(x, y + h, x, y, rr);
    c.arcTo(x, y, x + w, y, rr);
    c.closePath();
  }

  function sectorAt(rotation) {
    if (!state.prizes.length) return -1;
    var slot = Math.PI * 2 / state.prizes.length;
    var a = ((-Math.PI / 2 - rotation) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2);
    return Math.floor((a + slot / 2) / slot) % state.prizes.length;
  }

  function drawWheel(timeMs) {
    var t = timeMs / 1000;
    var cx = SIZE / 2, cy = SIZE / 2, R = SIZE * 0.37;
    ctx.clearRect(0, 0, SIZE, SIZE);
    if (!state.prizes.length) return;

    var glow = ctx.createRadialGradient(cx, cy, R * 0.45, cx, cy, R * 1.45);
    glow.addColorStop(0, 'rgba(99,102,241,0.34)');
    glow.addColorStop(0.6, 'rgba(217,70,239,0.16)');
    glow.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, R * 1.45, 0, Math.PI * 2);
    ctx.fill();

    var rimR = R + 16;
    var rimGrad = ctx.createLinearGradient(0, cy - rimR, 0, cy + rimR);
    rimGrad.addColorStop(0, '#fde68a');
    rimGrad.addColorStop(0.5, '#f59e0b');
    rimGrad.addColorStop(1, '#b45309');
    ctx.lineWidth = 14;
    ctx.strokeStyle = rimGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, rimR, 0, Math.PI * 2);
    ctx.stroke();
    ctx.lineWidth = 3;
    ctx.strokeStyle = 'rgba(15,23,42,0.9)';
    ctx.beginPath();
    ctx.arc(cx, cy, R + 6, 0, Math.PI * 2);
    ctx.stroke();

    var bulbs = 24;
    for (var b = 0; b < bulbs; b++) {
      var ba = (b / bulbs) * Math.PI * 2 + t * 0.5;
      var bx = cx + Math.cos(ba) * rimR;
      var by = cy + Math.sin(ba) * rimR;
      var pulse = 0.5 + 0.5 * Math.sin(t * 4 + b * 1.9);
      ctx.beginPath();
      ctx.arc(bx, by, 3.1, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(255,240,190,' + (0.35 + pulse * 0.6).toFixed(3) + ')';
      ctx.fill();
    }

    var slot = Math.PI * 2 / state.prizes.length;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(state.rotation);
    for (var i = 0; i < state.prizes.length; i++) {
      var prize = state.prizes[i];
      var start = -Math.PI / 2 + (i - 0.5) * slot;
      var end = start + slot;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, R, start, end);
      ctx.closePath();
      ctx.fillStyle = prize.color;
      ctx.fill();
      if (i === state.winnerIndex) {
        ctx.fillStyle = 'rgba(255,255,255,0.20)';
        ctx.fill();
        ctx.lineWidth = 5;
        ctx.strokeStyle = '#fde047';
        ctx.stroke();
      } else {
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = 'rgba(9,14,28,0.55)';
        ctx.stroke();
      }
      var mid = -Math.PI / 2 + i * slot;
      ctx.save();
      ctx.rotate(mid);
      var lx = R * 0.68;
      ctx.font = '700 19px "Segoe UI", system-ui, -apple-system, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      var tw = ctx.measureText(prize.label).width;
      ctx.fillStyle = 'rgba(8,13,28,0.9)';
      roundRect(ctx, lx - tw / 2 - 11, -17, tw + 22, 34, 11);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.fillText(prize.label, lx, 1);
      ctx.restore();
    }
    ctx.restore();

    var hubR = SIZE * 0.095;
    var hubGrad = ctx.createRadialGradient(cx - 10, cy - 14, 4, cx, cy, hubR);
    hubGrad.addColorStop(0, '#1e293b');
    hubGrad.addColorStop(1, '#070b18');
    ctx.fillStyle = hubGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, hubR, 0, Math.PI * 2);
    ctx.fill();
    ctx.lineWidth = 4;
    ctx.strokeStyle = '#f8fafc';
    ctx.stroke();
    ctx.lineWidth = 2;
    ctx.strokeStyle = 'rgba(253,224,71,0.9)';
    ctx.beginPath();
    ctx.arc(cx, cy, hubR - 7, 0, Math.PI * 2);
    ctx.stroke();

    ctx.save();
    ctx.translate(cx, 68);
    ctx.shadowColor = 'rgba(253,224,71,0.85)';
    ctx.shadowBlur = 16;
    ctx.fillStyle = '#fde047';
    ctx.beginPath();
    ctx.moveTo(-19, -44);
    ctx.lineTo(19, -44);
    ctx.lineTo(0, 12);
    ctx.closePath();
    ctx.fill();
    ctx.shadowBlur = 0;
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = '#78350f';
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, -43, 9, 0, Math.PI * 2);
    ctx.fillStyle = '#ffffff';
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }

  /* ---------- Sound (WebAudio, created only after a click) ---------- */
  var audioCtx = null;
  function ensureAudio() {
    try {
      if (!audioCtx) {
        var AC = window.AudioContext || window.webkitAudioContext;
        if (AC) audioCtx = new AC();
      }
      if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume();
    } catch (e) { audioCtx = null; }
  }
  function tone(freq, dur, gainValue, type, delay) {
    if (!audioCtx) return;
    try {
      var osc = audioCtx.createOscillator();
      var gain = audioCtx.createGain();
      osc.type = type || 'sine';
      osc.frequency.value = freq;
      var startAt = audioCtx.currentTime + (delay || 0);
      gain.gain.setValueAtTime(0.0001, startAt);
      gain.gain.exponentialRampToValueAtTime(gainValue || 0.04, startAt + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, startAt + dur);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(startAt);
      osc.stop(startAt + dur + 0.04);
    } catch (e) {}
  }
  function playTick(progress) {
    var now = performance.now();
    if (now - state.lastTickAt < 26) return;
    state.lastTickAt = now;
    tone(430 + progress * 360, 0.05, 0.035, 'triangle', 0);
  }
  function playWin() {
    [523.25, 659.25, 783.99, 1046.5].forEach(function (f, i) {
      tone(f, 0.32, 0.06, 'triangle', i * 0.11);
    });
  }

  /* ---------- Confetti ---------- */
  var confCanvas = $('confetti');
  var confCtx = confCanvas.getContext('2d');
  var confParticles = [];
  var confRaf = 0;
  function resizeConfetti() {
    var ratio = Math.min(2, window.devicePixelRatio || 1);
    confCanvas.width = Math.floor(window.innerWidth * ratio);
    confCanvas.height = Math.floor(window.innerHeight * ratio);
    confCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
  }
  window.addEventListener('resize', resizeConfetti);
  resizeConfetti();
  function burstConfetti() {
    var colors = ['#22c55e', '#3b82f6', '#0ea5e9', '#a855f7', '#f59e0b', '#ef4444', '#ec4899', '#14b8a6', '#fde047'];
    var W = window.innerWidth;
    var H = window.innerHeight;
    for (var i = 0; i < 160; i++) {
      var fromLeft = i % 2 === 0;
      confParticles.push({
        x: fromLeft ? -10 : W + 10,
        y: H * (0.35 + Math.random() * 0.55),
        vx: (fromLeft ? 1 : -1) * (6 + Math.random() * 11),
        vy: -(7 + Math.random() * 11),
        g: 0.26 + Math.random() * 0.12,
        w: 6 + Math.random() * 7,
        h: 4 + Math.random() * 6,
        rot: Math.random() * Math.PI,
        vr: (Math.random() - 0.5) * 0.35,
        color: colors[Math.floor(Math.random() * colors.length)],
        life: 0,
        ttl: 140 + Math.floor(Math.random() * 80)
      });
    }
    if (!confRaf) confRaf = requestAnimationFrame(drawConfetti);
  }
  function drawConfetti() {
    confCtx.clearRect(0, 0, window.innerWidth, window.innerHeight);
    confParticles = confParticles.filter(function (p) {
      return p.life < p.ttl && p.y < window.innerHeight + 40;
    });
    for (var i = 0; i < confParticles.length; i++) {
      var p = confParticles[i];
      p.life++;
      p.vy += p.g;
      p.vx *= 0.992;
      p.x += p.vx;
      p.y += p.vy;
      p.rot += p.vr;
      confCtx.save();
      confCtx.globalAlpha = Math.max(0, 1 - p.life / p.ttl);
      confCtx.translate(p.x, p.y);
      confCtx.rotate(p.rot);
      confCtx.fillStyle = p.color;
      confCtx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
      confCtx.restore();
    }
    if (confParticles.length) {
      confRaf = requestAnimationFrame(drawConfetti);
    } else {
      confRaf = 0;
      confCtx.clearRect(0, 0, window.innerWidth, window.innerHeight);
    }
  }

  /* ---------- Toast ---------- */
  var toastTimer = 0;
  function showToast(message, ms) {
    var el = $('toast');
    el.textContent = message;
    el.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.add('hidden'); }, ms || 3500);
  }

  /* ---------- Wheel state / UI ---------- */
  function applyWheelPayload(data) {
    state.prizes = Array.isArray(data.prizes) ? data.prizes : [];
    state.wheel = data.state || null;
    state.user = data.user || null;
    state.serverOffset = (Number(data.server_ts) || 0) - Date.now() / 1000;
    state.active = !!(state.wheel && state.wheel.active);
    state.canSpin = !!(state.wheel && state.wheel.can_spin);
    state.spinning = false;
    state.loaded = true;
    renderUser();
    renderPrizes();
    updateControls();
    updateTimer(true);
  }

  function renderUser() {
    var u = state.user || {};
    var chip = $('userChip');
    var name = u.first_name || (u.username ? '@' + u.username : 'Пользователь');
    chip.textContent = '👤 ' + name;
    var sub = $('subBadge');
    if (u.is_admin) {
      sub.textContent = 'Админ-доступ активен';
      sub.className = 'sub-badge ok';
    } else if (u.sub_active) {
      sub.textContent = 'Подписка активна' + (u.expires_at ? ' до ' + u.expires_at : '');
      sub.className = 'sub-badge ok';
    } else {
      sub.textContent = 'Подписка не активна';
      sub.className = 'sub-badge off';
    }
  }

  function renderPrizes() {
    var list = $('prizeList');
    list.textContent = '';
    state.prizes.forEach(function (p) {
      var li = document.createElement('li');
      var dot = document.createElement('span');
      dot.className = 'dot';
      dot.style.background = p.color;
      dot.style.color = p.color;
      var label = document.createElement('span');
      label.className = 'plabel';
      label.textContent = p.label;
      var chance = document.createElement('span');
      chance.className = 'pchance';
      chance.textContent = Number(p.chance || 0).toFixed(1) + '%';
      li.appendChild(dot);
      li.appendChild(label);
      li.appendChild(chance);
      list.appendChild(li);
    });
  }

  function remainingSeconds() {
    if (!state.wheel) return 0;
    var next = Number(state.wheel.next_spin_ts) || 0;
    if (!next) return 0;
    return Math.max(0, Math.ceil(next - serverNow()));
  }

  function formatLeft(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    var s = sec % 60;
    function pad(n) { return String(n).padStart(2, '0'); }
    return (h > 0 ? h + ' ч ' : '') + pad(m) + ' мин ' + pad(s) + ' сек';
  }

  function updateControls() {
    var hub = $('hubBtn');
    var btn = $('spinBtn');
    var status = $('statusLine');
    var disabled = state.spinning || !state.active || !state.canSpin || !state.loaded;
    hub.disabled = disabled;
    btn.disabled = disabled;
    hub.classList.toggle('pulse', !disabled);
    if (!state.loaded) {
      status.textContent = 'Загружаем колесо…';
      return;
    }
    if (!state.active) {
      hub.textContent = '🔒';
      btn.textContent = '🔒 Нужна подписка';
      status.textContent = 'Колесо доступно с активной подпиской или в пробном периоде.';
    } else if (state.spinning) {
      hub.textContent = '•••';
      btn.textContent = 'Крутим…';
      status.textContent = 'Колесо вращается — удача решит, куда оно остановится!';
    } else if (state.canSpin) {
      hub.textContent = 'КРУТИТЬ';
      btn.textContent = '🎡 Крутить колесо';
      status.textContent = 'Бесплатное вращение доступно — нажми на кнопку!';
    } else {
      hub.textContent = '⏳';
      btn.textContent = '⏳ Следующее вращение позже';
      status.textContent = 'Следующее вращение будет доступно через ' + formatLeft(remainingSeconds()) + '.';
    }
  }

  function updateTimer() {
    var timer = $('spinTimer');
    var fill = $('timerFill');
    if (!state.wheel) return;
    if (!state.active) {
      timer.textContent = 'Нет активной подписки';
      fill.style.width = '0%';
      return;
    }
    var remaining = remainingSeconds();
    var total = 86400;
    if (state.wheel.last_spin_ts && state.wheel.next_spin_ts) {
      total = Math.max(1, Number(state.wheel.next_spin_ts) - Number(state.wheel.last_spin_ts));
    }
    if (remaining <= 0) {
      if (!state.canSpin && !state.spinning) {
        state.canSpin = true;
        updateControls();
      }
      timer.textContent = 'Вращение доступно прямо сейчас';
      fill.style.width = '100%';
    } else {
      if (state.canSpin && !state.spinning) {
        state.canSpin = false;
        updateControls();
      }
      timer.textContent = 'До следующего вращения: ' + formatLeft(remaining);
      fill.style.width = Math.max(0, Math.min(100, 100 - (remaining / total) * 100)).toFixed(1) + '%';
    }
  }

  var lastIdleFrame = 0;
  function idleFrame(ts) {
    if (!state.spinning && ts - lastIdleFrame > 33) {
      lastIdleFrame = ts;
      drawWheel(ts);
    }
    requestAnimationFrame(idleFrame);
  }

  async function spinWheel() {
    if (state.spinning) return;
    if (!state.loaded) { showToast('Подожди, страница ещё загружается'); return; }
    if (!state.active) { showToast('Колесо доступно с активной подпиской или в пробном периоде'); return; }
    if (!state.canSpin) { showToast('Следующее вращение через ' + formatLeft(remainingSeconds())); return; }
    ensureAudio();
    state.spinning = true;
    state.winnerIndex = -1;
    updateControls();
    var data = null;
    try {
      var res = await fetch('/api/spin', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: '{}',
        cache: 'no-store'
      });
      data = await res.json().catch(function () { return null; });
      if (!res.ok || !data || !data.ok) {
        if (data && data.wheel) applyWheelPayload(data.wheel);
        state.spinning = false;
        updateControls();
        updateTimer();
        showToast((data && data.message) || 'Не удалось прокрутить колесо. Попробуй ещё раз.', 4200);
        return;
      }
    } catch (err) {
      state.spinning = false;
      updateControls();
      showToast('Нет связи с сервером. Проверь интернет и попробуй снова.', 4200);
      return;
    }
    if (!state.prizes.length) {
      state.spinning = false;
      updateControls();
      showToast('Не удалось загрузить сектора колеса. Обнови страницу.', 4200);
      return;
    }
    var index = Number(data.index) % state.prizes.length;
    var slot = Math.PI * 2 / state.prizes.length;
    var current = ((state.rotation % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    var targetMod = (((-index * slot) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
    var jitter = (Math.random() - 0.5) * slot * 0.3;
    var delta = (targetMod + jitter - current + Math.PI * 2) % (Math.PI * 2);
    var turns = 7 + Math.floor(Math.random() * 3);
    var totalAngle = turns * Math.PI * 2 + delta;
    var startRotation = state.rotation;
    var duration = 5900;
    var startTime = performance.now();
    var lastSector = sectorAt(startRotation);

    function animate(now) {
      var t = Math.min(1, (now - startTime) / duration);
      var eased = 1 - Math.pow(1 - t, 4);
      state.rotation = startRotation + totalAngle * eased;
      drawWheel(now);
      var sector = sectorAt(state.rotation);
      if (sector !== lastSector) {
        lastSector = sector;
        playTick(t);
      }
      if (t < 1) {
        requestAnimationFrame(animate);
      } else {
        state.rotation = startRotation + totalAngle;
        state.winnerIndex = index;
        drawWheel(performance.now());
        finishSpin(data);
      }
    }
    requestAnimationFrame(animate);
  }

  function finishSpin(data) {
    if (data.wheel) {
      state.prizes = data.wheel.prizes || state.prizes;
      state.wheel = data.wheel.state || state.wheel;
      state.user = data.wheel.user || state.user;
      state.serverOffset = (Number(data.wheel.server_ts) || 0) - Date.now() / 1000;
      state.active = !!(state.wheel && state.wheel.active);
      state.canSpin = !!(state.wheel && state.wheel.can_spin);
    }
    state.spinning = false;
    renderUser();
    updateControls();
    updateTimer();
    playWin();
    burstConfetti();
    showResultModal(data);
    state.statsLoaded = false;
    if (state.activeTab === 'stats') loadStats(true);
  }

  function showResultModal(data) {
    var prize = data.prize || {};
    $('modalEmoji').textContent = PRIZE_EMOJI[prize.kind] || '🎉';
    $('modalTitle').textContent = 'Приз: ' + (prize.label || '');
    $('modalText').textContent = data.message || 'Приз начислен!';
    var promoBox = $('promoBox');
    var extra = $('modalExtra');
    extra.textContent = '';
    if (data.promo && data.promo.code) {
      promoBox.classList.remove('hidden');
      $('promoCode').textContent = data.promo.code;
      var notes = [];
      if (data.promo.percent) notes.push('Скидка ' + data.promo.percent + '% на любой тариф.');
      if (data.promo.expires_at) notes.push('Действует до ' + data.promo.expires_at + '.');
      if (data.promo_selected) notes.push('Промокод уже применён к следующей покупке.');
      else notes.push('Введи его в разделе «Подписка» → «Ввести промокод».');
      $('promoNote').textContent = notes.join(' ');
    } else {
      promoBox.classList.add('hidden');
      $('promoCode').textContent = '';
      $('promoNote').textContent = '';
    }
    if (prize.kind === 'hours' || prize.kind === 'days') {
      if (data.new_expire_text) {
        var d1 = document.createElement('div');
        d1.textContent = 'Подписка активна до: ' + data.new_expire_text;
        extra.appendChild(d1);
      }
    }
    if (prize.kind === 'balance' && typeof data.balance_usd === 'number') {
      var d2 = document.createElement('div');
      d2.textContent = 'Реферальный баланс: $' + data.balance_usd.toFixed(2);
      extra.appendChild(d2);
    }
    var modal = $('modal');
    modal.classList.remove('hidden');
    modal.setAttribute('aria-hidden', 'false');
    setTimeout(function () { $('modalClose').focus(); }, 60);
  }

  function closeModal() {
    var modal = $('modal');
    modal.classList.add('hidden');
    modal.setAttribute('aria-hidden', 'true');
  }

  /* ---------- Statistics tab ---------- */
  function formatNumber(v) { return Number(v || 0).toLocaleString('ru-RU'); }
  function formatMoney(v) { return '$' + Number(v || 0).toFixed(2); }

  function statCard(icon, title, value, sub, tone) {
    var div = document.createElement('div');
    div.className = 'stat-card' + (tone ? ' ' + tone : '');
    var ic = document.createElement('div');
    ic.className = 'stat-icon';
    ic.textContent = icon;
    var body = document.createElement('div');
    body.className = 'stat-body';
    var t = document.createElement('div');
    t.className = 'stat-title';
    t.textContent = title;
    var v = document.createElement('div');
    v.className = 'stat-value';
    v.textContent = value;
    var s = document.createElement('div');
    s.className = 'stat-sub';
    s.textContent = sub || '';
    body.appendChild(t);
    body.appendChild(v);
    body.appendChild(s);
    div.appendChild(ic);
    div.appendChild(body);
    return div;
  }

  function kvRow(label, value) {
    var row = document.createElement('div');
    row.className = 'kv-row';
    var l = document.createElement('span');
    l.className = 'kv-label';
    l.textContent = label;
    var v = document.createElement('span');
    v.className = 'kv-value';
    v.textContent = value;
    row.appendChild(l);
    row.appendChild(v);
    return row;
  }

  function renderStats(stats) {
    var cards = $('statsCards');
    cards.textContent = '';
    var sub = stats.subscription || {};
    var acc = stats.accounts || {};
    var joins = stats.joins || {};
    var chats = (stats.broadcasts || {}).chats || {};
    var dm = (stats.broadcasts || {}).dm || {};
    var wheel = stats.wheel || {};
    var ref = stats.referrals || {};
    var bonus = stats.bonus || {};
    var profile = stats.profile || {};
    cards.appendChild(statCard('💎', 'Подписка', sub.active ? 'Активна' : 'Не активна', sub.expires_at ? 'до ' + sub.expires_at : '', sub.active ? 'tone-ok' : 'tone-off'));
    cards.appendChild(statCard('📱', 'Аккаунты', formatNumber(acc.total), 'с рабочей сессией: ' + formatNumber(acc.ready)));
    cards.appendChild(statCard('🔗', 'Вступления всего', formatNumber(joins.total), 'успешность: ' + Number(joins.success_rate || 0).toFixed(1) + '%'));
    cards.appendChild(statCard('📅', 'Сегодня', formatNumber(joins.today), 'за 7 дней: ' + formatNumber(joins.week) + ' · за 30: ' + formatNumber(joins.month)));
    cards.appendChild(statCard('⚠️', 'Ошибки вступлений', formatNumber(joins.fails_total), 'за 7 дней: ' + formatNumber(joins.fails_week), joins.fails_total ? 'tone-warn' : ''));
    cards.appendChild(statCard('📣', 'Рассылка по чатам', formatNumber(chats.sent), 'запусков: ' + formatNumber(chats.runs) + ' · ошибок: ' + formatNumber(chats.failed)));
    cards.appendChild(statCard('✉️', 'Рассылка в ЛС', formatNumber(dm.sent), 'запусков: ' + formatNumber(dm.runs) + ' · ошибок: ' + formatNumber(dm.failed)));
    cards.appendChild(statCard('🎰', 'Колесо фортуны', formatNumber(wheel.spins_count), wheel.last_prize_label ? 'последний приз: ' + wheel.last_prize_label : 'вращений пока не было'));
    cards.appendChild(statCard('👥', 'Рефералы', formatNumber(ref.invited), 'активировали: ' + formatNumber(ref.activated) + ' · баланс: ' + formatMoney(ref.balance_usd)));
    cards.appendChild(statCard('🏆', 'Профиль', profile.level || '—', 'опыт: ' + formatNumber(profile.score) + ' · с нами: ' + formatNumber(profile.days_with_bot) + ' дн.'));

    var chart = $('chart');
    chart.textContent = '';
    var series = Array.isArray(stats.series) ? stats.series : [];
    var maxVal = 1;
    series.forEach(function (d) {
      var total = (Number(d.joins) || 0) + (Number(d.fails) || 0);
      if (total > maxVal) maxVal = total;
    });
    series.forEach(function (d, idx) {
      var col = document.createElement('div');
      col.className = 'bar-col';
      col.title = d.label + ': вступил ' + (d.joins || 0) + ', ошибок ' + (d.fails || 0);
      var count = document.createElement('div');
      count.className = 'bar-count';
      count.textContent = (Number(d.joins) || 0) ? String(d.joins) : '';
      var bars = document.createElement('div');
      bars.className = 'bar-stack';
      var okBar = document.createElement('div');
      okBar.className = 'bar ok';
      if (Number(d.joins) > 0) okBar.style.height = Math.max(4, (Number(d.joins) / maxVal) * 100).toFixed(1) + '%';
      var failBar = document.createElement('div');
      failBar.className = 'bar fail';
      if (Number(d.fails) > 0) failBar.style.height = Math.max(4, (Number(d.fails) / maxVal) * 100).toFixed(1) + '%';
      bars.appendChild(okBar);
      bars.appendChild(failBar);
      var label = document.createElement('div');
      label.className = 'bar-label';
      label.textContent = (series.length > 10 && idx % 2 === 1) ? '' : d.label;
      col.appendChild(count);
      col.appendChild(bars);
      col.appendChild(label);
      chart.appendChild(col);
    });

    var b = $('broadcastStats');
    b.textContent = '';
    b.appendChild(kvRow('Чаты · запусков', formatNumber(chats.runs)));
    b.appendChild(kvRow('Чаты · отправлено', formatNumber(chats.sent)));
    b.appendChild(kvRow('Чаты · ошибок', formatNumber(chats.failed)));
    b.appendChild(kvRow('Чаты · последний запуск', chats.last_ts_text || '—'));
    b.appendChild(kvRow('ЛС · запусков', formatNumber(dm.runs)));
    b.appendChild(kvRow('ЛС · отправлено', formatNumber(dm.sent)));
    b.appendChild(kvRow('ЛС · ошибок', formatNumber(dm.failed)));
    b.appendChild(kvRow('ЛС · последний запуск', dm.last_ts_text || '—'));

    var ex = $('extraStats');
    ex.textContent = '';
    ex.appendChild(kvRow('Приглашено', formatNumber(ref.invited)));
    ex.appendChild(kvRow('Активировали', formatNumber(ref.activated)));
    ex.appendChild(kvRow('Баланс', formatMoney(ref.balance_usd)));
    ex.appendChild(kvRow('Всего заработано', formatMoney(ref.total_earned_usd)));
    ex.appendChild(kvRow('Серия бонусов', formatNumber(bonus.streak) + ' дн.'));
    ex.appendChild(kvRow('Бонусных часов', formatNumber(bonus.total_hours)));
    ex.appendChild(kvRow('Уровень', (profile.level || '—') + ' · ' + formatNumber(profile.score) + ' опыта'));
    ex.appendChild(kvRow('Последнее вступление', joins.last_ts_text || '—'));

    var tasks = Array.isArray(stats.active_tasks) ? stats.active_tasks : [];
    var tasksCard = $('tasksCard');
    var tasksList = $('tasksList');
    tasksList.textContent = '';
    if (tasks.length) {
      tasksCard.classList.remove('hidden');
      var names = { joins: 'Вступление', broadcast: 'Рассылка по чатам', dm: 'Рассылка в ЛС' };
      tasks.forEach(function (task) {
        tasksList.appendChild(kvRow(
          (names[task.kind] || task.kind) + ' · ' + task.phone,
          task.status + ' · ' + (task.done || 0) + '/' + (task.total || 0)
        ));
      });
    } else {
      tasksCard.classList.add('hidden');
    }
    var updated = new Date((Number(stats.generated_ts) || 0) * 1000);
    $('statsUpdated').textContent = 'Обновлено: ' + updated.toLocaleTimeString('ru-RU');
  }

  /* ---------- Network ---------- */
  async function loadState() {
    if (!TOKEN && !TG_INIT) { showNoAuth(''); return; }
    try {
      var res = await fetch('/api/state', { headers: authHeaders(), cache: 'no-store' });
      if (res.status === 401) {
        if (TG_INIT) {
          showNoAuth('Сессия Telegram устарела. Закрой мини-приложение и открой его заново.');
        } else {
          $('statusLine').textContent = 'Ссылка недействительна. Открой бота и запроси новую ссылку.';
          showToast('Ссылка недействительна. Открой бота и запроси новую ссылку.', 8000);
        }
        return;
      }
      var data = await res.json();
      if (!res.ok || !data.ok) throw new Error(data.message || 'state');
      applyWheelPayload(data);
    } catch (e) {
      $('statusLine').textContent = 'Не удалось загрузить колесо. Обнови страницу.';
      showToast('Ошибка загрузки. Проверь соединение и обнови страницу.', 5000);
    }
  }

  async function loadStats(silent) {
    if (!TOKEN && !TG_INIT) return;
    var btn = $('refreshStats');
    btn.disabled = true;
    if (!silent) $('statsUpdated').textContent = 'Загрузка…';
    try {
      var res = await fetch('/api/stats', { headers: authHeaders(), cache: 'no-store' });
      var data = await res.json();
      if (res.status === 401) throw new Error('unauthorized');
      if (!res.ok || !data.ok) throw new Error(data.message || 'stats');
      state.stats = data.stats;
      state.statsLoaded = true;
      renderStats(data.stats);
    } catch (e) {
      $('statsUpdated').textContent = 'Не удалось загрузить статистику';
      if (!silent) showToast('Не удалось загрузить статистику', 3500);
    } finally {
      btn.disabled = false;
    }
  }

  function switchTab(tab) {
    state.activeTab = tab === 'stats' ? 'stats' : 'wheel';
    var isStats = state.activeTab === 'stats';
    $('panel-wheel').classList.toggle('hidden', isStats);
    $('panel-stats').classList.toggle('hidden', !isStats);
    $('tabBtnWheel').classList.toggle('active', !isStats);
    $('tabBtnStats').classList.toggle('active', isStats);
    try {
      var url = new URL(window.location.href);
      url.searchParams.set('tab', state.activeTab);
      window.history.replaceState(null, '', url.toString());
    } catch (e) {}
    if (isStats) loadStats(false);
  }

  function copyPromoCode() {
    var code = $('promoCode').textContent || '';
    if (!code) return;
    function done() {
      var btn = $('copyPromo');
      btn.textContent = 'Скопировано ✓';
      setTimeout(function () { btn.textContent = 'Скопировать'; }, 1800);
    }
    function fallback() {
      try {
        var ta = document.createElement('textarea');
        ta.value = code;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        done();
      } catch (e) {
        showToast('Скопируй код вручную: ' + code, 4000);
      }
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(code).then(done).catch(fallback);
    } else {
      fallback();
    }
  }

  $('hubBtn').addEventListener('click', spinWheel);
  $('spinBtn').addEventListener('click', spinWheel);
  $('modalClose').addEventListener('click', closeModal);
  $('modalBackdrop').addEventListener('click', closeModal);
  $('copyPromo').addEventListener('click', copyPromoCode);
  $('tabBtnWheel').addEventListener('click', function () { switchTab('wheel'); });
  $('tabBtnStats').addEventListener('click', function () { switchTab('stats'); });
  $('refreshStats').addEventListener('click', function () { loadStats(false); });
  document.addEventListener('keydown', function (ev) {
    if (ev.key === 'Escape') closeModal();
  });

  initTelegramWebApp();
  setupCanvas();
  drawWheel(0);
  requestAnimationFrame(idleFrame);
  switchTab(state.activeTab);
  if (!TOKEN && !TG_INIT) {
    showNoAuth('');
  } else {
    loadState();
  }
  setInterval(updateTimer, 1000);
  setInterval(function () {
    if (state.activeTab === 'stats') loadStats(true);
  }, 30000);
})();
</script>
</body>
</html>
"""


def _web_json(payload: dict, status: int = 200):
    return web.json_response(
        payload,
        status=status,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _web_html(body: str, status: int = 200):
    return web.Response(
        text=body,
        status=status,
        content_type="text/html",
        charset="utf-8",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


def _web_token_candidates(request) -> List[str]:
    candidates = []
    for key in ("X-Web-Token", "X-Auth-Token"):
        value = request.headers.get(key)
        if value:
            candidates.append(str(value).strip())
    token = request.query.get("t")
    if token:
        candidates.append(str(token).strip())
    return candidates


def _web_request_uid(request) -> Optional[int]:
    init_data = str(request.headers.get("X-Telegram-Init-Data") or "").strip()
    if init_data:
        tg_user = validate_telegram_init_data(init_data)
        if tg_user:
            return int(tg_user["id"])
    for token in _web_token_candidates(request):
        uid = get_uid_by_web_token(token)
        if uid is not None:
            return uid
    return None


def _web_landing(error: str = "") -> str:
    block = ""
    if error:
        block = f'<div class="err">{html.escape(error)}</div>'
    return WEB_LANDING_TEMPLATE.replace("__ERROR_BLOCK__", block)


def _web_unauthorized():
    return _web_json(
        {
            "ok": False,
            "error": "unauthorized",
            "message": "Ссылка недействительна. Открой бота и запроси новую ссылку.",
        },
        401,
    )


async def web_handle_landing(request):
    token = str(request.query.get("t") or "").strip()
    if token:
        uid = await asyncio.to_thread(get_uid_by_web_token, token)
        if uid is not None:
            raise web.HTTPFound(f"/app?t={quote(token)}&tab=wheel")
    return _web_html(_web_landing())


async def web_handle_app(request):
    token = str(request.query.get("t") or "").strip()
    if token:
        uid = await asyncio.to_thread(get_uid_by_web_token, token)
        if uid is None:
            return _web_html(
                _web_landing(
                    "Ссылка недействительна или устарела. Открой Telegram-бот и нажми «🌐 Веб-версия», чтобы получить новую ссылку."
                )
            )
    # Without ?t= the page is the Telegram Mini App entry point:
    # Telegram adds initData to the URL hash and the page authenticates via it.
    tab = "stats" if request.query.get("tab") == "stats" else "wheel"
    body = WEB_APP_TEMPLATE.replace("__TOKEN__", html.escape(token, quote=True)).replace("__TAB__", tab)
    return _web_html(body)


async def web_handle_health(request):
    return _web_json({"ok": True, "service": "joinflow-web", "ts": now_ts()})


async def web_handle_state(request):
    uid = await asyncio.to_thread(_web_request_uid, request)
    if uid is None:
        return _web_unauthorized()
    payload = await asyncio.to_thread(wheel_public_payload, uid)
    return _web_json({"ok": True, **payload})


async def web_handle_spin(request):
    uid = await asyncio.to_thread(_web_request_uid, request)
    if uid is None:
        return _web_unauthorized()
    try:
        result = spin_wheel(uid)
    except RuntimeError as e:
        code = str(e)
        payload = await asyncio.to_thread(wheel_public_payload, uid)
        if code == "no_sub":
            return _web_json(
                {
                    "ok": False,
                    "error": "no_sub",
                    "message": "Колесо доступно с активной подпиской или в пробном периоде.",
                    "wheel": {"ok": True, **payload},
                },
                403,
            )
        if code == "cooldown":
            remaining = int(payload["state"]["remaining"])
            return _web_json(
                {
                    "ok": False,
                    "error": "cooldown",
                    "message": f"Следующее вращение будет доступно через {fmt_left(remaining)}",
                    "retry_after": remaining,
                    "wheel": {"ok": True, **payload},
                },
                429,
            )
        return _web_json(
            {"ok": False, "error": "spin_failed", "message": "Не удалось прокрутить колесо. Попробуй ещё раз."},
            400,
        )
    except Exception as e:
        print(f"[web] spin error uid={uid}: {e}", file=sys.stderr, flush=True)
        return _web_json(
            {"ok": False, "error": "server_error", "message": "Внутренняя ошибка сервера. Попробуй ещё раз."},
            500,
        )
    data = await asyncio.to_thread(wheel_spin_public_payload, uid, result)
    return _web_json({"ok": True, **data})


async def web_handle_stats(request):
    uid = await asyncio.to_thread(_web_request_uid, request)
    if uid is None:
        return _web_unauthorized()
    try:
        stats = await asyncio.to_thread(user_stats_summary, uid)
    except Exception as e:
        print(f"[web] stats error uid={uid}: {e}", file=sys.stderr, flush=True)
        return _web_json(
            {"ok": False, "error": "server_error", "message": "Не удалось получить статистику."},
            500,
        )
    return _web_json({"ok": True, "stats": stats})


def create_web_app():
    app = web.Application(client_max_size=64 * 1024)
    app.router.add_get("/", web_handle_landing)
    app.router.add_get("/app", web_handle_app)
    app.router.add_get("/health", web_handle_health)
    app.router.add_get("/api/state", web_handle_state)
    app.router.add_post("/api/spin", web_handle_spin)
    app.router.add_get("/api/stats", web_handle_stats)
    return app


async def start_web_server(host: Optional[str] = None, port: Optional[int] = None):
    bind_host = host or WEB_HOST
    bind_port = int(port if port is not None else WEB_PORT)
    app = create_web_app()
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, bind_host, bind_port)
    await site.start()
    print(f"[web] JoinFlow web UI: {web_base_url()} (bind {bind_host}:{bind_port})", flush=True)
    return runner


CLOUDFLARE_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
LOCALHOSTRUN_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9]+\.(?:app\.)?lhr\.life")
TUNNELMOLE_TUNNEL_URL_RE = re.compile(
    r"https://(?!(?:dashboard|www)\.)[a-z0-9-]+\.tunnelmole\.(?:net|com)"
)
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_active_tunnel_proc = None


def parse_cloudflare_tunnel_url(text: str) -> str:
    match = CLOUDFLARE_TUNNEL_URL_RE.search(str(text or ""))
    return match.group(0) if match else ""


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", str(text or ""))


def parse_localhostrun_tunnel_url(text: str) -> str:
    match = LOCALHOSTRUN_TUNNEL_URL_RE.search(strip_ansi(text))
    return match.group(0) if match else ""


def parse_tunnelmole_tunnel_url(text: str) -> str:
    match = TUNNELMOLE_TUNNEL_URL_RE.search(strip_ansi(text))
    return match.group(0) if match else ""


def node_binary_path() -> str:
    custom = os.getenv("NODE_BIN", "").strip()
    if custom:
        return custom
    found = shutil.which("node")
    if found:
        return found
    if os.name == "nt":
        for base_dir in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            candidate = os.path.join(base_dir, "nodejs", "node.exe")
            if os.path.isfile(candidate):
                return candidate
    return "node"


def tunnelmole_js_path() -> str:
    custom = os.getenv("TUNNELMOLE_JS", "").strip()
    if custom:
        return custom
    return os.path.join(
        BASE,
        "tools",
        "tunnelmole",
        "node_modules",
        "tunnelmole",
        "dist",
        "bin",
        "tunnelmole.js",
    )


def cloudflared_binary_path() -> str:
    custom = os.getenv("CLOUDFLARED_BIN", "").strip()
    if custom:
        return custom
    filename = "cloudflared.exe" if os.name == "nt" else "cloudflared"
    return os.path.join(BASE, "bin", filename)


def ssh_binary_path() -> str:
    custom = os.getenv("SSH_BIN", "").strip()
    if custom:
        return custom
    if os.name == "nt":
        windir = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = os.path.join(windir, "System32", "OpenSSH", "ssh.exe")
        if os.path.isfile(candidate):
            return candidate
    return "ssh"


async def check_public_health(base_url: str, timeout: float = 10.0) -> bool:
    base_url = str(base_url or "").rstrip("/")
    if not base_url.startswith("https://"):
        return False
    try:
        client_timeout = aiohttp.ClientTimeout(total=timeout)
        async with aiohttp.ClientSession(timeout=client_timeout) as session:
            async with session.get(base_url + "/health") as resp:
                if resp.status != 200:
                    return False
                data = await resp.json(content_type=None)
                return bool(isinstance(data, dict) and data.get("ok"))
    except Exception:
        return False


async def wait_public_health(base_url: str, timeout: float = 40.0, interval: float = 2.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout)
    while loop.time() < deadline:
        remaining = max(3.0, deadline - loop.time())
        if await check_public_health(base_url, timeout=min(12.0, remaining)):
            return True
        await asyncio.sleep(interval)
    return False


async def activate_public_url(url: str, source: str = "tunnel", wait_seconds: float = 40.0) -> bool:
    """Publish a working HTTPS base URL and switch the bot menu to the Mini App."""
    global WEB_PUBLIC_URL, WEB_PUBLIC_READY
    url = str(url or "").rstrip("/")
    if not url.startswith("https://"):
        return False
    if not await wait_public_health(url, timeout=wait_seconds):
        print(f"[tunnel] {source}: {url} не отвечает", file=sys.stderr, flush=True)
        return False
    WEB_PUBLIC_URL = url
    WEB_PUBLIC_READY = True
    print(f"[tunnel] {source}: {url} — готово", flush=True)
    try:
        await setup_menu_commands()
    except Exception as e:
        print(f"[tunnel] Не удалось обновить кнопку меню: {e}", file=sys.stderr, flush=True)
    return True


async def start_cloudflare_quick_tunnel(timeout: float = 45.0):
    """Run a free Cloudflare Quick Tunnel. Returns (process, url) or (None, "")."""
    binary = cloudflared_binary_path()
    if not os.path.isfile(binary):
        print(f"[tunnel] Не найден cloudflared: {binary}", file=sys.stderr, flush=True)
        return None, ""
    local_url = f"http://127.0.0.1:{WEB_PORT}"
    args = [binary, "tunnel", "--url", local_url, "--no-autoupdate"]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
    except Exception as e:
        print(f"[tunnel] Не удалось запустить cloudflared: {e}", file=sys.stderr, flush=True)
        return None, ""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout)
    found_url = ""
    tail = []
    while loop.time() < deadline:
        remaining = max(0.1, deadline - loop.time())
        try:
            raw = await asyncio.wait_for(proc.stderr.readline(), timeout=remaining)
        except asyncio.TimeoutError:
            break
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").strip()
        if line:
            tail.append(line)
            if len(tail) > 8:
                tail.pop(0)
        url = parse_cloudflare_tunnel_url(line)
        if url:
            found_url = url
            break
    if not found_url:
        try:
            proc.terminate()
        except Exception:
            pass
        print(
            f"[tunnel] cloudflared не выдал URL за {int(timeout)} с: {' | '.join(tail[-3:])}",
            file=sys.stderr,
            flush=True,
        )
        return None, ""

    async def _drain_stderr():
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
        except Exception:
            pass
        code = await proc.wait()
        print(f"[tunnel] cloudflared остановлен (код {code})", file=sys.stderr, flush=True)

    asyncio.create_task(_drain_stderr())
    return proc, found_url


async def start_localhostrun_tunnel(timeout: float = 45.0):
    """Free HTTPS tunnel through localhost.run (SSH, no account).

    Returns (process, url) or (None, "").
    """
    ssh = ssh_binary_path()
    args = [
        ssh,
        "-T",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=NUL" if os.name == "nt" else "UserKnownHostsFile=/dev/null",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "BatchMode=yes",
        "-R", f"80:127.0.0.1:{WEB_PORT}",
        "nokey@localhost.run",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=creationflags,
        )
    except Exception as e:
        print(f"[tunnel] Не удалось запустить ssh для localhost.run: {e}", file=sys.stderr, flush=True)
        return None, ""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout)
    found_url = ""
    tail = []
    while loop.time() < deadline:
        remaining = max(0.1, deadline - loop.time())
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
        except asyncio.TimeoutError:
            break
        if not raw:
            break
        line = strip_ansi(raw.decode("utf-8", errors="replace")).strip()
        if line:
            tail.append(line)
            if len(tail) > 12:
                tail.pop(0)
        url = parse_localhostrun_tunnel_url(line)
        if url:
            found_url = url
            break
    if not found_url:
        try:
            proc.terminate()
        except Exception:
            pass
        print(
            f"[tunnel] localhost.run не выдал URL за {int(timeout)} с: {' | '.join(tail[-3:])}",
            file=sys.stderr,
            flush=True,
        )
        return None, ""
    return proc, found_url


async def start_tunnelmole_tunnel(timeout: float = 45.0):
    """Free HTTPS tunnel through Tunnelmole (Node.js CLI, no account).

    Returns (process, url) or (None, "").
    """
    js = tunnelmole_js_path()
    if not os.path.isfile(js):
        print(f"[tunnel] Не найден tunnelmole: {js}", file=sys.stderr, flush=True)
        return None, ""
    node = node_binary_path()
    args = [node, js, str(WEB_PORT)]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=creationflags,
        )
    except Exception as e:
        print(f"[tunnel] Не удалось запустить tunnelmole: {e}", file=sys.stderr, flush=True)
        return None, ""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + float(timeout)
    found_url = ""
    tail = []
    while loop.time() < deadline:
        remaining = max(0.1, deadline - loop.time())
        try:
            raw = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
        except asyncio.TimeoutError:
            break
        if not raw:
            break
        line = strip_ansi(raw.decode("utf-8", errors="replace")).strip()
        if line:
            tail.append(line)
            if len(tail) > 12:
                tail.pop(0)
        url = parse_tunnelmole_tunnel_url(line)
        if url:
            found_url = url
            break
    if not found_url:
        try:
            proc.terminate()
        except Exception:
            pass
        print(
            f"[tunnel] tunnelmole не выдал URL за {int(timeout)} с: {' | '.join(tail[-3:])}",
            file=sys.stderr,
            flush=True,
        )
        return None, ""
    return proc, found_url


async def _drain_process_output(proc):
    try:
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
    except Exception:
        pass


async def _tunnel_health_loop(proc, url: str, interval: float = 60.0, misses_limit: int = 3):
    url = str(url or "").rstrip("/")
    if not url:
        return
    misses = 0
    while True:
        await asyncio.sleep(interval)
        ok = await check_public_health(url, timeout=15.0)
        if ok:
            misses = 0
            continue
        misses += 1
        print(f"[tunnel] tunnelmole health fail {misses}/{misses_limit}", file=sys.stderr, flush=True)
        if misses >= misses_limit:
            print("[tunnel] tunnelmole не отвечает — перезапуск", file=sys.stderr, flush=True)
            try:
                proc.terminate()
            except Exception:
                pass
            return


async def _watch_tunnelmole(proc, url: str = ""):
    """Wait until tunnelmole exits or its public URL stops answering."""
    reader = asyncio.create_task(_drain_process_output(proc))
    health = asyncio.create_task(_tunnel_health_loop(proc, url))
    try:
        await asyncio.wait({reader, health}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (reader, health):
            if not task.done():
                task.cancel()
    code = await proc.wait()
    print(f"[tunnel] tunnelmole остановлен (код {code})", file=sys.stderr, flush=True)


async def _watch_localhostrun(proc, initial_url: str):
    """Keep reading ssh output: localhost.run can rotate the free domain."""
    current = initial_url
    try:
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            text = strip_ansi(raw.decode("utf-8", errors="replace"))
            match = LOCALHOSTRUN_TUNNEL_URL_RE.search(text)
            if match and match.group(0) != current:
                current = match.group(0)
                print(f"[tunnel] localhost.run новый адрес: {current}", flush=True)
                await activate_public_url(current, "localhost.run")
    except Exception:
        pass
    code = await proc.wait()
    print(f"[tunnel] localhost.run остановлен (код {code})", file=sys.stderr, flush=True)


async def _run_tunnel_once() -> bool:
    """Try providers once. Returns True if a tunnel was activated and later exited."""
    global _active_tunnel_proc, WEB_PUBLIC_READY
    provider = WEB_TUNNEL_PROVIDER
    WEB_PUBLIC_READY = False
    if provider in {"cloudflare", "auto"}:
        try:
            proc, url = await start_cloudflare_quick_tunnel()
        except Exception as e:
            proc, url = None, ""
            print(f"[tunnel] Ошибка cloudflared: {e}", file=sys.stderr, flush=True)
        if proc is not None and url:
            _active_tunnel_proc = proc
            print(f"[tunnel] Cloudflare Quick Tunnel: {url}", flush=True)
            if await activate_public_url(url, "cloudflare", wait_seconds=30.0):
                await proc.wait()
                print("[tunnel] cloudflared завершился", file=sys.stderr, flush=True)
                return True
            try:
                proc.terminate()
            except Exception:
                pass
    if provider in {"tunnelmole", "auto"}:
        try:
            proc, url = await start_tunnelmole_tunnel()
        except Exception as e:
            proc, url = None, ""
            print(f"[tunnel] Ошибка tunnelmole: {e}", file=sys.stderr, flush=True)
        if proc is not None and url:
            _active_tunnel_proc = proc
            print(f"[tunnel] tunnelmole: {url}", flush=True)
            watcher = asyncio.create_task(_watch_tunnelmole(proc, url))
            if await activate_public_url(url, "tunnelmole"):
                await watcher
                return True
            try:
                proc.terminate()
            except Exception:
                pass
    if provider in {"localhostrun", "auto"}:
        try:
            proc, url = await start_localhostrun_tunnel()
        except Exception as e:
            proc, url = None, ""
            print(f"[tunnel] Ошибка localhost.run: {e}", file=sys.stderr, flush=True)
        if proc is not None and url:
            _active_tunnel_proc = proc
            print(f"[tunnel] localhost.run: {url}", flush=True)
            watcher = asyncio.create_task(_watch_localhostrun(proc, url))
            if await activate_public_url(url, "localhost.run"):
                await watcher
                return True
            try:
                proc.terminate()
            except Exception:
                pass
    print(f"[tunnel] Не удалось поднять публичный туннель (провайдер: {provider})", file=sys.stderr, flush=True)
    return False


async def run_tunnel_supervisor():
    """Keep a public HTTPS tunnel alive: restart it after drops or failed starts."""
    global _active_tunnel_proc, WEB_PUBLIC_READY
    failures = 0
    while True:
        try:
            was_active = await _run_tunnel_once()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"[tunnel] Ошибка супервизора: {e}", file=sys.stderr, flush=True)
            was_active = False
        _active_tunnel_proc = None
        if was_active:
            WEB_PUBLIC_READY = False
            failures = 0
            delay = 5
        else:
            failures += 1
            delay = min(60, 10 * failures)
        print(f"[tunnel] Перезапуск туннеля через {delay} с", file=sys.stderr, flush=True)
        await asyncio.sleep(delay)


async def setup_menu_commands():
    await bot.set_my_commands([BotCommand(command="start", description="Открыть меню")])
    mini_url = web_mini_app_url("wheel") if WEB_ENABLED else ""
    if mini_url:
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="🎡 Колесо",
                    web_app=WebAppInfo(url=mini_url),
                )
            )
            print(f"[web] Mini App menu button: {mini_url}", flush=True)
            return
        except Exception as e:
            print(f"[web] Не удалось установить кнопку Mini App: {e}", file=sys.stderr, flush=True)
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не задан. Добавь его в файл .env рядом с main.py.")
    init_db()
    await restore_scheduled_broadcasts()
    web_runner = None
    if WEB_ENABLED:
        try:
            web_runner = await start_web_server()
        except Exception as e:
            print(f"[web] Не удалось запустить веб-сервер на {WEB_HOST}:{WEB_PORT}: {e}", file=sys.stderr, flush=True)
        if web_runner is not None and WEB_TUNNEL_AUTOSTART and not web_is_public_https():
            asyncio.create_task(run_tunnel_supervisor())
    await setup_menu_commands()
    asyncio.create_task(stats_live_loop())
    asyncio.create_task(payments_loop())
    asyncio.create_task(engagement_loop())
    asyncio.create_task(prewarm_wheel_animations())
    try:
        await dp.start_polling(bot)
    finally:
        tunnel_proc = _active_tunnel_proc
        if tunnel_proc is not None:
            try:
                tunnel_proc.terminate()
                await asyncio.wait_for(tunnel_proc.wait(), timeout=5)
            except Exception:
                try:
                    tunnel_proc.kill()
                except Exception:
                    pass
        if web_runner is not None:
            try:
                await web_runner.cleanup()
            except Exception:
                pass


if __name__ == "__main__":
    with single_instance_lock():
        asyncio.run(main())
