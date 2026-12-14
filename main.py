import asyncio
import logging

from pyrogram import Client, idle
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait
from pyrogram.types import (
    BotCommand,
    BotCommandScopeAllChatAdministrators,
    BotCommandScopeAllGroupChats,
    BotCommandScopeChat,
    BotCommandScopeDefault,
)

import config
import db
import broadcast
import groups
import handlers
import tickets

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")

PUBLIC_COMMANDS = [
    BotCommand("start", "Start the bot"),
]

OWNER_COMMANDS = PUBLIC_COMMANDS + [
    BotCommand("genlink", "Create a shareable link"),
    BotCommand("mylinks", "View my links"),
    BotCommand("dellink", "Delete a link"),
    BotCommand("download", "Save a channel post or bot-link files"),
    BotCommand("ban", "Ban a user"),
    BotCommand("unban", "Unban a user"),
    BotCommand("stats", "Users, links and files count"),
    BotCommand("users", "Latest users"),
    BotCommand("tickets", "View open support tickets"),
    BotCommand("broadcast", "Send a message to every user"),
]

GROUP_COMMANDS = [BotCommand("start", "Start the bot")]

GROUP_ADMIN_COMMANDS = GROUP_COMMANDS + [
    BotCommand("bots", "List all bots in this group"),
    BotCommand("cleanzombie", "Remove deleted accounts"),
]


async def set_menu(bot):
    await bot.set_bot_commands(PUBLIC_COMMANDS, scope=BotCommandScopeDefault())
    await bot.set_bot_commands(GROUP_COMMANDS, scope=BotCommandScopeAllGroupChats())
    await bot.set_bot_commands(
        GROUP_ADMIN_COMMANDS, scope=BotCommandScopeAllChatAdministrators()
    )
    try:
        await bot.set_bot_commands(
            OWNER_COMMANDS, scope=BotCommandScopeChat(chat_id=config.OWNER_ID)
        )
    except Exception as e:
        log.warning("Could not set owner menu (has the owner started the bot?): %s", e)


async def start_bot(bot):
    """Starts the bot; if Telegram asks us to wait, waits instead of crashing."""
    while True:
        try:
            await bot.start()
            return
        except FloodWait as e:
            log.warning("Telegram flood wait, waiting %s seconds before retrying.", e.value)
            await asyncio.sleep(e.value + 5)


async def main():
    db.init()
    await db.load_cache()

    bot = Client(
        "bot",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        bot_token=config.BOT_TOKEN,
        in_memory=True,
        workers=64,
        parse_mode=ParseMode.HTML,
    )
    user = Client(
        "user",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        session_string=config.SESSION_STRING,
        in_memory=True,
        parse_mode=ParseMode.HTML,
    )

    handlers.register(bot, user)
    tickets.register(bot)
    groups.register(bot)
    broadcast.register(bot)

    await start_bot(bot)
    try:
        peers = await db.peer_hashes()
        if peers:
            await bot.storage.update_peers(peers)   # makes clickable names work after restarts
    except Exception as e:
        log.warning("Could not restore user peers: %s", e)
    await set_menu(bot)

    # The userbot is only needed for /download. If it fails, the bot keeps running.
    user_ok = True
    try:
        await user.start()
    except Exception as e:
        user_ok = False
        handlers.USER = None
        log.error("Userbot could not start, /download is disabled: %s", e)

    try:
        await bot.get_chat(config.STORAGE_CHAT_ID)
    except Exception as e:
        log.warning("Could not resolve storage chat (is the bot an admin there?): %s", e)

    if user_ok:
        # Warm up the userbot peer cache for channels and groups
        async for _ in user.get_dialogs():
            pass

    log.info("Bot is running.")
    await idle()
    await bot.stop()
    if user_ok:
        await user.stop()


if __name__ == "__main__":
    asyncio.run(main())
