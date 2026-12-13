import asyncio
import logging

from pyrogram import Client, idle
from pyrogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

import config
import db
import handlers

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("main")

PUBLIC_COMMANDS = [
    BotCommand("start", "Bot start karo"),
    BotCommand("genlink", "Files bhejke link banao"),
    BotCommand("mylinks", "Meri banayi hui links"),
    BotCommand("dellink", "Link delete karo"),
]

OWNER_COMMANDS = PUBLIC_COMMANDS + [
    BotCommand("download", "Restricted post download karo"),
    BotCommand("ban", "User ko ban karo"),
    BotCommand("unban", "User ko unban karo"),
    BotCommand("stats", "Users, links aur files ka count"),
]


async def set_menu(bot):
    await bot.set_bot_commands(PUBLIC_COMMANDS, scope=BotCommandScopeDefault())
    try:
        await bot.set_bot_commands(
            OWNER_COMMANDS, scope=BotCommandScopeChat(chat_id=config.OWNER_ID)
        )
    except Exception as e:
        log.warning("Owner menu set nahi hua (owner ne bot start kiya hai?): %s", e)


async def main():
    db.init()

    bot = Client(
        "bot",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        bot_token=config.BOT_TOKEN,
        in_memory=True,
    )
    user = Client(
        "user",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        session_string=config.SESSION_STRING,
        in_memory=True,
    )
    handlers.register(bot, user)

    await bot.start()
    await user.start()
    await set_menu(bot)

    try:
        await bot.get_chat(config.STORAGE_CHAT_ID)
    except Exception as e:
        log.warning("Storage chat resolve nahi hua (bot admin hai?): %s", e)

    # userbot ke liye channels/groups ka peer cache bharna
    async for _ in user.get_dialogs():
        pass

    log.info("Bot chal gaya.")
    await idle()
    await bot.stop()
    await user.stop()


if __name__ == "__main__":
    asyncio.run(main())
