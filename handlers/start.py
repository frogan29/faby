from telegram import Update
from telegram.ext import ContextTypes
from .utils import log_command


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update, "start")

    await update.message.reply_text(
        "Hai Fajar &amp; Feby! 🎮✨\n"
        "Selamat datang di <b>Faby Games Bot</b>.\n\n"
        "<b>🎮 Games</b>\n"
        "/games – buka menu semua mini-game (main di grup)\n"
        "/leaderboard – lihat peringkat &amp; rekor telepati\n"
        "/skor – lihat skor game yang sedang jalan\n"
        "/udahan – hentikan game yang sedang jalan\n\n"
        "<b>🔧 Bantuan</b>\n"
        "/help – cara main setiap game",
        parse_mode="HTML",
    )
