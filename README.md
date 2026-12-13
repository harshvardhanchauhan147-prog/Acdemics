# Telegram File Store Bot

- `/genlink` - koi bhi user files/media bhejke deep link bana sakta hai (max 100 items)
- Link kholne pe files 2 sec ke gap se aati hain
- `/mylinks`, `/dellink <code>` - apni links manage karo
- Owner only: `/download <post link>`, `/ban`, `/unban`, `/stats`

## Setup
1. my.telegram.org se `API_ID` aur `API_HASH` lo, @BotFather se `BOT_TOKEN`.
2. Ek private group/channel banao (storage), bot ko usme **admin** banao
   (post + delete messages rights). Uski ID `STORAGE_CHAT_ID` mein daalo.
3. Userbot ke liye alag account use karo, `python gen_session.py` chalake
   `SESSION_STRING` lo. Ye account `/download` wale channel ka member hona chahiye.
4. MongoDB Atlas (free) ka `MONGO_URI` lo.
5. `.env.example` ko `.env` banao (local) ya Railway ke Variables mein daalo.

## Railway
Repo connect karo, Variables daalo, start command: `python main.py`
(service worker type chalegi, port ki zarurat nahi).
