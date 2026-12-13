# Run this once on your PC/phone to get the userbot account's SESSION_STRING.
from pyrogram import Client

api_id = int(input("API_ID: "))
api_hash = input("API_HASH: ")

with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as app:
    print("\nSESSION_STRING (never share it):\n")
    print(app.export_session_string())
