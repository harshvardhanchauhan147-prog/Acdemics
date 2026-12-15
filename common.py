"""Helpers shared by the public flow, the owner tools and the ticket system."""
import asyncio
import html
import logging
import time

from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import FloodWait, UserNotParticipant
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

import botapi
import config
from emojis import IDS, em

log = logging.getLogger(__name__)

TASKS = set()          # keeps background tasks alive until they finish
MEMBER_CACHE = {}      # user id -> time of the last positive channel check
MEMBER_TTL = 300       # seconds
BC_WAIT = set()        # owner ran /broadcast and we are waiting for the message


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


def ago(ts):
    """Short 'time ago' text, for example '5 min ago'."""
    secs = max(0, int(time.time() - ts))
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{secs // 60} min ago"
    if secs < 86400:
        return f"{secs // 3600} h ago"
    return f"{secs // 86400} d ago"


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


# ------------------------------------------------------------- group admins
async def is_admin(client, chat_id, uid):
    """True for group admins and for the bot owner."""
    if is_owner(uid):
        return True
    try:
        cm = await client.get_chat_member(chat_id, uid)
    except Exception:
        return False
    return cm.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)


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


def join_rows(code=None):
    done = f"joined:{code}" if code else "joined"
    return [
        [{"text": "Join Channel", "icon": "plane", "url": config.FORCE_URL, "style": "primary"}],
        [{"text": "Done", "icon": "check", "cb": done, "style": "success"}],
    ]


# ------------------------------------------------- buttons with premium icons
def _api_markup(rows):
    """Bot API keyboard: each button can carry a premium emoji icon and a colour style."""
    out = []
    for row in rows:
        line = []
        for b in row:
            btn = {"text": b["text"]}
            if b.get("icon"):
                btn["icon_custom_emoji_id"] = IDS[b["icon"]][0]
            if b.get("style"):
                btn["style"] = b["style"]
            if "url" in b:
                btn["url"] = b["url"]
            else:
                btn["callback_data"] = b["cb"]
            line.append(btn)
        out.append(line)
    return {"inline_keyboard": out}


def _pyro_markup(rows):
    """Fallback keyboard with normal emoji in front of the text."""
    out = []
    for row in rows:
        line = []
        for b in row:
            label = b["text"]
            if b.get("icon"):
                label = f"{IDS[b['icon']][1]} {label}"
            if "url" in b:
                line.append(InlineKeyboardButton(label, url=b["url"]))
            else:
                line.append(InlineKeyboardButton(label, callback_data=b["cb"]))
        out.append(line)
    return InlineKeyboardMarkup(out)


async def send_buttons(client, chat_id, text, rows=None, reply_to=None):
    """Sends a message (optionally with buttons that show premium emoji). Returns the message id.

    The Bot API also resolves clickable names reliably. If it refuses the premium
    icons, this falls back to normal emoji buttons."""
    payload = {
        "chat_id": chat_id,
        "text": botapi.to_bot_api_html(text),
        "parse_mode": "HTML",
    }
    if rows:
        payload["reply_markup"] = _api_markup(rows)
    if reply_to:
        payload["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    try:
        res = await botapi.call("sendMessage", payload)
        return res["message_id"]
    except Exception as exc:
        log.warning("Bot API send failed, falling back to normal sending: %s", exc)
        kwargs = {"reply_markup": _pyro_markup(rows)} if rows else {}
        if reply_to:
            kwargs["reply_to_message_id"] = reply_to
        msg = await client.send_message(chat_id, text, **kwargs)
        return msg.id


async def send_linked(client, chat_id, uids, build, rows=None, reply_to=None):
    """Sends text with clickable names straight through the bot's own connection.

    Names are only linked for users whose access hash the bot knows (saved in the
    database and restored at startup). Everyone else is shown as plain text, so one
    unknown user never breaks the whole message. Returns the message id.
    build(ok) gets the set of user ids that can be linked."""
    ok = set()
    for uid in set(uids):
        try:
            await client.storage.get_peer_by_id(uid)      # local lookup, no network call
            ok.add(uid)
        except Exception:
            pass
    kwargs = {}
    if rows:
        kwargs["reply_markup"] = _pyro_markup(rows)
    if reply_to:
        kwargs["reply_to_message_id"] = reply_to
    try:
        msg = await client.send_message(chat_id, build(ok), **kwargs)
    except Exception as exc:
        log.warning("clickable names failed, sending plain names: %s", exc)
        msg = await client.send_message(chat_id, build(set()), **kwargs)
    return msg.id


async def send_names(client, chat_id, build, rows=None, reply_to=None):
    """Sends text with clickable names (plain names if Telegram refuses the links)."""

    async def send(text):
        return await send_buttons(client, chat_id, text, rows, reply_to=reply_to)

    return await send_with_names(send, build)


# ------------------------------------------------------------- welcome
def welcome_text(first_name, owner):
    text = (
        f"{em('badge')} <b>Welcome to {html.escape(config.BRAND_NAME)}, "
        f"{html.escape(first_name)}!</b>\n\n"
        "Your one-stop destination for JEE, NEET and Class 12 study material.\n\n"
        f"{em('check')} Notes, PDFs and resources, handpicked for you\n\n"
        f"{em('plane')} Delivered instantly, right here in this chat\n\n"
        "Need a specific book or some help? Tap <b>Support</b> and tell us.\n\n"
        f"{em('bow')} <i>Pick a section below to get started.</i>"
    )
    if owner:
        text += (
            f"\n\n{em('star')} <b>Admin panel</b>\n\n"
            "<b>Links</b>\n"
            "/genlink - Create a new link\n"
            "/mylinks - View your links\n"
            "/dellink CODE - Delete a link\n\n"
            "<b>Users</b>\n"
            "/users - Latest users (tap a name to open the profile)\n"
            "/ban USER_ID - Ban a user\n"
            "/unban USER_ID - Unban a user\n"
            "/stats - Users, links and files count\n\n"
            "<b>Support</b>\n"
            "/tickets - View open tickets\n\n"
            "<b>Tools</b>\n"
            "/download LINK - Save a post from a restricted channel, or the files from a bot link\n"
            "/broadcast - Send a message to every user\n\n"
            "New tickets arrive here. Reply to any ticket message to answer the student.\n\n"
            "In groups (admins): /bots and /cleanzombie"
        )
    return text


def welcome_rows():
    links = config.LINKS
    # Blue and green in a checkerboard pattern (Telegram only allows blue, green and red).
    return [
        [
            {"text": "JEE", "icon": "bolt", "url": links["jee"], "style": "primary"},
            {"text": "NEET", "icon": "heart", "url": links["neet"], "style": "success"},
        ],
        [
            {"text": "Class 12", "icon": "star_o", "url": links["class12"], "style": "success"},
            {"text": "Handwritten Notes", "icon": "pencil", "url": links["notes"], "style": "primary"},
        ],
        [
            {"text": "Support", "icon": "chat", "cb": "sup_start", "style": "primary"},
            {"text": "Main Channel", "icon": "tg", "url": links["main"], "style": "success"},
        ],
    ]


async def send_welcome(client, chat_id, first_name):
    await send_buttons(
        client,
        chat_id,
        welcome_text(first_name or "there", is_owner(chat_id)),
        welcome_rows(),
    )
