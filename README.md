# Telegram File Store Bot

Turn files, media and messages into a single shareable deep link.

- `/genlink` - anyone can send files/media and get one link (max 100 items)
- Opening a link delivers the items with a 2-second gap to avoid flood limits
- `/mylinks`, `/dellink CODE` - manage your own links
- Owner only: `/download LINK`, `/ban`, `/unban`, `/stats`

## Setup
1. Get `API_ID` and `API_HASH` from my.telegram.org and a `BOT_TOKEN` from @BotFather.
2. Create a private group/channel for storage and make the bot an **admin**
   (post + delete messages). Put its ID in `STORAGE_CHAT_ID` (starts with `-100`).
3. Use a separate account for the userbot. Run `python gen_session.py` once to get
   the `SESSION_STRING`. That account must be a member of any channel you want to use
   with `/download`.
4. Create a free MongoDB Atlas cluster and copy the `MONGO_URI`.
5. Copy `.env.example` to `.env` (local) or add the same values as Railway Variables.

## Deploy on Railway
Connect the repo, add the variables, and set the start command to `python main.py`.
It runs as a worker, so no port or domain is needed.
