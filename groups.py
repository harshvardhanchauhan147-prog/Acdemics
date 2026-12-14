"""Group tools: /start reply, /bots and /cleanzombie (admins only)."""
import asyncio
import html
import logging
import time

from pyrogram import filters
from pyrogram.enums import ChatMembersFilter
from pyrogram.handlers import CallbackQueryHandler, MessageHandler

import config
from common import is_admin, s, safe, send_buttons
from emojis import em

log = logging.getLogger(__name__)

CLEANING = set()        # chats where a cleanup is running
MAX_MESSAGE = 3500      # characters per message when listing bots


async def _admin_ok(client, m):
    if m.sender_chat and m.sender_chat.id == m.chat.id:   # anonymous admin
        return True
    if not m.from_user:
        return False
    return await is_admin(client, m.chat.id, m.from_user.id)


async def _deny(client, m):
    await send_buttons(
        client,
        m.chat.id,
        f"{em('warn')} Only group admins can use this command.",
        reply_to=m.id,
    )


# ------------------------------------------------------------ /start
async def group_start(client, m):
    me = await client.get_me()
    text = (
        f"{em('badge')} <b>{html.escape(config.BRAND_NAME)}</b>\n\n"
        "Your study material hub for JEE, NEET and Class 12.\n\n"
        "Tap the button below to open me in a private chat."
    )
    rows = [
        [
            {
                "text": "Open Bot",
                "icon": "plane",
                "url": f"https://t.me/{me.username}",
                "style": "primary",
            }
        ]
    ]
    await send_buttons(client, m.chat.id, text, rows, reply_to=m.id)


# -------------------------------------------------------------- /bots
async def bots_cmd(client, m):
    if not await _admin_ok(client, m):
        return await _deny(client, m)
    try:
        names = set()
        async for member in client.get_chat_members(m.chat.id, filter=ChatMembersFilter.BOTS):
            user = member.user
            if user and user.is_bot and user.username:
                names.add(f"@{user.username}")
    except Exception as exc:
        log.warning("could not list bots: %s", exc)
        return await send_buttons(
            client,
            m.chat.id,
            f"{em('warn')} I couldn't read the member list. "
            "Please make sure I am an admin in this group.",
            reply_to=m.id,
        )

    title = html.escape(m.chat.title or "this group")
    if not names:
        return await send_buttons(
            client,
            m.chat.id,
            f"{em('bell')} No bots with a username were found in <b>{title}</b>.",
            reply_to=m.id,
        )

    ordered = sorted(names, key=str.lower)
    chunks, current = [], ""
    for name in ordered:
        if len(current) + len(name) + 1 > MAX_MESSAGE:
            chunks.append(current)
            current = ""
        current += name + "\n"
    chunks.append(current)

    header = f"{em('star')} <b>Bots in {title}</b> ({len(ordered)})\n\n"
    for i, chunk in enumerate(chunks):
        text = (header if i == 0 else "") + chunk.rstrip("\n")
        await send_buttons(client, m.chat.id, text, reply_to=m.id if i == 0 else None)
        await asyncio.sleep(0.5)


# ------------------------------------------------------- /cleanzombie
async def cleanzombie_cmd(client, m):
    if not await _admin_ok(client, m):
        return await _deny(client, m)
    text = (
        f"{em('warn')} <b>Please confirm</b>\n\n"
        "This command will scan this group and remove every deleted account.\n\n"
        "Only deleted accounts are removed. No other member is affected.\n\n"
        "Do you want to proceed?"
    )
    rows = [
        [
            {"text": "Confirm", "icon": "check", "cb": "cz_yes", "style": "success"},
            {"text": "Cancel", "icon": "cross", "cb": "cz_no", "style": "danger"},
        ]
    ]
    await send_buttons(client, m.chat.id, text, rows, reply_to=m.id)


async def cz_no(client, q):
    if not await is_admin(client, q.message.chat.id, q.from_user.id):
        return await q.answer("Only group admins can use this.", show_alert=True)
    await q.answer()
    await q.message.edit_text(f"{em('cross')} Cleanup cancelled.")


def _progress_text(removed, total):
    return (
        f"{em('clock')} <b>Cleanup in progress</b>\n\n"
        f"{removed} zombie{'' if removed == 1 else 's'} removed (of {total} found)"
    )


async def cz_yes(client, q):
    chat_id = q.message.chat.id
    if not await is_admin(client, chat_id, q.from_user.id):
        return await q.answer("Only group admins can confirm this.", show_alert=True)
    if chat_id in CLEANING:
        return await q.answer("A cleanup is already running in this group.", show_alert=True)
    await q.answer()
    CLEANING.add(chat_id)
    msg_id = q.message.id
    try:
        await q.message.edit_text(f"{em('clock')} <b>Scanning members...</b>")

        zombies = []
        try:
            async for member in client.get_chat_members(chat_id):
                if member.user and member.user.is_deleted:
                    zombies.append(member.user.id)
        except Exception as exc:
            log.warning("scan failed: %s", exc)
            return await client.edit_message_text(
                chat_id,
                msg_id,
                f"{em('warn')} I couldn't read the member list. "
                "Please make me an admin with permission to ban users.",
            )

        if not zombies:
            return await client.edit_message_text(
                chat_id, msg_id, f"{em('check')} <b>All clean.</b> No deleted accounts were found."
            )

        removed = failed = 0
        last_edit = 0.0
        await client.edit_message_text(chat_id, msg_id, _progress_text(0, len(zombies)))
        for uid in zombies:
            try:
                # Ban then unban: the account leaves the group without staying banned.
                await safe(client.ban_chat_member, chat_id, uid)
                await safe(client.unban_chat_member, chat_id, uid)
                removed += 1
            except Exception as exc:
                failed += 1
                log.warning("could not remove %s: %s", uid, exc)
                if failed == 1 and removed == 0:
                    return await client.edit_message_text(
                        chat_id,
                        msg_id,
                        f"{em('warn')} I couldn't remove deleted accounts. "
                        "Please give me admin rights with permission to ban users.",
                    )
            now = time.time()
            if now - last_edit >= 1.2:       # one message, edited as the count grows
                last_edit = now
                try:
                    await client.edit_message_text(
                        chat_id, msg_id, _progress_text(removed, len(zombies))
                    )
                except Exception:
                    pass

        final = (
            f"{em('heartcheck')} <b>Cleanup complete</b>\n\n"
            f"{removed} zombie{'' if removed == 1 else 's'} removed"
        )
        if failed:
            final += f"\n{failed} could not be removed"
        await client.edit_message_text(chat_id, msg_id, final)
    finally:
        CLEANING.discard(chat_id)


def register(bot):
    grp = filters.group
    add = bot.add_handler
    add(MessageHandler(group_start, filters.command("start") & grp))
    add(MessageHandler(bots_cmd, filters.command("bots") & grp))
    add(MessageHandler(cleanzombie_cmd, filters.command("cleanzombie") & grp))
    add(CallbackQueryHandler(cz_yes, filters.regex("^cz_yes$")))
    add(CallbackQueryHandler(cz_no, filters.regex("^cz_no$")))
