"""Support tickets: students write to the owner through the bot."""
import asyncio
import html
import logging
import time

from pyrogram import filters
from pyrogram.errors import InputUserDeactivated, UserIsBlocked
from pyrogram.handlers import CallbackQueryHandler, MessageHandler

import config
import db
from common import (
    ago,
    full_name,
    get_hash,
    is_owner,
    mention,
    s,
    safe,
    send_buttons,
    send_linked,
)
from emojis import em

log = logging.getLogger(__name__)

DRAFT = {}   # student id -> messages collected before the ticket is raised

SUPPORT_PROMPT = (
    f"{em('bell')} <b>Support</b>\n\n"
    "Tell us what you need, for example a particular book or study material.\n\n"
    "You can send one or more messages, including photos, files and voice notes "
    f"(up to {config.MAX_TICKET_MESSAGES}).\n\n"
    "When you are ready, tap <b>Raise Ticket</b> and our team will reply right here."
)


# ------------------------------------------------ student: start a draft
async def sup_start(client, q):
    uid = q.from_user.id
    if db.is_banned(uid):
        return await q.answer()
    if is_owner(uid):
        return await q.answer("This button is for students.", show_alert=True)
    await q.answer()
    old = DRAFT.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    DRAFT[uid] = {"ids": [], "status": None, "task": None, "last": time.time()}
    await client.send_message(uid, SUPPORT_PROMPT)


async def add_draft(client, m):
    uid = m.from_user.id
    draft = DRAFT[uid]
    if time.time() - draft["last"] > config.SESSION_TIMEOUT:
        DRAFT.pop(uid, None)
        return await m.reply_text(
            f"{em('clock')} Your session expired. Send /start and tap <b>Support</b> again."
        )
    draft["last"] = time.time()
    if len(draft["ids"]) >= config.MAX_TICKET_MESSAGES:
        return await m.reply_text(
            f"{em('bell')} You have reached the limit of {config.MAX_TICKET_MESSAGES} messages. "
            "Please tap <b>Raise Ticket</b>."
        )
    draft["ids"].append(m.id)
    if draft["task"]:
        draft["task"].cancel()
    draft["task"] = asyncio.create_task(draft_status(client, m, uid))


async def draft_status(client, m, uid):
    try:
        await asyncio.sleep(1.2)   # batch messages sent together into one status
    except asyncio.CancelledError:
        return
    draft = DRAFT.get(uid)
    if not draft:
        return
    n = len(draft["ids"])
    text = (
        f"{em('thumb')} <b>{n}</b> message{s(n)} added\n\n"
        "Send more details, or tap <b>Raise Ticket</b> to submit."
    )
    rows = [
        [{"text": "Raise Ticket", "icon": "bell", "cb": "sup_raise", "style": "success"}],
        [{"text": "Cancel", "icon": "cross", "cb": "sup_cancel", "style": "danger"}],
    ]
    if draft["status"]:
        try:
            await client.delete_messages(m.chat.id, draft["status"])
        except Exception:
            pass
    draft["status"] = await send_buttons(client, m.chat.id, text, rows)


async def sup_cancel(client, q):
    draft = DRAFT.pop(q.from_user.id, None)
    if draft and draft["task"]:
        draft["task"].cancel()
    await q.answer()
    await q.message.edit_text(f"{em('cross')} Cancelled. Send /start whenever you need help.")


