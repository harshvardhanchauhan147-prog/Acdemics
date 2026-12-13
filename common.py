"""Helpers shared by the public flow, the owner tools and the ticket system."""
import asyncio
import html
import logging
import time

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import FloodWait, UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import config
from emojis import em

log = logging.getLogger(__name__)

TASKS = set()          # keeps background tasks alive until they finish
MEMBER_CACHE = {}      # user id -> time of the last positive channel check
MEMBER_TTL = 300       # seconds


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


async def safe(fn, *args, **kwargs):
    """Retries automatically when Telegram asks us to wait (FloodWait)."""
    while True:
        try:
            return await fn(*args, **kwargs)
        except FloodWait as exc:
            await asyncio.sleep(exc.value + 1)


async def send_with_names(send, build, **kwargs):
    """Sends text with clickable names; falls back to plain names if Telegram refuses."""
    try:
        return await send(build(True), **kwargs)
    except Exception as exc:
        log.warning("clickable names failed, sending plain names: %s", exc)
        return await send(build(False), **kwargs)


async def reply_with_names(m, build, **kwargs):
    return await send_with_names(m.reply_text, build, **kwargs)


# ---------------------------------------------------------- force join
async def is_member(client, uid):
    """True if the user is in the force-join channel (owner is always allowed)."""
    if is_owner(uid):
        return True
    if time.time() - MEMBER_CACHE.get(uid, 0) < MEMBER_TTL:
        return True
    try:
        cm = await client.get_chat_member(config.FORCE_CHANNEL, uid)
        ok = cm.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
        if cm.status == ChatMemberStatus.RESTRICTED:
            ok = bool(getattr(cm, "is_member", True))
    except UserNotParticipant:
        ok = False
    except Exception as exc:
        # If the check itself fails (for example the bot is not an admin there),
        # do not lock every student out.
        log.warning("Force-join check failed (is the bot an admin of the channel?): %s", exc)
        return True
    if ok:
        MEMBER_CACHE[uid] = time.time()
    else:
        MEMBER_CACHE.pop(uid, None)
    return ok


JOIN_TEXT = (
    f"{em('star')} <b>One quick step</b>\n\n"
    "To access our study material, please join our official channel first.\n\n"
    "Tap <b>Join Channel</b>, then come back and press <b>Done</b>."
)


def join_keyboard(code=None):
    done = f"joined:{code}" if code else "joined"
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("📢 Join Channel", url=config.FORCE_URL)],
            [InlineKeyboardButton("✅ Done", callback_data=done)],
        ]
    )


# ------------------------------------------------------------- welcome
def welcome_text(first_name, owner):
    text = (
        f"{em('badge')} <b>Welcome to {html.escape(config.BRAND_NAME)}, "
        f"{html.escape(first_name)}!</b>\n\n"
        "Your one-stop destination for JEE, NEET and Class 12 study material.\n\n"
        f"{em('check')} Notes, PDFs and resources, handpicked for you\n"
        f"{em('plane')} Delivered instantly, right here in this chat\n\n"
        "Need a specific book or some help? Tap <b>Support</b> and tell us.\n\n"
        f"{em('bow')} <i>Pick a section below to get started.</i>"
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
            "/users - Latest users (tap a name to open the profile)\n"
            "Support tickets arrive here. Reply to any ticket message to answer the student."
        )
    return text


def welcome_keyboard():
    links = config.LINKS
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("⚡ JEE", url=links["jee"]),
                InlineKeyboardButton("🧬 NEET", url=links["neet"]),
            ],
            [
                InlineKeyboardButton("📘 Class 12", url=links["class12"]),
                InlineKeyboardButton("✍️ Handwritten Notes", url=links["notes"]),
            ],
            [
                InlineKeyboardButton("💬 Support", callback_data="sup_start"),
                InlineKeyboardButton("🏠 Main Channel", url=links["main"]),
            ],
        ]
    )


async def send_welcome(client, chat_id, first_name):
    await client.send_message(
        chat_id,
        welcome_text(first_name or "there", is_owner(chat_id)),
        reply_markup=welcome_keyboard(),
    )
