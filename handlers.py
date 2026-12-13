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
from emojis import em

log = logging.getLogger(__name__)

USER = None          # userbot client (set in register())
GEN = {}             # owner's active /genlink session
DL_WAIT = set()      # owner ran /download and we are waiting for the link

LINK_RE = re.compile(r"t\.me/(c/)?([A-Za-z0-9_]+)((?:/\d+)+)")


TASKS = set()   # keeps background tasks alive until they finish


def spawn(coro):
    """Runs work in the background so the handler can return immediately."""
    task = asyncio.create_task(coro)
    TASKS.add(task)

    def _done(t):
        TASKS.discard(t)
        if not t.cancelled() and t.exception():
            log.warning("background task failed: %s", t.exception())

    task.add_done_callback(_done)


def is_owner(uid):
    return uid == config.OWNER_ID


def s(n):
    return "" if n == 1 else "s"


def full_name(user):
    name = f"{user.first_name or ''} {user.last_name or ''}".strip()
    return (name or "User")[:64]


def mention(uid, name, linked=True):
    """Clickable name that opens the user's profile."""
    if not linked:
        return html.escape(name)
    return f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'


async def get_hash(client, uid):
    """Access hash of a user the bot has just talked to (needed for clickable names)."""
    try:
        return (await client.resolve_peer(uid)).access_hash
    except Exception:
        return None


async def reply_with_names(m, build):
    """Sends text with clickable names; falls back to plain names if Telegram refuses."""
    try:
        await m.reply_text(build(True))
    except Exception as exc:
        log.warning("clickable names failed, sending plain names: %s", exc)
        await m.reply_text(build(False))


def welcome_text(name, owner):
    text = (
        f"{em('badge')} <b>Welcome, {html.escape(name)}!</b>\n\n"
        "Your study material, delivered instantly.\n"
        "Notes, PDFs and resources are shared here through private links.\n\n"
        "<b>How it works</b>\n"
        f"{em('link')} Open the link you received\n"
        f"{em('plane')} The bot sends every file straight to this chat\n"
        f"{em('check')} Save it and study at your own pace\n\n"
        f"{em('bow')} <i>Keep the link handy. You can reopen it anytime you need the files.</i>"
    )
    if owner:
        text += (
            f"\n\n{em('star')} <b>Admin panel</b>\n"
            "/genlink - Create a new link\n"
            "/mylinks - View your links\n"
            "/dellink CODE - Delete a link\n"
            "/download LINK - Save a post from a restricted channel\n"
            "/ban USER_ID - Ban a user\n"
            "/unban USER_ID - Unban a user\n"
            "/stats - Users, links and files count\n"
            "/users - Latest users (tap a name to open the profile)"
        )
    return text


async def safe(fn, *args, **kwargs):
    """Retries automatically when Telegram asks us to wait (FloodWait)."""
    while True:
        try:
            return await fn(*args, **kwargs)
        except FloodWait as exc:
            await asyncio.sleep(exc.value + 1)


# ---------------------------------------------------- /start (public)
async def start_cmd(client, m):
    uid = m.from_user.id
    if db.is_banned(uid):
        return
    name = full_name(m.from_user)
    ah = await get_hash(client, uid)
    has_link = len(m.command) > 1
    # Plain /start always shows the welcome. A link shows it only on the first visit.
    first = await db.first_visit(uid, name, ah) if has_link else True
    if first or not has_link:
        await m.reply_text(welcome_text(m.from_user.first_name or "there", is_owner(uid)))
    if has_link:
        spawn(deliver(client, m, m.command[1]))   # slow part runs in the background
    elif uid not in db.SEEN:
        spawn(db.mark_seen(uid, name, ah))        # saved once per user
    if uid not in db.NAMED and ah is not None:
        spawn(db.save_name(uid, name, ah))        # older users get their profile saved once


async def deliver(client, m, code):
    doc = await db.get_link(code)
    if not doc:
        return await m.reply_text(
            f"{em('warn')} This link is invalid or no longer available."
        )
    total = len(doc["ids"])
    await m.reply_text(f"{em('folder')} Sending your files ({total} item{s(total)})...")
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
        except Exception as exc:
            log.warning("copy failed %s: %s", mid, exc)
        await asyncio.sleep(config.SEND_DELAY)


# ------------------------------------------------ /genlink (owner only)
async def genlink_cmd(client, m):
    uid = m.from_user.id
    DL_WAIT.discard(uid)
    old = GEN.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    GEN[uid] = {"ids": [], "status": None, "task": None, "last": time.time()}
    await m.reply_text(
        f"{em('link2')} <b>Send me what you want to share.</b>\n\n"
        "Files, photos, videos, stickers, text, anything works.\n"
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
    sess["task"] = asyncio.create_task(update_status(m, uid))


async def update_status(m, uid):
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
    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Create Link", callback_data="gl_create")],
            [InlineKeyboardButton("Cancel", callback_data="gl_cancel")],
        ]
    )
    if sess["status"]:
        try:
            await sess["status"].delete()
        except Exception:
            pass
    sess["status"] = await m.reply_text(text, reply_markup=kb)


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
    GEN.pop(m.from_user.id, None)
    if len(m.command) > 1:
        return await run_download(client, m, m.command[1])
    DL_WAIT.add(m.from_user.id)
    await m.reply_text(f"{em('folder_open')} Send me the post link (a t.me/... link).")


async def run_download(client, m, text):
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
    await reply_with_names(
        m, lambda linked: f"{em('ban')} Banned: {mention(uid, name, linked)} (<code>{uid}</code>)"
    )


async def unban_cmd(client, m):
    if len(m.command) < 2 or not m.command[1].lstrip("-").isdigit():
        return await m.reply_text(f"{em('bell')} Usage: /unban USER_ID")
    uid = int(m.command[1])
    await db.set_ban(uid, False)
    name = await db.get_name(uid) or "User"
    await reply_with_names(
        m, lambda linked: f"{em('check')} Unbanned: {mention(uid, name, linked)} (<code>{uid}</code>)"
    )


async def users_cmd(client, m):
    items = await db.recent_users(30)
    if not items:
        return await m.reply_text(f"{em('bell')} No users yet.")

    def build(linked):
        lines = []
        for i, doc in enumerate(items, 1):
            tag = " (banned)" if doc.get("banned") else ""
            lines.append(
                f"{i}. {mention(doc['_id'], doc.get('name') or 'User', linked)} - "
                f"<code>{doc['_id']}</code>{tag}"
            )
        return f"{em('folder_open')} <b>Latest users</b>\n\n" + "\n".join(lines)

    await reply_with_names(m, build)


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
    add(MessageHandler(start_cmd, filters.command("start") & priv))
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