# --------------------------------------------- student: raise the ticket
async def sup_raise(client, q):
    user = q.from_user
    uid = user.id
    if db.is_banned(uid):
        return await q.answer()
    draft = DRAFT.get(uid)
    if not draft or not draft["ids"]:
        return await q.answer("Send a message first.", show_alert=True)
    await q.answer()
    if draft["task"]:
        draft["task"].cancel()
    DRAFT.pop(uid, None)

    name = full_name(user)
    if uid not in db.NAMED:
        ah = await get_hash(client, uid)
        if ah is not None:
            await db.save_name(uid, name, ah)
    tid = await db.create_ticket(uid, name)
    username = f"@{html.escape(user.username)}" if user.username else "none"
    count = len(draft["ids"])

    def build(ok):
        return (
            f"{em('star')} <b>New ticket #{tid}</b>\n\n"
            f"From: {mention(uid, name, uid in ok)}\n"
            f"User ID: <code>{uid}</code>\n"
            f"Username: {username}\n"
            f"Messages: {count}\n\n"
            "<i>Reply to any message below to answer the student.</i>"
        )

    header_id = await send_linked(client, config.OWNER_ID, [uid], build)
    await db.set_header(tid, header_id)
    await db.add_map(header_id, tid, uid, None)

    for mid in draft["ids"]:
        try:
            copied = await safe(
                client.copy_message,
                config.OWNER_ID,
                uid,
                mid,
                reply_to_message_id=header_id,
            )
            await db.add_map(copied.id, tid, uid, mid)
        except Exception as exc:
            log.warning("could not copy message %s of ticket %s: %s", mid, tid, exc)
        await asyncio.sleep(0.3)

    await q.message.edit_text(
        f"{em('kitty_heart')} <b>Ticket #{tid} raised</b>\n\n"
        "Thank you! Your request has reached our team and we will reply here soon.\n\n"
        "To send something new, tap <b>Support</b> in /start and raise a new ticket."
    )


# ------------------------------------ student: messages outside a draft
HINT_COOLDOWN = 600          # seconds between hints for the same student
_last_hint = {}


async def student_msg(client, m):
    uid = m.from_user.id
    if db.is_banned(uid):
        return
    if uid in DRAFT:
        return await add_draft(client, m)
    # A raised ticket is one-way: the student's later messages are not forwarded.
    # If the ticket is still open, give a short hint (not more than once in a while).
    now = time.time()
    if now - _last_hint.get(uid, 0) < HINT_COOLDOWN:
        return
    if await db.has_open_ticket(uid):
        _last_hint[uid] = now
        await m.reply_text(
            f"{em('bell')} Your ticket is with our team and replies will appear here.\n\n"
            "To send something new, tap <b>Support</b> in /start and raise a new ticket."
        )


async def _student_active(_, __, m):
    if not m.from_user or m.service or is_owner(m.from_user.id):
        return False
    return not (m.text and m.text.startswith("/"))


# ----------------------------------------------- owner: reply to a student
async def _ticket_reply(_, __, m):
    if not m.reply_to_message or not m.from_user or not is_owner(m.from_user.id):
        return False
    if m.text and m.text.startswith("/"):
        return False
    return await db.get_map(m.reply_to_message.id) is not None


async def ticket_reply(client, m):
    mp = await db.get_map(m.reply_to_message.id)
    if not mp:
        return
    ticket = await db.get_ticket(mp["ticket"])
    if not ticket or ticket["status"] != "open":
        return await m.reply_text(f"{em('bell')} This ticket is already closed.")
    uid = mp["uid"]
    try:
        # Sent as a reply to the exact message the student wrote, without forwarding.
        await safe(
            client.copy_message,
            uid,
            m.chat.id,
            m.id,
            reply_to_message_id=mp.get("umid"),
        )
    except (UserIsBlocked, InputUserDeactivated):
        return await m.reply_text(
            f"{em('warn')} I couldn't deliver this. The student has blocked the bot."
        )
    except Exception as exc:
        log.warning("reply delivery failed: %s", exc)
        return await m.reply_text(
            f"{em('warn')} Couldn't deliver: {html.escape(str(exc))}"
        )

    name = ticket.get("name") or "User"
    rows = [
        [
            {
                "text": "Close Ticket",
                "icon": "check",
                "cb": f"tk_close:{ticket['_id']}",
                "style": "success",
            }
        ]
    ]

    await send_linked(
        client,
        m.chat.id,
        [uid],
        lambda ok: (
            f"{em('heartcheck')} Reply delivered to {mention(uid, name, uid in ok)}\n"
            f"Ticket #{ticket['_id']}"
        ),
        rows,
    )


