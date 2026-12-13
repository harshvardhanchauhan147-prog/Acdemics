import secrets
import time

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

import config

links = None
users = None


def init():
    global links, users
    client = AsyncIOMotorClient(config.MONGO_URI)
    database = client[config.DB_NAME]
    links = database["links"]
    users = database["users"]


async def add_user(uid):
    await users.update_one(
        {"_id": uid},
        {"$setOnInsert": {"banned": False, "joined": time.time()}},
        upsert=True,
    )


async def first_visit(uid):
    """True only the first time ever that this user is seen (saved in MongoDB)."""
    before = await users.find_one_and_update(
        {"_id": uid},
        {
            "$set": {"welcomed": True},
            "$setOnInsert": {"banned": False, "joined": time.time()},
        },
        upsert=True,
        return_document=ReturnDocument.BEFORE,
    )
    return not (before and before.get("welcomed"))


async def is_banned(uid):
    doc = await users.find_one({"_id": uid})
    return bool(doc and doc.get("banned"))


async def set_ban(uid, value):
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
