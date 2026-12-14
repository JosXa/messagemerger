# Message Merger

Forward text messages to the [production bot](https://t.me/messagemergerbot).
Send `/done` to combine them or `/split` to get one message per line.
The bot keeps a separate draft for each person in each chat.

## Run your own bot

Use Python 3.11 or later and Poetry 2.

```sh
poetry install
cp .env.template .env
```

Set `BOT_TOKEN` in `.env` to the token from [BotFather](https://t.me/BotFather).

```sh
poetry run python main.py
```

The bot polls Telegram by default. To use a webhook, set `WEBHOOK_URL` to
the public HTTPS address, including the path, and `WEBHOOK_SECRET` to a
random secret. Forward that path to `PORT` (default `8080`).

## Share a message

The preview hides sender names. Choose **Show names** to include them.
**Share** opens Telegram's chat picker when the message fits in a link.
To publish the preview to a channel,
send `/add @channel` and choose **Publish to channel**. Both you and the bot
need permission to post as admins. The bot sends results longer than 4,096
characters in parts without these buttons.

## Back up and restore

`DATABASE_PATH` defaults to `~/messagemerger/db.json`. It stores merged
messages and channel settings. Mount the directory on persistent storage
if you run the bot in Docker.

Set `ADMIN_IDS` to a comma-separated list of numeric Telegram user IDs to
enable backups. In a private chat, those users can send `/backup` to download
the database or upload `db.json` to replace it.

## Run the tests

```sh
poetry run python -m unittest discover -s tests
```
