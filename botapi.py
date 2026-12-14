"""Tiny Bot API client.

Used only for messages whose buttons carry a premium emoji icon
(icon_custom_emoji_id), which the Pyrogram fork does not support yet.
"""
import logging
import re

import aiohttp

import config

log = logging.getLogger(__name__)

_session = None


class BotApiError(RuntimeError):
    """Error returned by the Bot API (retry_after is set when Telegram asks us to slow down)."""

    def __init__(self, description, code=None, retry_after=None):
        super().__init__(description)
        self.code = code
        self.retry_after = retry_after


_EMOJI_TAG = re.compile(r'<emoji id="(\d+)">(.*?)</emoji>', re.S)


def to_bot_api_html(text):
    """Converts <emoji id="..">x</emoji> into the Bot API tag <tg-emoji emoji-id="..">x</tg-emoji>."""
    return _EMOJI_TAG.sub(r'<tg-emoji emoji-id="\1">\2</tg-emoji>', text)


async def call(method, payload):
    global _session
    if _session is None:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    async with _session.post(url, json=payload) as resp:
        data = await resp.json()
    if not data.get("ok"):
        raise BotApiError(
            data.get("description", "Bot API error"),
            data.get("error_code"),
            (data.get("parameters") or {}).get("retry_after"),
        )
    return data["result"]
