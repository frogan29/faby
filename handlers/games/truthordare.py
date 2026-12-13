import random
import re
import os
import json
import html
import asyncio
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.error import BadRequest
from telegram.ext import ContextTypes
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state
from data import truthordare_data
from data.user import owner_id as OWNER_ID

from pathlib import Path

GAME_NAME = "truthordare"
_tod_lock = asyncio.Lock()
_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"

def _get_tod_file_path() -> str:
    return str(_DATA_DIR / "used_tod.json")

async def _load_used_tod(chat_id: str) -> set:
    tod_file = _get_tod_file_path()
    if not os.path.exists(tod_file):
        return set()
    try:
        with open(tod_file, "r") as f:
            data = json.load(f)
            return set(data.get(str(chat_id), []))
    except (json.JSONDecodeError, FileNotFoundError):
        return set()

async def _save_used_tod(chat_id: str, used_indexes: set):
    tod_file = _get_tod_file_path()
    chat_id_str = str(chat_id)
    
    async with _tod_lock:
        data = {}
        if os.path.exists(tod_file):
            try:
                with open(tod_file, "r") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                data = {}
        
        data[chat_id_str] = list(used_indexes)
        
        tmp_file = f"{tod_file}.tmp"
        with open(tmp_file, "w") as f:
            json.dump(data, f, indent=4)
        
        os.replace(tmp_file, tod_file)

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    # Cek konfigurasi admin
    tod_password = os.getenv("TOD_PASSWORD")
    if not tod_password:
        await update.callback_query.edit_message_text("⚠️ Sistem Truth or Dare sedang dikunci oleh Admin (Missing Config).")
        return

    # Cek game sedang berjalan
    state = await get_chat_game_state(chat_id, GAME_NAME)
    if state and state.get("is_playing"):
        await update.callback_query.edit_message_text("Game Truth or Dare sedang berjalan. Ketik /udahan untuk berhenti dulu ya.")
        return

    # Mulai game - fase password
    new_state = {
        "is_playing": False,
        "awaiting_password": True,
        "score": 0,
    }
    await update_chat_game_state(chat_id, GAME_NAME, new_state)

    await update.callback_query.edit_message_text(
        "🔒 <b>Area Terbatas: Truth or Dare</b>\n\n"
        "Masukkan password rahasia untuk memulai game ini. "
        "(Pesanmu akan otomatis dihapus demi menjaga privasi). "
        "Ketik /udahan jika ingin membatalkan.",
        parse_mode="HTML"
    )

async def process_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    
    tod_password = os.getenv("TOD_PASSWORD")
    user_input = update.message.text.strip().lower()

    if tod_password and user_input == tod_password.lower():
        # Attempt to delete the message for privacy
        try:
            await update.message.delete()
        except BadRequest:
            await send_reply(update, context, "⚠️ Gagal menghapus pesan password, pastikan bot memiliki hak admin (Hapus Pesan)!")

        state = await get_chat_game_state(chat_id, GAME_NAME)
        if state:
            state["is_playing"] = True
            state.pop("awaiting_password", None)
            await update_chat_game_state(chat_id, GAME_NAME, state)
            
            await context.bot.send_message(
                chat_id=chat_id,
                text=(
                    "🎲 Game Truth or Dare dimulai! Setiap giliran kamu akan dapat pertanyaan jujur atau tantangan iseng secara acak.\n"
                    "Ketik /truthordare untuk dapat giliran berikutnya atau /udahan untuk berhenti."
                )
            )
    else:
        await send_reply(update, context, "❌ Password salah! Silakan coba lagi atau ketik /udahan untuk membatalkan.")

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_NAME)
    if not state or not state.get("is_playing"):
        await send_reply(update, context, "Belum ada game Truth or Dare yang berjalan.")
        return

    score = state.get("score", 0)
    await send_reply(update, context, f"Skor kamu saat ini: {score}")

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_NAME)
    
    # Allow ending if waiting for password to prevent zombie state
    if not state or (not state.get("is_playing") and not state.get("awaiting_password")):
        await send_reply(update, context, "Tidak ada game Truth or Dare yang sedang berjalan.")
        return

    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=chat_id,
        text="Game Truth or Dare selesai. Terima kasih sudah bermain!",
        reply_markup=get_post_game_keyboard("truthordare")
    )

async def next_turn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Kirim pertanyaan/tantangan baru random dari pool, pastikan gak repeat sebelum semua habis."""
    chat_id = update.effective_chat.id
    state_raw = await get_chat_game_state(chat_id, GAME_NAME)

    if not state_raw or not state_raw.get("is_playing"):
        await send_reply(update, context, "Belum ada game Truth or Dare yang berjalan. Ketik /games dan pilih Truth or Dare untuk mulai.")
        return

    state = state_raw

    total_items = len(truthordare_data.TRUTHS) + len(truthordare_data.DARES)
    used = await _load_used_tod(str(chat_id))

    truth_indexes = set(range(len(truthordare_data.TRUTHS)))
    dare_indexes = set(range(len(truthordare_data.TRUTHS), total_items))

    available_truths = list(truth_indexes - used)
    available_dares = list(dare_indexes - used)

    user_id = update.effective_user.id

    if user_id == OWNER_ID:
        if not available_truths:
            # Clear the Truth subset from used_indexes in the state
            used = used - truth_indexes
            available_truths = list(truth_indexes)
        
        chosen_index = random.choice(available_truths)
    else:
        available_combined = available_truths + available_dares
        if not available_combined:
            # Both pools are exhausted, clear all used_indexes
            used = set()
            available_truths = list(truth_indexes)
            available_dares = list(dare_indexes)
            available_combined = available_truths + available_dares
            
        chosen_index = random.choice(available_combined)

    used.add(chosen_index)
    await _save_used_tod(str(chat_id), used)

    if chosen_index < len(truthordare_data.TRUTHS):
        item_type = "Truth"
        content = truthordare_data.TRUTHS[chosen_index]
    else:
        item_type = "Dare"
        content = truthordare_data.DARES[chosen_index - len(truthordare_data.TRUTHS)]

    await update_chat_game_state(chat_id, GAME_NAME, state)

    safe_content = re.sub(r"\*([^*\n]+)\*", r"<i>\1</i>", html.escape(content))
    await send_reply(
        update,
        context,
        f"🎲 <b>{item_type}</b> untuk kamu:\n\n{safe_content}",
        parse_mode="HTML",
    )

async def send_reply(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, **kwargs):
    """
    Kirim balasan dengan fleksibel untuk update yang berasal dari
    message biasa atau callback query (button).
    """
    if update.message:
        await update.message.reply_text(text, **kwargs)
    elif update.callback_query:
        # Kalau ini callback query, edit message atau kirim pesan baru
        # Pilihan: edit_message_text biar user lihat update di tempat yang sama
        await update.callback_query.message.edit_text(text, **kwargs)
    else:
        # fallback: coba reply_text ke chat langsung
        chat = update.effective_chat
        if chat:
            await context.bot.send_message(chat_id=chat.id, text=text, **kwargs)
