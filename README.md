# Study Material Bot

A Telegram bot for JEE, NEET and Class 12 study material, with force join and a support ticket system.

## What students see
- `/start` or a shared link: students must be members of the force-join channel
  (`FORCE_CHANNEL`). They tap **Join Channel**, then **Done**.
- After that: a welcome message with buttons (JEE, NEET, Class 12, Handwritten Notes,
  Support, Main Channel). Opening a link sends every file in it, 2 seconds apart.
- **Support:** the student writes one or more messages (any media), taps **Raise Ticket**,
  and the owner receives them with user ID, username and a clickable name.

## What the owner can do
- `/genlink`, `/mylinks`, `/dellink CODE`, `/download LINK` (channel post link, or a bot link like `t.me/SomeBot?start=...` which the userbot opens and saves the files), `/ban`, `/unban`, `/stats`, `/users`, `/tickets`, `/broadcast`
- Reply to any ticket message to answer that exact message (no forwarding). Under the
  confirmation there is a **Close Ticket** button. A raised ticket is one-way: the student's
  later messages are not forwarded to the owner. To send something new, the student raises a
  new ticket. After closing, the owner can no longer reply to that ticket.

## Groups
Add the bot to a group as an **admin** (with permission to ban users). Commands in groups:
- `/start` - short intro with an Open Bot button (anyone)
- `/bots` - list of all bots in the group by username (admins only)
- `/cleanzombie` - asks for confirmation, then removes every deleted account, showing the
  count in one message that keeps updating (admins only)
All private-chat commands stay private.

## Broadcast
`/broadcast` (owner), send one message, confirm, and it is delivered to everyone who started
the bot. It is copied, not forwarded, so premium emoji are kept.

## Premium emoji on buttons
Buttons are sent through the Telegram Bot API (`botapi.py`) so they can show premium emoji
icons and colours. This needs the bot owner to have Telegram Premium. If Telegram refuses,
the bot automatically falls back to normal emoji buttons. Icons are set in `emojis.py`.

## Setup
1. Get `API_ID` and `API_HASH` from my.telegram.org and a `BOT_TOKEN` from @BotFather.
2. Create a private group/channel for storage and make the bot an **admin**
   (post + delete messages). Put its ID in `STORAGE_CHAT_ID` (starts with `-100`).
3. Make the bot an **admin of the force-join channel** (needed to check membership).
4. Use a separate account for the userbot. Run `python gen_session.py` once to get the
   `SESSION_STRING`. If the userbot cannot start, the bot still runs and only `/download` is off.
5. Create a free MongoDB Atlas cluster and copy the `MONGO_URI`.
6. Copy `.env.example` to `.env` (local) or add the same values as Railway Variables.
   Set `JEE_URL`, `NEET_URL`, `CLASS12_URL`, `NOTES_URL`, `MAIN_URL` for the welcome buttons.

## Deploy on Railway
Connect the repo, add the variables, and set the start command to `python main.py`.
It runs as a worker. Run only **one** instance with the same `SESSION_STRING` and `BOT_TOKEN`.
