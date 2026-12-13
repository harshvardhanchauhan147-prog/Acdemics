import asyncio
import logging
import os
import re
import shutil
import time
import uuid

from pyrogram import filters
from pyrogram.errors import FloodWait, InputUserDeactivated, UserIsBlocked
from pyrogram.handlers import CallbackQueryHandler, MessageHandler
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
import db

log = logging.getLogger(__name__)

USER = None          # userbot client (set in register())
GEN = {}             # user_id -> active /genlink session
DL_WAIT = set()      # owner ran /download and we are waiting for the link

LINK_RE = re.compile(r"t\.me/(c/)?([A-Za-z0-9_]+)((?:/\d+)+)")

WELCOME = (
    "👋 **Welcome, {name}!**\n\n"
    "I turn your files into a single shareable link.\n"
    "Send me photos, videos, documents, stickers or text, and I'll give you "
    "one link. Anyone who opens it receives everything right here in this chat.\n\n"
    "✨ **How it works**\n"
    "1️⃣ Send /genlink\n"
    "2️⃣ Send up to {max_items} items\n"
    "3️⃣ Tap **Create Link** and share it\n\n"
    "📋 **Commands**\n"
    "/genlink - Create a new link\n"
    "/mylinks - View your links\n"
    "/dellink CODE - Delete one of your links"
)

OWNER_HELP = (
    "\n\n🔐 **Owner commands**\n"
    "/download LINK - Save a post from a restricted channel\n"
    "/ban USER_ID - Ban a user\n"
    "/unban USER_ID - Unban a user\n"
    "/stats - Users, links and files count"
)


def is_owner(uid):
    return uid == config.OWNER_ID


def clean_name(user):
    name = (user.first_name or "there").strip()
    for ch in "*_`[]<>":
        name = name.replace(ch, "")
    return name or "there"


async def safe(fn, *args, **kwargs):
    """Retries automatically when Telegram asks us to wait (FloodWait)."""
    while True:
        try:
            return await fn(*args, **kwargs)
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)


# ---------------------------------------------------------------- /start
async def start_cmd(client, m):
    uid = m.from_user.id
    await db.add_user(uid)
    if await db.is_banned(uid):
        return
    if len(m.command) > 1:
        return await deliver(client, m, m.command[1])
    text = WELCOME.format(name=clean_name(m.from_user), max_items=config.MAX_ITEMS)
    if is_owner(uid):
        text += OWNER_HELP
    await m.reply_text(text)


async def deliver(client, m, code):
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text("❌ This link is invalid or has been deleted.")
    total = len(doc["ids"])
    await m.reply_text(f"📦 Sending {total} item{'s' if total != 1 else ''}...")
    for mid in doc["ids"]:
        try:
            await safe(
                client.copy_message,
                m.chat.id,
                config.STORAGE_CHAT_ID,
                mid,
                protect_content=config.PROTECT_CONTENT,
            )
        except (UserIsBlocked, InputUserDeactivated):
            return
        except Exception as e:
            log.warning("copy failed %s: %s", mid, e)
        await asyncio.sleep(config.SEND_DELAY)


# -------------------------------------------------------------- /genlink
async def genlink_cmd(client, m):
    uid = m.from_user.id
    await db.add_user(uid)
    if await db.is_banned(uid):
        return
    if not is_owner(uid):
        if await db.links_today(uid) >= config.DAILY_LINK_LIMIT:
            return await m.reply_text(
                "⚠️ You've reached today's link limit. Please try again tomorrow."
            )
    DL_WAIT.discard(uid)
    old = GEN.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    GEN[uid] = {"ids": [], "status": None, "task": None, "last": time.time()}
    await m.reply_text(
        "📤 **Send me what you want to share.**\n\n"
        "Files, photos, videos, stickers, text - anything works.\n"
        f"You can add up to {config.MAX_ITEMS} items per link.\n\n"
        "When you're done, tap **Create Link**."
    )


