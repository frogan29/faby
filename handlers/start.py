from telegram import Update
from telegram.ext import ContextTypes
from .utils import log_command


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update, "start")

    await update.message.reply_text(
        "Hai Fajar & Feby! 🎮✨\n"
        "Selamat datang di <b>Faby Games Bot</b>.\n\n"
        "<b>🎮 Games</b>\n"
        "/games – buka menu semua mini-game (main di grup)\n"
        "/leaderboard – lihat peringkat & rekor telepati\n"
        "/skor – lihat skor game yang sedang jalan\n"
        "/udahan – hentikan game yang sedang jalan\n\n"
        "<b>🔧 Bantuan & Pengaturan</b>\n"
        "/help – cara main setiap game\n"
        "/getid – cek Chat ID grup & User ID kamu\n"
        "/ai – kontrol status & model AI untuk game AI (khusus owner)",
        parse_mode="HTML",
    )
