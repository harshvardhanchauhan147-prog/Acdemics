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

USER = None          # userbot client (register() mein set hota hai)
GEN = {}             # user_id -> /genlink session
DL_WAIT = set()      # owner ne /download bola, link ka wait hai

LINK_RE = re.compile(r"t\.me/(c/)?([A-Za-z0-9_]+)((?:/\d+)+)")


def is_owner(uid):
    return uid == config.OWNER_ID


async def safe(fn, *args, **kwargs):
    """FloodWait aaye to ruk ke dobara try karta hai."""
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
    await m.reply_text(
        "Namaste! 👋\n\n"
        "/genlink - files bhejke apna link banao\n"
        "/mylinks - apni links dekho\n"
        "/dellink <code> - link delete karo"
    )


async def deliver(client, m, code):
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text("Ye link galat hai ya delete ho chuka hai.")
    await m.reply_text(f"{len(doc['ids'])} item bhej raha hu...")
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
            log.warning("copy fail %s: %s", mid, e)
        await asyncio.sleep(config.SEND_DELAY)


# -------------------------------------------------------------- /genlink
async def genlink_cmd(client, m):
    uid = m.from_user.id
    await db.add_user(uid)
    if await db.is_banned(uid):
        return
    if not is_owner(uid):
        if await db.links_today(uid) >= config.DAILY_LINK_LIMIT:
            return await m.reply_text("Aaj ki link limit poori ho gayi. Kal try karo.")
    DL_WAIT.discard(uid)
    old = GEN.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    GEN[uid] = {"ids": [], "status": None, "task": None, "last": time.time()}
    await m.reply_text(
        "Ab jo bhi bhejna hai bhejo: file, photo, video, sticker, text, kuch bhi.\n"
        f"Ek link mein max {config.MAX_ITEMS} items.\n\n"
        "Bhejne ke baad **Create Link** dabana."
    )


async def add_item(client, m):
    uid = m.from_user.id
    s = GEN[uid]
    if time.time() - s["last"] > config.SESSION_TIMEOUT:
        GEN.pop(uid, None)
        return await m.reply_text("Session expire ho gaya. /genlink dobara chalao.")
    s["last"] = time.time()

    if len(s["ids"]) >= config.MAX_ITEMS:
        return await m.reply_text(
            f"Limit ({config.MAX_ITEMS}) poori ho gayi. Ab Create Link dabao."
        )
    try:
        copied = await safe(
            client.copy_message, config.STORAGE_CHAT_ID, m.chat.id, m.id
        )
    except Exception as e:
        log.warning("store fail: %s", e)
        return await m.reply_text("Ye item save nahi ho paya, dobara bhejo.")
    s["ids"].append(copied.id)

    if s["task"]:
        s["task"].cancel()
    s["task"] = asyncio.create_task(update_status(m, uid))


async def update_status(m, uid):
    try:
        await asyncio.sleep(1.2)  # items ek saath aaye to ek hi status dikhe
    except asyncio.CancelledError:
        return
    s = GEN.get(uid)
    if not s:
        return
    n = len(s["ids"])
    text = (
        f"✅ {n} item received ({config.MAX_ITEMS} max)\n\n"
        "Aur add karna hai to aur bhejo, ya link banane ke liye neeche button dabao."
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
        return await q.answer("Pehle kuch bhejo.", show_alert=True)
    if s["task"]:
        s["task"].cancel()
    code = await db.create_link(uid, s["ids"])
    n = len(s["ids"])
    GEN.pop(uid, None)
    me = await client.get_me()
    await q.message.edit_text(
        f"✅ Link ban gaya ({n} items):\n\nhttps://t.me/{me.username}?start={code}"
    )


async def gl_cancel(client, q):
    s = GEN.pop(q.from_user.id, None)
    if s and s["task"]:
        s["task"].cancel()
    await q.message.edit_text("Cancel ho gaya.")


# ------------------------------------------------- mylinks / dellink
async def mylinks_cmd(client, m):
    uid = m.from_user.id
    if await db.is_banned(uid):
        return
    items = await db.user_links(uid)
    if not items:
        return await m.reply_text("Abhi tak koi link nahi banayi.")
    me = await client.get_me()
    lines = [
        f"{i}. {len(d['ids'])} items\nhttps://t.me/{me.username}?start={d['_id']}"
        for i, d in enumerate(items, 1)
    ]
    await m.reply_text("Tumhari links:\n\n" + "\n\n".join(lines))


async def dellink_cmd(client, m):
    uid = m.from_user.id
    if await db.is_banned(uid):
        return
    if len(m.command) < 2:
        return await m.reply_text("Use: /dellink <code ya poori link>")
    code = m.command[1].split("start=")[-1]
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text("Link nahi mili.")
    if doc["owner"] != uid and not is_owner(uid):
        return await m.reply_text("Ye link tumhari nahi hai.")
    await db.delete_link(code)
    try:
        await client.delete_messages(config.STORAGE_CHAT_ID, doc["ids"])
    except Exception as e:
        log.warning("storage delete fail: %s", e)
    await m.reply_text("Link delete ho gayi.")


# ------------------------------------------------------- owner: download
async def download_cmd(client, m):
    GEN.pop(m.from_user.id, None)
    if len(m.command) > 1:
        return await run_download(client, m, m.command[1])
    DL_WAIT.add(m.from_user.id)
    await m.reply_text("Post ka link bhejo (t.me/... wala).")


async def run_download(client, m, text):
    mt = LINK_RE.search(text)
    if not mt:
        return await m.reply_text("Link samajh nahi aaya. t.me/... wala post link bhejo.")
    is_private, name, tail = mt.group(1), mt.group(2), mt.group(3)
    msg_id = int(tail.strip("/").split("/")[-1])
    chat = int("-100" + name) if is_private else name

    status = await m.reply_text("Download ho raha hai...")
    folder = os.path.join(config.DOWNLOAD_DIR, uuid.uuid4().hex) + os.sep
    try:
        src = await safe(USER.get_messages, chat, msg_id)
        if not src or src.empty:
            raise ValueError("Message nahi mila. Userbot account us channel ka member hai?")
        await send_to_target(src, folder)
        await status.edit_text("✅ Ho gaya. Check kar lo.")
    except Exception as e:
        log.exception("download fail")
        await status.edit_text(f"❌ Fail: {e}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def send_to_target(src, folder):
    tgt = config.DOWNLOAD_TARGET
    if not src.media:
        if src.text:
            return await safe(USER.send_message, tgt, src.text.html)
        raise ValueError("Is message mein kuch download karne layak nahi hai.")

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
        return await m.reply_text("Use: /ban <user_id>")
    await db.set_ban(int(m.command[1]), True)
    await m.reply_text("Banned.")


async def unban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text("Use: /unban <user_id>")
    await db.set_ban(int(m.command[1]), False)
    await m.reply_text("Unbanned.")


async def stats_cmd(client, m):
    u, l, f = await db.stats()
    await m.reply_text(f"Users: {u}\nLinks: {l}\nFiles: {f}")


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
