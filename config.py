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
PROTECT_CONTENT = os.getenv("PROTECT_CONTENT", "false").lower() == "true"
DOWNLOAD_DIR = "downloads"


# ---- force join, branding and button links ----
FORCE_CHANNEL = os.getenv("FORCE_CHANNEL", "@academichubX")
FORCE_URL = os.getenv("FORCE_CHANNEL_URL") or f"https://t.me/{FORCE_CHANNEL.lstrip('@')}"
BRAND_NAME = os.getenv("BRAND_NAME", "Academic Hub")

# Welcome buttons. Set a variable to override the default link. Main Channel = force-join channel.
LINKS = {
    "jee": os.getenv("JEE_URL") or "https://t.me/JeeAcademics",
    "neet": os.getenv("NEET_URL") or "https://t.me/NeetAcademics",
    "class12": os.getenv("CLASS12_URL") or "https://t.me/Academics12th",
    "notes": os.getenv("NOTES_URL") or "https://t.me/HandwrittenNotesx",
    "main": os.getenv("MAIN_URL") or FORCE_URL,
}

MAX_TICKET_MESSAGES = 20   # messages a student can add to one ticket
