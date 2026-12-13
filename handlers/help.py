from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown
import json
from pathlib import Path
from telegram.error import BadRequest
from data.game_state import get_chat_game_state

_GAME_HELP_MAP = {
    "tebakangka": "help_tebakangka",
    "family100": "help_family100",
    "truthordare": "help_truthordare",
    "speedtyping": "help_speedtyping",
    "siapakah_aku": "help_siapakah_aku",
    "mind_meld": "help_mind_meld",
    "duel_matematika": "help_duel_matematika",
    "trivia_cepat": "help_trivia_cepat",
    "sambungcerita": "help_sambungcerita",
    "misteri_detektif": "help_misteri_detektif",
    "ouija": "help_ouija",
    "telepon_kaleng": "help_telepon_kaleng",
}


async def _detect_active_context(chat_id: int) -> str | None:
    for game_name, help_key in _GAME_HELP_MAP.items():
        game_state = await get_chat_game_state(chat_id, game_name)
        if game_state and game_state.get("is_playing"):
            return help_key
    return None


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    detected_key = await _detect_active_context(chat_id)
    if detected_key:
        text = get_help_text(detected_key)
        escaped_text = escape_markdown(text, version=2)
        await update.message.reply_text(escaped_text, parse_mode="MarkdownV2")
        return

    keyboard = [
        [InlineKeyboardButton("🔢 Tebak Angka", callback_data="help_tebakangka")],
        [InlineKeyboardButton("💯 Family 100", callback_data="help_family100")],
        [InlineKeyboardButton("👀 Truth or Dare", callback_data="help_truthordare")],
        [InlineKeyboardButton("⌨️ Speed Typing Duel", callback_data="help_speedtyping")],
        [InlineKeyboardButton("📖 Sambung Cerita", callback_data="help_sambungcerita")],
        [InlineKeyboardButton("🎭 Siapakah Aku?", callback_data="help_siapakah_aku")],
        [InlineKeyboardButton("🧠 Mind Meld", callback_data="help_mind_meld")],
        [InlineKeyboardButton("➕ Duel Matematika", callback_data="help_duel_matematika")],
        [InlineKeyboardButton("⚡ Trivia Cepat", callback_data="help_trivia_cepat")],
        [InlineKeyboardButton("🕵️‍♂️ Misteri Detektif", callback_data="help_misteri_detektif")],
        [InlineKeyboardButton("🕯️ Papan Ouija", callback_data="help_ouija")],
        [InlineKeyboardButton("☎️ Telepon Kaleng", callback_data="help_telepon_kaleng")],
    ]
    await update.message.reply_text(
        "Pilih game untuk melihat cara mainnya:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def help_button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if data.startswith("help_"):
        text = get_help_text(data)
        escaped_text = escape_markdown(text, version=2)
        try:
            await query.edit_message_text(escaped_text, parse_mode="MarkdownV2")
        except BadRequest as e:
            if "Message is not modified" not in str(e):
                raise


_HELP_CACHE = None


def get_help_text(key: str) -> str:
    global _HELP_CACHE
    if _HELP_CACHE is None:
        try:
            help_path = Path(__file__).resolve().parent.parent / "data" / "help_data.json"
            with open(help_path, "r", encoding="utf-8") as f:
                _HELP_CACHE = json.load(f)
        except Exception:
            _HELP_CACHE = {}
    return _HELP_CACHE.get(key, "Maaf, bantuan untuk game ini belum tersedia.")
