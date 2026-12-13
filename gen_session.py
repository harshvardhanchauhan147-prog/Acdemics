# Apne PC/phone pe ek baar chalao, userbot account ka SESSION_STRING milega.
from pyrogram import Client

api_id = int(input("API_ID: "))
api_hash = input("API_HASH: ")

with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as app:
    print("\nSESSION_STRING (kisi ko mat dena):\n")
    print(app.export_session_string())
