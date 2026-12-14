import secrets
import time

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

import config

links = None
users = None
tickets = None
tmap = None
counters = None

BANNED = set()   # banned user IDs, kept in memory so checks need no database call
SEEN = set()     # users who already got the welcome message
NAMED = set()    # users whose name is already saved


def init():
    global links, users
    client = AsyncIOMotorClient(config.MONGO_URI)
    database = client[config.DB_NAME]
    links = database["links"]
    users = database["users"]
    global tickets, tmap, counters
    tickets = database["tickets"]
    tmap = database["ticket_msgs"]
    counters = database["counters"]


async def load_cache():
    """Loads banned and already-welcomed users into memory at startup."""
    async for doc in users.find({"banned": True}, {"_id": 1}):
        BANNED.add(doc["_id"])
    async for doc in users.find({"welcomed": True}, {"_id": 1}):
        SEEN.add(doc["_id"])
    async for doc in users.find(
        {"name": {"$exists": True}, "ah": {"$exists": True}}, {"_id": 1}
    ):
        NAMED.add(doc["_id"])


async def add_user(uid):
    await users.update_one(
        {"_id": uid},
        {"$setOnInsert": {"banned": False, "joined": time.time()}},
        upsert=True,
    )


def _profile(name, ah):
    """Fields saved for a user: name plus the access hash needed for clickable names."""
    data = {"name": name}
    if ah is not None:
        data["ah"] = ah
    return data


async def first_visit(uid, name, ah=None):
    """True only the first time ever that this user is seen (saved in MongoDB)."""
    if uid in SEEN:
        return False
    before = await users.find_one_and_update(
        {"_id": uid},
        {
            "$set": {"welcomed": True, **_profile(name, ah)},
            "$setOnInsert": {"banned": False, "joined": time.time()},
        },
        upsert=True,
        return_document=ReturnDocument.BEFORE,
    )
    SEEN.add(uid)
    if ah is not None:
        NAMED.add(uid)
    return not (before and before.get("welcomed"))


async def mark_seen(uid, name, ah=None):
    """Saves that the user got the welcome message, plus their profile (background)."""
    SEEN.add(uid)
    if ah is not None:
        NAMED.add(uid)
    await users.update_one(
        {"_id": uid},
        {
            "$set": {"welcomed": True, **_profile(name, ah)},
            "$setOnInsert": {"banned": False, "joined": time.time()},
        },
        upsert=True,
    )


async def save_name(uid, name, ah=None):
    """Saves name and access hash once for users stored before names were tracked."""
    if ah is not None:
        NAMED.add(uid)
    await users.update_one({"_id": uid}, {"$set": _profile(name, ah)}, upsert=True)


async def peer_hashes():
    """(id, access_hash, type, username, phone) rows used to restore the bot's peer cache."""
    rows = []
    async for doc in users.find({"ah": {"$exists": True}}, {"ah": 1}):
        rows.append((doc["_id"], doc["ah"], "user", None, None))
    return rows


async def get_name(uid):
    doc = await users.find_one({"_id": uid}, {"name": 1})
    return doc.get("name") if doc else None


async def recent_users(limit=30):
    cursor = users.find({}, {"name": 1, "banned": 1}).sort("joined", -1).limit(limit)
    return await cursor.to_list(length=limit)


def is_banned(uid):
    return uid in BANNED


async def set_ban(uid, value):
    if value:
        BANNED.add(uid)
    else:
        BANNED.discard(uid)
    await users.update_one({"_id": uid}, {"$set": {"banned": value}}, upsert=True)


async def create_link(owner, ids):
    code = secrets.token_urlsafe(8)
    await links.insert_one(
        {"_id": code, "owner": owner, "ids": ids, "created": time.time()}
    )
    return code


async def get_link(code):
    return await links.find_one({"_id": code})


async def delete_link(code):
    await links.delete_one({"_id": code})


async def links_today(owner):
    return await links.count_documents(
        {"owner": owner, "created": {"$gt": time.time() - 86400}}
    )


async def user_links(owner, limit=20):
    cursor = links.find({"owner": owner}).sort("created", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def stats():
    total_users = await users.count_documents({})
    total_links = await links.count_documents({})
    agg = await links.aggregate(
        [{"$group": {"_id": None, "n": {"$sum": {"$size": "$ids"}}}}]
    ).to_list(length=1)
    total_files = agg[0]["n"] if agg else 0
    return total_users, total_links, total_files


# ------------------------------------------------------------- tickets
async def create_ticket(uid, name):
    doc = await counters.find_one_and_update(
        {"_id": "ticket"},
        {"$inc": {"n": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    tid = 1000 + doc["n"]
    await tickets.insert_one(
        {"_id": tid, "uid": uid, "name": name, "status": "open", "created": time.time()}
    )
    return tid


async def set_header(tid, owner_mid):
    await tickets.update_one({"_id": tid}, {"$set": {"header": owner_mid}})


async def get_ticket(tid):
    return await tickets.find_one({"_id": tid})


async def close_ticket(tid):
    """Closes the ticket and drops its message map to keep the database small."""
    await tickets.update_one(
        {"_id": tid}, {"$set": {"status": "closed", "closed": time.time()}}
    )
    await tmap.delete_many({"ticket": tid})


async def add_map(owner_mid, tid, uid, user_mid):
    """Remembers which student message a message in the owner's chat belongs to."""
    await tmap.update_one(
        {"_id": owner_mid},
        {"$set": {"ticket": tid, "uid": uid, "umid": user_mid}},
        upsert=True,
    )


async def get_map(owner_mid):
    return await tmap.find_one({"_id": owner_mid})


async def has_open_ticket(uid):
    return await tickets.find_one({"uid": uid, "status": "open"}, {"_id": 1}) is not None


async def recipients():
    """IDs of everyone who started the bot (banned users and the owner excluded)."""
    ids = []
    async for doc in users.find({"banned": {"$ne": True}}, {"_id": 1}):
        uid = doc["_id"]
        if uid > 0 and uid != config.OWNER_ID:
            ids.append(uid)
    return ids


async def open_tickets(limit=15):
    cursor = tickets.find({"status": "open"}).sort("created", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def count_open_tickets():
    return await tickets.count_documents({"status": "open"})


async def ticket_msg_count(tid):
    """Number of student messages stored for a ticket."""
    return await tmap.count_documents({"ticket": tid, "umid": {"$ne": None}})
