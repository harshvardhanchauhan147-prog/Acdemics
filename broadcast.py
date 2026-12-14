"""/broadcast: owner sends one message to everyone who started the bot."""
import asyncio
import logging
import time

from pyrogram import filters
from pyrogram.handlers import CallbackQueryHandler, MessageHandler

import botapi
import config
import db
import handlers
from common import BC_WAIT, is_owner, send_buttons, spawn
from emojis import em

log = logging.getLogger(__name__)

PENDING = {}       # owner id -> (chat id, message id) waiting for confirmation
RUNNING = False
DELAY = 0.06       # seconds between messages, stays under Telegram's limits


async def broadcast_cmd(client, m):
    uid = m.from_user.id
    old = handlers.GEN.pop(uid, None)
    if old and old["task"]:
        old["task"].cancel()
    handlers.DL_WAIT.discard(uid)
    PENDING.pop(uid, None)
    if RUNNING:
        return await m.reply_text(
            f"{em('clock')} A broadcast is already running. Please wait until it finishes."
        )
    BC_WAIT.add(uid)
    await m.reply_text(
        f"{em('plane')} <b>Broadcast</b>\n\n"
        "Send the message you want to share with all users.\n\n"
        "Text, photos, videos, files and premium emoji are supported.\n\n"
        "It is delivered as a normal message, not forwarded."
    )


async def _bc_active(_, __, m):
    if not m.from_user or m.service or not is_owner(m.from_user.id):
        return False
    if m.text and m.text.startswith("/"):
        return False
    uid = m.from_user.id
    return uid in BC_WAIT and uid not in handlers.GEN and uid not in handlers.DL_WAIT


async def bc_collect(client, m):
    uid = m.from_user.id
    BC_WAIT.discard(uid)
    total = len(await db.recipients())
    if total == 0:
        return await m.reply_text(f"{em('bell')} There are no users to send this to yet.")
    PENDING[uid] = (m.chat.id, m.id)
    text = (
        f"{em('bell')} <b>Ready to broadcast</b>\n\n"
        f"Your message will be sent to <b>{total}</b> user{'' if total == 1 else 's'}.\n\n"
        "Please confirm."
    )
    rows = [
        [{"text": f"Send to {total}", "icon": "plane", "cb": "bc_yes", "style": "success"}],
        [{"text": "Cancel", "icon": "cross", "cb": "bc_no", "style": "danger"}],
    ]
    await send_buttons(client, m.chat.id, text, rows, reply_to=m.id)


async def bc_no(client, q):
    if not is_owner(q.from_user.id):
        return await q.answer("Not allowed.", show_alert=True)
    PENDING.pop(q.from_user.id, None)
    await q.answer()
    await q.message.edit_text(f"{em('cross')} Broadcast cancelled.")


async def bc_yes(client, q):
    uid = q.from_user.id
    if not is_owner(uid):
        return await q.answer("Not allowed.", show_alert=True)
    if RUNNING:
        return await q.answer("A broadcast is already running.", show_alert=True)
    pending = PENDING.pop(uid, None)
    if not pending:
        return await q.answer("Nothing to send. Use /broadcast again.", show_alert=True)
    await q.answer()
    await q.message.edit_text(f"{em('clock')} <b>Broadcast started...</b>")
    spawn(run_broadcast(client, q.message.chat.id, q.message.id, pending))


async def _copy_to(uid, src_chat, src_msg):
    """Copies the message to one user through the Bot API (no 'forwarded' tag, keeps premium emoji)."""
    for _ in range(3):
        try:
            return await botapi.call(
                "copyMessage",
                {"chat_id": uid, "from_chat_id": src_chat, "message_id": src_msg},
            )
        except botapi.BotApiError as exc:
            if exc.retry_after:
                await asyncio.sleep(exc.retry_after + 1)
                continue
            raise
    raise RuntimeError("too many retries")


def _status(ok, failed, total):
    done = ok + failed
    return (
        f"{em('clock')} <b>Broadcast in progress</b>\n\n"
        f"Delivered: {ok}\nFailed: {failed}\nProgress: {done} / {total}"
    )


async def run_broadcast(client, chat_id, status_id, pending):
    global RUNNING
    RUNNING = True
    src_chat, src_msg = pending
    ok = failed = 0
    try:
        ids = await db.recipients()
        total = len(ids)
        last_edit = 0.0
        for uid in ids:
            try:
                await _copy_to(uid, src_chat, src_msg)
                ok += 1
            except Exception as exc:
                failed += 1      # blocked the bot, deactivated account, and so on
                log.info("broadcast skipped %s: %s", uid, exc)
            now = time.time()
            if now - last_edit >= 2:
                last_edit = now
                try:
                    await client.edit_message_text(chat_id, status_id, _status(ok, failed, total))
                except Exception:
                    pass
            await asyncio.sleep(DELAY)
        await client.edit_message_text(
            chat_id,
            status_id,
            f"{em('heartcheck')} <b>Broadcast complete</b>\n\n"
            f"Delivered: {ok}\nFailed: {failed} (blocked the bot or deleted account)\nTotal: {total}",
        )
    except Exception as exc:
        log.exception("broadcast failed")
        await client.send_message(chat_id, f"{em('warn')} Broadcast stopped: {exc}")
    finally:
        RUNNING = False


def register(bot):
    priv = filters.private
    owner = filters.user(config.OWNER_ID)
    add = bot.add_handler
    add(MessageHandler(broadcast_cmd, filters.command("broadcast") & priv & owner))
    add(MessageHandler(bc_collect, priv & filters.create(_bc_active)), group=1)
    add(CallbackQueryHandler(bc_yes, filters.regex("^bc_yes$")))
    add(CallbackQueryHandler(bc_no, filters.regex("^bc_no$")))
