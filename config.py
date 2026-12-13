import os

from dotenv import load_dotenv

load_dotenv()

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
BOT_TOKEN = os.environ["BOT_TOKEN"]
SESSION_STRING = os.environ["SESSION_STRING"]
OWNER_ID = int(os.environ["OWNER_ID"])
STORAGE_CHAT_ID = int(os.environ["STORAGE_CHAT_ID"])
MONGO_URI = os.environ["MONGO_URI"]
DB_NAME = os.getenv("DB_NAME", "filestore")

# /download ke baad file kahan jayegi ("me" = userbot ke Saved Messages)
_target = os.getenv("DOWNLOAD_TARGET", "me")
DOWNLOAD_TARGET = int(_target) if _target.lstrip("-").isdigit() else _target

MAX_ITEMS = 100          # ek link mein max items
SEND_DELAY = 2           # link kholne pe har message ke beech gap (seconds)
SESSION_TIMEOUT = 1800   # /genlink session expire (seconds)
DAILY_LINK_LIMIT = int(os.getenv("DAILY_LINK_LIMIT", "20"))  # owner pe lagu nahi
PROTECT_CONTENT = os.getenv("PROTECT_CONTENT", "false").lower() == "true"
DOWNLOAD_DIR = "downloads"