async def tk_close(client, q):
    if not is_owner(q.from_user.id):
        return await q.answer("Not allowed.", show_alert=True)
    tid = int(q.data.split(":", 1)[1])
    ticket = await db.get_ticket(tid)
    if not ticket or ticket["status"] != "open":
        await q.answer("This ticket is already closed.", show_alert=True)
        try:
            await q.message.edit_reply_markup(None)
        except Exception:
            pass
        return
    await db.close_ticket(tid)
    await q.answer("Ticket closed.")
    await q.message.edit_text(
        f"{em('cross')} <b>Ticket #{tid} closed.</b>\n"
        "The connection with this student has ended."
    )
    try:
        await client.send_message(
            ticket["uid"],
            f"{em('check')} <b>Ticket #{tid} closed</b>\n\n"
            "We hope your issue is resolved. Send /start and tap <b>Support</b> "
            "anytime to raise a new ticket.",
        )
    except Exception as exc:
        log.warning("could not notify student about closed ticket: %s", exc)


# ------------------------------------------------ owner: /tickets list
MAX_LISTED = 15
MAX_BUTTONS = 10


async def tickets_cmd(client, m):
    total = await db.count_open_tickets()
    if total == 0:
        return await m.reply_text(
            f"{em('bell')} <b>No open tickets</b>\n\nYou are all caught up."
        )
    items = await db.open_tickets(MAX_LISTED)
    counts = {d["_id"]: await db.ticket_msg_count(d["_id"]) for d in items}

    def build(ok):
        blocks = []
        for d in items:
            n = counts[d["_id"]]
            blocks.append(
                f"<b>#{d['_id']}</b>  {mention(d['uid'], d.get('name') or 'User', d['uid'] in ok)}\n"
                f"{ago(d['created'])}  |  {n} message{s(n)}"
            )
        text = f"{em('star')} <b>Open tickets</b> ({total})\n\n" + "\n\n".join(blocks)
        if total > len(items):
            text += f"\n\n+ {total - len(items)} older open ticket{s(total - len(items))}"
        text += "\n\n<i>Tap a ticket number to jump to it.</i>"
        return text

    rows, row = [], []
    for d in items[:MAX_BUTTONS]:
        row.append({"text": f"#{d['_id']}", "icon": "chat", "cb": f"tk_open:{d['_id']}"})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    await send_linked(client, m.chat.id, [d["uid"] for d in items], build, rows)


async def tk_open(client, q):
    if not is_owner(q.from_user.id):
        return await q.answer("Not allowed.", show_alert=True)
    tid = int(q.data.split(":", 1)[1])
    ticket = await db.get_ticket(tid)
    if not ticket or ticket["status"] != "open":
        return await q.answer("This ticket is already closed.", show_alert=True)
    await q.answer()
    rows = [
        [{"text": "Close Ticket", "icon": "check", "cb": f"tk_close:{tid}", "style": "success"}]
    ]
    name = ticket.get("name") or "User"
    await send_linked(
        client,
        q.message.chat.id,
        [ticket["uid"]],
        lambda ok: (
            f"{em('star')} <b>Ticket #{tid}</b>\n\n"
            f"{mention(ticket['uid'], name, ticket['uid'] in ok)}\n\n"
            "Reply to any message above to answer the student, or close the ticket below."
        ),
        rows,
        reply_to=ticket.get("header"),
    )


def register(bot):
    priv = filters.private
    owner = filters.user(config.OWNER_ID)
    add = bot.add_handler
    add(CallbackQueryHandler(sup_start, filters.regex("^sup_start$")))
    add(CallbackQueryHandler(sup_raise, filters.regex("^sup_raise$")))
    add(CallbackQueryHandler(sup_cancel, filters.regex("^sup_cancel$")))
    add(CallbackQueryHandler(tk_close, filters.regex(r"^tk_close:\d+$")))
    add(CallbackQueryHandler(tk_open, filters.regex(r"^tk_open:\d+$")))
    add(MessageHandler(tickets_cmd, priv & owner & filters.command("tickets")))
    add(MessageHandler(ticket_reply, priv & owner & filters.create(_ticket_reply)))
    add(MessageHandler(student_msg, priv & filters.create(_student_active)), group=1)
