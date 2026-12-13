# Study Material Bot

A Telegram bot that delivers study material (notes, PDFs, resources) through private deep links.

## How it works
- **Everyone:** `/start` shows a welcome message. Opening a link also shows the welcome
  message and then sends every file in that link (2-second gap between messages).
- **Owner only:** `/genlink`, `/mylinks`, `/dellink CODE`, `/download LINK`, `/ban`, `/unban`, `/stats`, `/users`.

Premium emoji are configured in `emojis.py`. They render when the bot owner has Telegram Premium.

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
