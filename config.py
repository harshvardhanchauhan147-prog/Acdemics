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

# Where /download sends the file ("me" = the userbot account's Saved Messages)
_target = os.getenv("DOWNLOAD_TARGET", "me")
DOWNLOAD_TARGET = int(_target) if _target.lstrip("-").isdigit() else _target

MAX_ITEMS = 100          # max items per link
SEND_DELAY = 2           # gap between messages when a link is opened (seconds)
SESSION_TIMEOUT = 1800   # /genlink session timeout (seconds)
DAILY_LINK_LIMIT = int(os.getenv("DAILY_LINK_LIMIT", "20"))  # does not apply to the owner
PROTECT_CONTENT = os.getenv("PROTECT_CONTENT", "false").lower() == "true"
DOWNLOAD_DIR = "downloads"
