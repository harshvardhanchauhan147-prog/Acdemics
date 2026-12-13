import asyncio
import logging

from pyrogram import Client, idle
from pyrogram.enums import ParseMode
from pyrogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

import config
import db
import handlers

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")

PUBLIC_COMMANDS = [
    BotCommand("start", "Start the bot"),
]

OWNER_COMMANDS = PUBLIC_COMMANDS + [
    BotCommand("genlink", "Create a shareable link"),
    BotCommand("mylinks", "View my links"),
    BotCommand("dellink", "Delete a link"),
    BotCommand("download", "Save a post from a restricted channel"),
    BotCommand("ban", "Ban a user"),
    BotCommand("unban", "Unban a user"),
    BotCommand("stats", "Users, links and files count"),
    BotCommand("users", "Latest users"),
]


async def set_menu(bot):
    await bot.set_bot_commands(PUBLIC_COMMANDS, scope=BotCommandScopeDefault())
    try:
        await bot.set_bot_commands(
            OWNER_COMMANDS, scope=BotCommandScopeChat(chat_id=config.OWNER_ID)
        )
    except Exception as e:
        log.warning("Could not set owner menu (has the owner started the bot?): %s", e)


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

    await bot.start()
    try:
        peers = await db.peer_hashes()
        if peers:
            await bot.storage.update_peers(peers)   # makes clickable names work after restarts
    except Exception as e:
        log.warning("Could not restore user peers: %s", e)
    await user.start()
    await set_menu(bot)

    try:
        await bot.get_chat(config.STORAGE_CHAT_ID)
    except Exception as e:
        log.warning("Could not resolve storage chat (is the bot an admin there?): %s", e)

    # Warm up the userbot peer cache for channels and groups
    async for _ in user.get_dialogs():
        pass

    log.info("Bot is running.")
    await idle()
    await bot.stop()
    await user.stop()


if __name__ == "__main__":
    asyncio.run(main())
