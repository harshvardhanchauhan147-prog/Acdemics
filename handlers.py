import asyncio
import html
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
from common import (
    BC_WAIT,
    JOIN_TEXT,
    MEMBER_CACHE,
    full_name,
    get_hash,
    is_member,
    is_owner,
    join_rows,
    mention,
    s,
    safe,
    send_buttons,
    send_linked,
    send_welcome,
    spawn,
)
from emojis import em

log = logging.getLogger(__name__)

USER = None          # userbot client (None when it could not start)
GEN = {}             # owner's active /genlink session
DL_WAIT = set()      # owner ran /download and we are waiting for the link

LINK_RE = re.compile(r"t\.me/(c/)?([A-Za-z0-9_]+)((?:/\d+)+)")
# Bot deep links: t.me/SomeBot?start=PAYLOAD (or tg://resolve?domain=SomeBot&start=PAYLOAD)
BOT_LINK_RE = re.compile(
    r"(?:t\.me/|tg://resolve\?domain=)([A-Za-z][A-Za-z0-9_]{3,})[?&]start=([A-Za-z0-9_\-]+)",
    re.I,
)
DOWNLOADABLE = {"document", "video", "audio", "voice", "photo", "animation", "video_note", "sticker"}
POLL = 2             # seconds between checks for new messages from the bot
FIRST_WAIT = 20      # how long to wait for the bot's first reply
IDLE = 8             # stop when the bot has been quiet for this long
MAX_MESSAGES = 300   # safety cap on how many bot messages one download will read
BOT_DL_RUNNING = False


# ------------------------------------------- remember users who interact
async def track_user(client, update):
    """Saves name and access hash the first time we see a user, so their name can be
    clickable later. Runs next to the normal handlers and never blocks them."""
    user = update.from_user
    if not user or user.is_bot:
        return
    uid = user.id
    if uid in db.NAMED or db.is_banned(uid):
        return
    ah = await get_hash(client, uid)
    if ah is not None:
        spawn(db.save_name(uid, full_name(user), ah))


# ---------------------------------------------------- /start (public)
async def start_cmd(client, m):
    uid = m.from_user.id
    if db.is_banned(uid):
        return
    name = full_name(m.from_user)
    ah = await get_hash(client, uid)
    code = m.command[1] if len(m.command) > 1 else None

    # A link shows the welcome only on the first visit; plain /start always does.
    first = await db.first_visit(uid, name, ah) if code else True

    if not await is_member(client, uid):
        await send_buttons(client, m.chat.id, JOIN_TEXT, join_rows(code))
    else:
        if first or not code:
            await send_welcome(client, m.chat.id, m.from_user.first_name)
        if code:
            spawn(deliver(client, m.chat.id, code))   # slow part runs in the background

    if not code and uid not in db.SEEN:
        spawn(db.mark_seen(uid, name, ah))            # saved once per user
    if uid not in db.NAMED and ah is not None:
        spawn(db.save_name(uid, name, ah))            # older users get their profile saved once


async def joined_cb(client, q):
    uid = q.from_user.id
    if db.is_banned(uid):
        return await q.answer()
    MEMBER_CACHE.pop(uid, None)
    if not await is_member(client, uid):
        return await q.answer(
            "You haven't joined the channel yet. Please join it and tap Done again.",
            show_alert=True,
        )
    await q.answer()
    try:
        await q.message.delete()
    except Exception:
        pass
    code = q.data.split(":", 1)[1] if ":" in q.data else None
    await send_welcome(client, uid, q.from_user.first_name)
    if code:
        spawn(deliver(client, uid, code))


async def deliver(client, chat_id, code):
    doc = await db.get_link(code)
    if not doc:
        return await client.send_message(
            chat_id, f"{em('warn')} This link is invalid or no longer available."
        )
    total = len(doc["ids"])
    await client.send_message(
        chat_id, f"{em('folder')} Sending your files ({total} item{s(total)})..."
    )
    failed, first_error = 0, None
    for mid in doc["ids"]:
        try:
            await safe(
                client.copy_message,
                chat_id,
                config.STORAGE_CHAT_ID,
                mid,
                protect_content=config.PROTECT_CONTENT,
            )
        except (UserIsBlocked, InputUserDeactivated):
            return
        except Exception as exc:
            failed += 1
            first_error = first_error or exc
            log.warning("copy failed %s: %s", mid, exc)
        await asyncio.sleep(config.SEND_DELAY)

    if failed:
        if is_owner(chat_id):
            reason = html.escape(str(first_error)[:300])
            text = (
                f"{em('warn')} <b>{failed} of {total} item{s(total)} could not be sent</b>\n\n"
                f"Reason: {reason}\n\n"
                "Check that the bot is an admin of the storage group and that the stored "
                "message still exists."
            )
        else:
            text = (
                f"{em('warn')} Some files could not be sent right now.\n\n"
                "Please try again later or contact support."
            )
        await client.send_message(chat_id, text)


