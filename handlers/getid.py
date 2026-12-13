from telegram import Update
from telegram.ext import ContextTypes
from .utils import log_command


async def getid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    log_command(update, "getid")
    chat = update.effective_chat
    user = update.effective_user
    await update.message.reply_text(
        f"🆔 <b>Info ID</b>\n\n"
        f"• <b>Chat ID:</b> <code>{chat.id}</code>\n"
        f"• <b>Tipe Chat:</b> <code>{chat.type}</code>\n"
        f"• <b>User ID kamu:</b> <code>{user.id}</code> ({user.first_name})",
        parse_mode="HTML",
    )