async def add_item(client, m):
    uid = m.from_user.id
    s = GEN[uid]
    if time.time() - s["last"] > config.SESSION_TIMEOUT:
        GEN.pop(uid, None)
        return await m.reply_text("⏳ Your session expired. Send /genlink to start again.")
    s["last"] = time.time()

    if len(s["ids"]) >= config.MAX_ITEMS:
        return await m.reply_text(
            f"⚠️ Limit reached ({config.MAX_ITEMS} items). Tap **Create Link** to continue."
        )
    try:
        copied = await safe(
            client.copy_message, config.STORAGE_CHAT_ID, m.chat.id, m.id
        )
    except Exception as e:
        log.warning("store failed: %s", e)
        return await m.reply_text("❌ I couldn't save that item. Please send it again.")
    s["ids"].append(copied.id)

    if s["task"]:
        s["task"].cancel()
    s["task"] = asyncio.create_task(update_status(m, uid))


async def update_status(m, uid):
    try:
        await asyncio.sleep(1.2)  # batch items sent together into one status
    except asyncio.CancelledError:
        return
    s = GEN.get(uid)
    if not s:
        return
    n = len(s["ids"])
    text = (
        f"✅ **{n}** item{'s' if n != 1 else ''} received (max {config.MAX_ITEMS})\n\n"
        "Send more to add them, or tap **Create Link** below."
    )
    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("🔗 Create Link", callback_data="gl_create")],
            [InlineKeyboardButton("❌ Cancel", callback_data="gl_cancel")],
        ]
    )
    if s["status"]:
        try:
            await s["status"].delete()
        except Exception:
            pass
    s["status"] = await m.reply_text(text, reply_markup=kb)


async def gl_create(client, q):
    uid = q.from_user.id
    s = GEN.get(uid)
    if not s or not s["ids"]:
        return await q.answer("Send something first.", show_alert=True)
    if s["task"]:
        s["task"].cancel()
    code = await db.create_link(uid, s["ids"])
    n = len(s["ids"])
    GEN.pop(uid, None)
    me = await client.get_me()
    await q.message.edit_text(
        f"🎉 **Your link is ready!** ({n} item{'s' if n != 1 else ''})\n\n"
        f"https://t.me/{me.username}?start={code}"
    )


async def gl_cancel(client, q):
    s = GEN.pop(q.from_user.id, None)
    if s and s["task"]:
        s["task"].cancel()
    await q.message.edit_text("🚫 Cancelled.")


# ------------------------------------------------- mylinks / dellink
async def mylinks_cmd(client, m):
    uid = m.from_user.id
    if await db.is_banned(uid):
        return
    items = await db.user_links(uid)
    if not items:
        return await m.reply_text("You haven't created any links yet. Try /genlink.")
    me = await client.get_me()
    lines = [
        f"{i}. {len(d['ids'])} item{'s' if len(d['ids']) != 1 else ''}\n"
        f"https://t.me/{me.username}?start={d['_id']}"
        for i, d in enumerate(items, 1)
    ]
    await m.reply_text("🔗 **Your links**\n\n" + "\n\n".join(lines))


async def dellink_cmd(client, m):
    uid = m.from_user.id
    if await db.is_banned(uid):
        return
    if len(m.command) < 2:
        return await m.reply_text("Usage: /dellink CODE (or the full link)")
    code = m.command[1].split("start=")[-1]
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text("❌ Link not found.")
    if doc["owner"] != uid and not is_owner(uid):
        return await m.reply_text("⛔ This link doesn't belong to you.")
    await db.delete_link(code)
    try:
        await client.delete_messages(config.STORAGE_CHAT_ID, doc["ids"])
    except Exception as e:
        log.warning("storage delete failed: %s", e)
    await m.reply_text("🗑 Link deleted.")


# ------------------------------------------------------- owner: download
async def download_cmd(client, m):
    GEN.pop(m.from_user.id, None)
    if len(m.command) > 1:
        return await run_download(client, m, m.command[1])
    DL_WAIT.add(m.from_user.id)
    await m.reply_text("📥 Send me the post link (a t.me/... link).")


