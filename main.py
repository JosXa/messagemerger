from pathlib import Path
from urllib.parse import urlsplit

from decouple import Csv, config
from telegram.ext import Application

from handlers import Handlers, report_error
from storage import Store


def main():
    path = Path(config("DATABASE_PATH", default="~/messagemerger/db.json")).expanduser()
    admin_ids = config("ADMIN_IDS", default="", cast=Csv(int))
    app = Application.builder().token(config("BOT_TOKEN")).build()
    Handlers(Store(path)).register(app, admin_ids)
    app.add_error_handler(report_error)

    url = config("WEBHOOK_URL", default="")
    if url:
        secret = config("WEBHOOK_SECRET", default="")
        if not secret:
            raise ValueError("Set WEBHOOK_SECRET when using WEBHOOK_URL")
        app.run_webhook(
            listen="0.0.0.0",
            port=config("PORT", default=8080, cast=int),
            url_path=urlsplit(url).path.lstrip("/"),
            webhook_url=url,
            secret_token=secret,
        )
    else:
        app.run_polling()


if __name__ == "__main__":
    main()
