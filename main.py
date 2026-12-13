import logging
import os
from dotenv import load_dotenv
from telegram.ext import ApplicationBuilder, ContextTypes

from handlers.handler_registry import register_handlers

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.INFO)


async def global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logging.error(f"Terjadi error pada update {update}: {context.error}", exc_info=True)


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN belum diset di .env!")

    app = ApplicationBuilder().token(TOKEN).build()
    register_handlers(app)
    app.add_error_handler(global_error_handler)

    logging.info("Faby Games Bot is running...")
    app.run_polling()


if __name__ == "__main__":
    main()