# ------------------------------------------------ /genlink (owner only)
async def genlink_cmd(client, m):
    uid = m.from_user.id
    DL_WAIT.discard(uid)
    BC_WAIT.discard(uid)
    old = GEN.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    GEN[uid] = {"ids": [], "status": None, "task": None, "last": time.time()}
    await m.reply_text(
        f"{em('link2')} <b>Send me what you want to share.</b>\n\n"
        "Files, photos, videos, stickers, text, anything works.\n\n"
        f"Up to {config.MAX_ITEMS} items per link.\n\n"
        "When you are done, tap <b>Create Link</b>."
    )


async def add_item(client, m):
    uid = m.from_user.id
    sess = GEN[uid]
    if time.time() - sess["last"] > config.SESSION_TIMEOUT:
        GEN.pop(uid, None)
        return await m.reply_text(
            f"{em('clock')} Your session expired. Send /genlink to start again."
        )
    sess["last"] = time.time()

    if len(sess["ids"]) >= config.MAX_ITEMS:
        return await m.reply_text(
            f"{em('bell')} Limit reached ({config.MAX_ITEMS} items). "
            "Tap <b>Create Link</b> to continue."
        )
    try:
        copied = await safe(
            client.copy_message, config.STORAGE_CHAT_ID, m.chat.id, m.id
        )
    except Exception as exc:
        log.warning("store failed: %s", exc)
        return await m.reply_text(
            f"{em('warn')} I couldn't save that item. Please send it again."
        )
    sess["ids"].append(copied.id)

    if sess["task"]:
        sess["task"].cancel()
    sess["task"] = asyncio.create_task(update_status(client, m, uid))


async def update_status(client, m, uid):
    try:
        await asyncio.sleep(1.2)  # batch items sent together into one status
    except asyncio.CancelledError:
        return
    sess = GEN.get(uid)
    if not sess:
        return
    n = len(sess["ids"])
    text = (
        f"{em('thumb')} <b>{n}</b> item{s(n)} received (max {config.MAX_ITEMS})\n\n"
        "Send more to add them, or tap <b>Create Link</b> below."
    )
    rows = [
        [{"text": "Create Link", "icon": "link", "cb": "gl_create", "style": "success"}],
        [{"text": "Cancel", "icon": "cross", "cb": "gl_cancel", "style": "danger"}],
    ]
    if sess["status"]:
        try:
            await client.delete_messages(m.chat.id, sess["status"])
        except Exception:
            pass
    sess["status"] = await send_buttons(client, m.chat.id, text, rows)


async def gl_create(client, q):
    uid = q.from_user.id
    if not is_owner(uid):
        return await q.answer("Not allowed.", show_alert=True)
    sess = GEN.get(uid)
    if not sess or not sess["ids"]:
        return await q.answer("Send something first.", show_alert=True)
    if sess["task"]:
        sess["task"].cancel()
    code = await db.create_link(uid, sess["ids"])
    n = len(sess["ids"])
    GEN.pop(uid, None)
    me = await client.get_me()
    await q.message.edit_text(
        f"{em('kitty_heart')} <b>Your link is ready!</b> ({n} item{s(n)})\n\n"
        f"https://t.me/{me.username}?start={code}"
    )


async def gl_cancel(client, q):
    if not is_owner(q.from_user.id):
        return await q.answer("Not allowed.", show_alert=True)
    sess = GEN.pop(q.from_user.id, None)
    if sess and sess["task"]:
        sess["task"].cancel()
    await q.message.edit_text(f"{em('cross')} Cancelled.")


# -------------------------------------- /mylinks, /dellink (owner only)
async def mylinks_cmd(client, m):
    items = await db.user_links(m.from_user.id)
    if not items:
        return await m.reply_text(
            f"{em('bell')} No links yet. Create one with /genlink."
        )
    me = await client.get_me()
    lines = [
        f"{i}. {len(d['ids'])} item{s(len(d['ids']))}\n"
        f"https://t.me/{me.username}?start={d['_id']}"
        for i, d in enumerate(items, 1)
    ]
    await m.reply_text(f"{em('star')} <b>Your links</b>\n\n" + "\n\n".join(lines))