async def run_download(client, m, text):
    mt = LINK_RE.search(text)
    if not mt:
        return await m.reply_text("❌ I couldn't read that link. Send a t.me/... post link.")
    is_private, name, tail = mt.group(1), mt.group(2), mt.group(3)
    msg_id = int(tail.strip("/").split("/")[-1])
    chat = int("-100" + name) if is_private else name

    status = await m.reply_text("⏬ Downloading...")
    folder = os.path.join(config.DOWNLOAD_DIR, uuid.uuid4().hex) + os.sep
    try:
        src = await safe(USER.get_messages, chat, msg_id)
        if not src or src.empty:
            raise ValueError("Message not found. Is the userbot account a member of that chat?")
        await send_to_target(src, folder)
        await status.edit_text("✅ Done! Check your Saved Messages.")
    except Exception as e:
        log.exception("download failed")
        await status.edit_text(f"❌ Failed: {e}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def send_to_target(src, folder):
    tgt = config.DOWNLOAD_TARGET
    if not src.media:
        if src.text:
            return await safe(USER.send_message, tgt, src.text.html)
        raise ValueError("There is nothing to download in that message.")

    caption = src.caption.html if src.caption else None
    path = await USER.download_media(src, file_name=folder)
    kind = src.media.value
    senders = {
        "photo": USER.send_photo,
        "video": USER.send_video,
        "audio": USER.send_audio,
        "voice": USER.send_voice,
        "animation": USER.send_animation,
        "video_note": USER.send_video_note,
        "sticker": USER.send_sticker,
    }
    if kind in ("sticker", "video_note"):
        return await safe(senders[kind], tgt, path)
    if kind in senders:
        return await safe(senders[kind], tgt, path, caption=caption)
    await safe(USER.send_document, tgt, path, caption=caption)


# ------------------------------------------------------------- collector
async def collect(client, m):
    uid = m.from_user.id
    if await db.is_banned(uid):
        return
    if uid in GEN:
        return await add_item(client, m)
    if is_owner(uid) and uid in DL_WAIT:
        DL_WAIT.discard(uid)
        return await run_download(client, m, m.text or "")


async def _active(_, __, m):
    if not m.from_user or m.service:
        return False
    if m.text and m.text.startswith("/"):
        return False
    return m.from_user.id in GEN or m.from_user.id in DL_WAIT


# ------------------------------------------------------------ owner admin
async def ban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text("Usage: /ban USER_ID")
    await db.set_ban(int(m.command[1]), True)
    await m.reply_text("🚫 User banned.")


async def unban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text("Usage: /unban USER_ID")
    await db.set_ban(int(m.command[1]), False)
    await m.reply_text("✅ User unbanned.")


async def stats_cmd(client, m):
    u, l, f = await db.stats()
    await m.reply_text(f"📊 **Stats**\n\nUsers: {u}\nLinks: {l}\nFiles: {f}")


# --------------------------------------------------------------- register
def register(bot, user):
    global USER
    USER = user
    priv = filters.private
    owner = filters.user(config.OWNER_ID)

    add = bot.add_handler
    add(MessageHandler(start_cmd, filters.command("start") & priv))
    add(MessageHandler(genlink_cmd, filters.command("genlink") & priv))
    add(MessageHandler(mylinks_cmd, filters.command("mylinks") & priv))
    add(MessageHandler(dellink_cmd, filters.command("dellink") & priv))
    add(MessageHandler(download_cmd, filters.command("download") & priv & owner))
    add(MessageHandler(ban_cmd, filters.command("ban") & priv & owner))
    add(MessageHandler(unban_cmd, filters.command("unban") & priv & owner))
    add(MessageHandler(stats_cmd, filters.command("stats") & priv & owner))
    add(MessageHandler(collect, priv & filters.create(_active)), group=1)
    add(CallbackQueryHandler(gl_create, filters.regex("^gl_create$")))
    add(CallbackQueryHandler(gl_cancel, filters.regex("^gl_cancel$")))