async def dellink_cmd(client, m):
    if len(m.command) < 2:
        return await m.reply_text(
            f"{em('bell')} Usage: /dellink CODE (or the full link)"
        )
    code = m.command[1].split("start=")[-1]
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text(f"{em('warn')} Link not found.")
    await db.delete_link(code)
    try:
        await client.delete_messages(config.STORAGE_CHAT_ID, doc["ids"])
    except Exception as exc:
        log.warning("storage delete failed: %s", exc)
    await m.reply_text(f"{em('trash')} Link deleted.")


# ------------------------------------------------ /download (owner only)
async def download_cmd(client, m):
    if USER is None:
        return await m.reply_text(
            f"{em('warn')} The userbot is not running, so /download is unavailable. "
            "Check the SESSION_STRING and restart the bot."
        )
    GEN.pop(m.from_user.id, None)
    BC_WAIT.discard(m.from_user.id)
    if len(m.command) > 1:
        return await run_download(client, m, m.command[1])
    DL_WAIT.add(m.from_user.id)
    await m.reply_text(
        f"{em('folder_open')} <b>Send me a link</b>\n\n"
        "A post link from a channel, or a bot link like t.me/BotName?start=..."
    )


async def run_download(client, m, text):
    bot_link = BOT_LINK_RE.search(text)
    if bot_link:
        return await run_bot_download(client, m, bot_link.group(1), bot_link.group(2))
    mt = LINK_RE.search(text)
    if not mt:
        return await m.reply_text(
            f"{em('warn')} I couldn't read that link. Send a t.me/... post link."
        )
    is_private, name, tail = mt.group(1), mt.group(2), mt.group(3)
    msg_id = int(tail.strip("/").split("/")[-1])
    chat = int("-100" + name) if is_private else name

    status = await m.reply_text(f"{em('clock')} Downloading...")
    folder = os.path.join(config.DOWNLOAD_DIR, uuid.uuid4().hex) + os.sep
    try:
        src = await safe(USER.get_messages, chat, msg_id)
        if not src or src.empty:
            raise ValueError("Message not found. Is the userbot account a member of that chat?")
        await send_to_target(src, folder)
        await status.edit_text(f"{em('heartcheck')} Done! Check your Saved Messages.")
    except Exception as exc:
        log.exception("download failed")
        await status.edit_text(f"{em('warn')} Failed: {html.escape(str(exc))}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


async def run_bot_download(client, m, username, payload):
    """Opens a bot link with the userbot and saves every file the bot sends."""
    global BOT_DL_RUNNING
    if BOT_DL_RUNNING:
        return await m.reply_text(
            f"{em('clock')} Another bot download is still running. Please wait for it to finish."
        )
    BOT_DL_RUNNING = True
    status = await m.reply_text(
        f"{em('clock')} <b>Opening the bot...</b>\n\nStarting @{html.escape(username)} with your link."
    )
    saved = failed = 0
    texts, asked_for_button, seen = [], False, set()
    try:
        sent = await safe(USER.send_message, username, f"/start {payload}")
        base_id = sent.id
        started = last_activity = time.time()
        while True:
            await asyncio.sleep(POLL)
            new = []
            async for msg in USER.get_chat_history(username, limit=50):
                if msg.id <= base_id:
                    break
                if not msg.outgoing and msg.id not in seen:
                    new.append(msg)
            for msg in sorted(new, key=lambda x: x.id):
                seen.add(msg.id)
                if msg.media and msg.media.value in DOWNLOADABLE:
                    folder = os.path.join(config.DOWNLOAD_DIR, uuid.uuid4().hex) + os.sep
                    try:
                        await send_to_target(msg, folder)
                        saved += 1
                    except Exception as exc:
                        failed += 1
                        log.warning("bot file failed: %s", exc)
                    finally:
                        shutil.rmtree(folder, ignore_errors=True)
                    try:
                        await status.edit_text(
                            f"{em('clock')} <b>Downloading files</b>\n\n"
                            f"{saved} file{s(saved)} saved so far"
                        )
                    except Exception:
                        pass
                else:
                    if msg.text:
                        texts.append(msg.text)
                    if msg.reply_markup:
                        asked_for_button = True
                # Restart the quiet-timer only after this file has fully finished,
                # so a long download never makes us stop early.
                last_activity = time.time()
            now = time.time()
            if seen and now - last_activity > IDLE:
                break
            if not seen and now - started > FIRST_WAIT:
                break
            if len(seen) >= MAX_MESSAGES:
                break

        if saved:
            text = (
                f"{em('heartcheck')} <b>Done</b>\n\n"
                f"{saved} file{s(saved)} saved to your Saved Messages."
            )
            if failed:
                text += f"\n\n{failed} file{s(failed)} could not be downloaded."
        else:
            text = f"{em('warn')} <b>No files received</b>\n\n"
            if texts:
                said = html.escape(texts[0][:300])
                text += f"The bot replied:\n<i>{said}</i>"
            else:
                text += "The bot did not send anything. Check the link and try again."
            if asked_for_button:
                text += "\n\nIt is asking for a button tap, so please open this link manually once."
        await status.edit_text(text)
    except Exception as exc:
        log.exception("bot download failed")
        await status.edit_text(f"{em('warn')} Failed: {html.escape(str(exc))}")
    finally:
        BOT_DL_RUNNING = False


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


# ------------------------------------------------ owner collector
async def collect(client, m):
    uid = m.from_user.id
    if uid in GEN:
        return await add_item(client, m)
    if uid in DL_WAIT:
        DL_WAIT.discard(uid)
        return await run_download(client, m, m.text or "")


async def _active(_, __, m):
    if not m.from_user or m.service or not is_owner(m.from_user.id):
        return False
    if m.text and m.text.startswith("/"):
        return False
    return m.from_user.id in GEN or m.from_user.id in DL_WAIT


# --------------------------------------------------- admin (owner only)
async def ban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text(f"{em('bell')} Usage: /ban USER_ID")
    uid = int(m.command[1])
    await db.set_ban(uid, True)
    name = await db.get_name(uid) or "User"
    await send_linked(
        client,
        m.chat.id,
        [uid],
        lambda ok: f"{em('ban')} Banned: {mention(uid, name, uid in ok)} (<code>{uid}</code>)",
    )


async def unban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text(f"{em('bell')} Usage: /unban USER_ID")
    uid = int(m.command[1])
    await db.set_ban(uid, False)
    name = await db.get_name(uid) or "User"
    await send_linked(
        client,
        m.chat.id,
        [uid],
        lambda ok: f"{em('check')} Unbanned: {mention(uid, name, uid in ok)} (<code>{uid}</code>)",
    )


async def users_cmd(client, m):
    items = await db.recent_users(30)
    if not items:
        return await m.reply_text(f"{em('bell')} No users yet.")

    def build(ok):
        lines = []
        for i, doc in enumerate(items, 1):
            tag = " (banned)" if doc.get("banned") else ""
            lines.append(
                f"{i}. {mention(doc['_id'], doc.get('name') or 'User', doc['_id'] in ok)} - "
                f"<code>{doc['_id']}</code>{tag}"
            )
        return f"{em('folder_open')} <b>Latest users</b>\n\n" + "\n".join(lines)

    await send_linked(client, m.chat.id, [d["_id"] for d in items], build)


async def stats_cmd(client, m):
    u, l, f = await db.stats()
    await m.reply_text(
        f"{em('pie')} <b>Stats</b>\n\nUsers: {u}\nLinks: {l}\nFiles: {f}"
    )


# --------------------------------------------------------------- register
def register(bot, user):
    global USER
    USER = user
    priv = filters.private
    owner = filters.user(config.OWNER_ID)

    add = bot.add_handler
    # public
    add(MessageHandler(track_user, priv), group=-1)
    add(CallbackQueryHandler(track_user), group=-1)
    add(MessageHandler(start_cmd, filters.command("start") & priv))
    add(CallbackQueryHandler(joined_cb, filters.regex(r"^joined(:.+)?$")))
    # everything below is owner only
    add(MessageHandler(genlink_cmd, filters.command("genlink") & priv & owner))
    add(MessageHandler(mylinks_cmd, filters.command("mylinks") & priv & owner))
    add(MessageHandler(dellink_cmd, filters.command("dellink") & priv & owner))
    add(MessageHandler(download_cmd, filters.command("download") & priv & owner))
    add(MessageHandler(ban_cmd, filters.command("ban") & priv & owner))
    add(MessageHandler(unban_cmd, filters.command("unban") & priv & owner))
    add(MessageHandler(stats_cmd, filters.command("stats") & priv & owner))
    add(MessageHandler(users_cmd, filters.command("users") & priv & owner))
    add(MessageHandler(collect, priv & filters.create(_active)), group=1)
    add(CallbackQueryHandler(gl_create, filters.regex("^gl_create$")))
    add(CallbackQueryHandler(gl_cancel, filters.regex("^gl_cancel$")))
