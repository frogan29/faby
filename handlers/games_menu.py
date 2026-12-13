import asyncio
import html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters
from data.user import group_chat_id, owner_id
from data.game_state import get_chat_game_state, is_any_game_running, get_running_game  # ⬅️ tambahan import

from handlers.games import tebakangka
from handlers.games import family100
from handlers.games import truthordare
from handlers.games import speedtyping
from handlers.games import sambungcerita
from handlers.games import siapakah_aku
from handlers.games import mind_meld
from handlers.games import duel_matematika
from handlers.games import trivia_cepat
from handlers.games import misteri_detektif
from handlers.games import ouija
from handlers.games import telepon_kaleng

GAME_MODULES = {
    "tebakangka": tebakangka,
    "family100": family100,
    "truthordare": truthordare,
    "speedtyping": speedtyping,
    "sambungcerita": sambungcerita,
    "siapakah_aku": siapakah_aku,
    "mind_meld": mind_meld,
    "duel_matematika": duel_matematika,
    "trivia_cepat": trivia_cepat,
    "misteri_detektif": misteri_detektif,
    "ouija": ouija,
    "telepon_kaleng": telepon_kaleng,
}

_game_transition_lock = asyncio.Lock()

def _wrong_chat_text(chat_id: int, user_id: int | None) -> str:
    base = "⚠️ Command ini hanya bisa digunakan di grup kita yaa 💬"
    if user_id == owner_id:
        base += (
            f"\n\n🔍 <i>Info Owner:</i>\n"
            f"• Chat ID sini: <code>{chat_id}</code>\n"
            f"• GROUP_CHAT_ID di .env: <code>{group_chat_id}</code>"
        )
    return base


async def games_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if group_chat_id == 0:
        await update.message.reply_text(
            "⚠️ GROUP_CHAT_ID belum diset di .env!\n"
            "Ketik /getid di grup kalian, lalu isi GROUP_CHAT_ID di .env."
        )
        return
    if update.effective_chat.id != group_chat_id:
        uid = update.effective_user.id if update.effective_user else None
        await update.message.reply_text(
            _wrong_chat_text(update.effective_chat.id, uid),
            parse_mode="HTML",
        )
        return

    keyboard = [
        [InlineKeyboardButton("🏆 Leaderboard", callback_data="game_leaderboard")],
        [InlineKeyboardButton("💯 Tebak Angka", callback_data="game_tebakangka")],
        [InlineKeyboardButton("📚 Family 100", callback_data="game_family100")],
        [InlineKeyboardButton("👀 Truth or Dare", callback_data="game_truthordare")],
        [InlineKeyboardButton("🎮 Speed Typing Duel", callback_data="game_speedtyping")],
        [InlineKeyboardButton("📖 Sambung Cerita", callback_data="game_sambungcerita")],
        [InlineKeyboardButton("🎭 Siapakah Aku?", callback_data="game_siapakah_aku")],
        [InlineKeyboardButton("🧠 Mind Meld", callback_data="game_mind_meld")],
        [InlineKeyboardButton("🧮 Duel Matematika", callback_data="game_duel_matematika")],
        [InlineKeyboardButton("⚡ Trivia Cepat", callback_data="game_trivia_cepat")],
        [InlineKeyboardButton("🕵️‍♂️ Misteri Detektif", callback_data="game_misteri_detektif")],
        [InlineKeyboardButton("🕯️ Papan Ouija", callback_data="game_ouija")],
        [InlineKeyboardButton("☎️ Telepon Kaleng", callback_data="game_telepon_kaleng")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "Pilih game yang ingin kamu mainkan:",
        reply_markup=reply_markup
    )

async def game_button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    chat = query.message.chat if query.message else None
    if group_chat_id == 0:
        await query.edit_message_text(
            "⚠️ GROUP_CHAT_ID belum diset di .env! Ketik /getid di grup kalian dulu ya."
        )
        return
    if not chat or chat.id != group_chat_id:
        uid = query.from_user.id if query.from_user else None
        cid = chat.id if chat else 0
        await query.edit_message_text(_wrong_chat_text(cid, uid), parse_mode="HTML")
        return

    chat_id = chat.id

    # ── Leaderboard button — always accessible, even during a game ──
    data = query.data
    if data == "game_leaderboard":
        await _display_leaderboard(chat_id, context, query=query)
        return

    async with _game_transition_lock:
        if await is_any_game_running(chat_id):  # ⬅️ CEK apakah ada game yang sedang jalan
            running = await get_running_game(chat_id)
            await query.edit_message_text(
                f"🚫 Kamu masih memainkan game <b>{html.escape(str(running))}</b>. /udahan dulu sebelum mulai game baru.",
                parse_mode="HTML",
            )
            return

        if data.startswith("game_"):
            game_key = data[len("game_"):]
            module = GAME_MODULES.get(game_key)
            if module:
                await module.start_game(update, context)
            else:
                await query.edit_message_text("Game tidak ditemukan.")
        else:
            await query.edit_message_text("❓ Callback tidak dikenali.")

# ═══════════════════════════════════════════════════════════════════════════
#  UNIVERSAL POST-GAME KEYBOARD
# ═══════════════════════════════════════════════════════════════════════════

def get_post_game_keyboard(game_key: str) -> InlineKeyboardMarkup:
    """Return the standardized post-game InlineKeyboard.

    Row 1: [🔄 Main Lagi] [🎮 Game Lain]
    Row 2: [🏆 Leaderboard]

    Reuses existing callback routers:
      - game_{key} → game_button_handler
      - show_games_menu → show_games_menu_callback
      - game_leaderboard → game_button_handler
    """
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Main Lagi", callback_data=f"game_{game_key}"),
            InlineKeyboardButton("🎮 Game Lain", callback_data="show_games_menu"),
        ],
        [
            InlineKeyboardButton("🏆 Leaderboard", callback_data="game_leaderboard"),
        ],
    ])


async def show_games_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Callback handler for the 'Game Lain' post-game button.

    Answers the query and edits the message to display the full game
    selection menu — identical to games_command but from a callback context.
    """
    query = update.callback_query
    await query.answer()

    keyboard = [
        [InlineKeyboardButton("🏆 Leaderboard", callback_data="game_leaderboard")],
        [InlineKeyboardButton("💯 Tebak Angka", callback_data="game_tebakangka")],
        [InlineKeyboardButton("📚 Family 100", callback_data="game_family100")],
        [InlineKeyboardButton("👀 Truth or Dare", callback_data="game_truthordare")],
        [InlineKeyboardButton("🎮 Speed Typing Duel", callback_data="game_speedtyping")],
        [InlineKeyboardButton("📖 Sambung Cerita", callback_data="game_sambungcerita")],
        [InlineKeyboardButton("🎭 Siapakah Aku?", callback_data="game_siapakah_aku")],
        [InlineKeyboardButton("🧠 Mind Meld", callback_data="game_mind_meld")],
        [InlineKeyboardButton("🧮 Duel Matematika", callback_data="game_duel_matematika")],
        [InlineKeyboardButton("⚡ Trivia Cepat", callback_data="game_trivia_cepat")],
        [InlineKeyboardButton("🕵️‍♂️ Misteri Detektif", callback_data="game_misteri_detektif")],
        [InlineKeyboardButton("🕯️ Papan Ouija", callback_data="game_ouija")],
        [InlineKeyboardButton("☎️ Telepon Kaleng", callback_data="game_telepon_kaleng")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await query.edit_message_text(
        "Pilih game yang ingin kamu mainkan:",
        reply_markup=reply_markup
    )


async def find_active_game(chat_id: int):
    for game_key, module in GAME_MODULES.items():
        state = await get_chat_game_state(chat_id, game_key)
        if state and (state.get("is_playing") or state.get("awaiting_password")):  # Tambah cek state tidak None
            return game_key, module
    return None, None

class IsGameRunning(filters.UpdateFilter):
    def __init__(self, game_name=None):
        super().__init__()
        self.game_name = game_name
        self.name = f"IsGameRunning({self.game_name})" if self.game_name else "IsGameRunning"

    def filter(self, update: Update):
        if not update.effective_chat:
            return False
        chat_id = str(update.effective_chat.id)
        from data.game_state import _load_state_sync
        state = _load_state_sync()
        chat_state = state.get(chat_id, {})
        
        if self.game_name:
            game_data = chat_state.get(self.game_name, {})
            return bool(game_data.get("is_playing") or game_data.get("awaiting_password"))
        
        return any(game_data.get("is_playing") or game_data.get("awaiting_password") for game_data in chat_state.values())


async def skor_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game_key, module = await find_active_game(chat_id)
    if not game_key:
        await update.effective_message.reply_text("📭 Belum ada game yang sedang berjalan.")
        return
    await module.show_scores(update, context)

async def udahan_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game_key, module = await find_active_game(chat_id)
    if not game_key:
        await update.effective_message.reply_text("📭 Belum ada game yang sedang berjalan.")
        return
    await module.end_game(update, context)

async def leaderboard_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display the Global Win-Registry leaderboard. Group-only."""
    if group_chat_id == 0:
        await update.message.reply_text(
            "⚠️ GROUP_CHAT_ID belum diset di .env! Ketik /getid di grup kalian dulu ya."
        )
        return
    if update.effective_chat.id != group_chat_id:
        uid = update.effective_user.id if update.effective_user else None
        await update.message.reply_text(
            _wrong_chat_text(update.effective_chat.id, uid),
            parse_mode="HTML",
        )
        return
    await _display_leaderboard(update.effective_chat.id, context, message=update.effective_message)


async def _display_leaderboard(chat_id, context, message=None, query=None):
    """Render the Global Win-Registry leaderboard.

    Can be called from either /leaderboard (message) or 🏆 button (query).
    """
    from data.leaderboard import get_leaderboard

    lb = await get_leaderboard()
    wins = lb.get("wins", {})
    mind_meld_max = lb.get("records", {}).get("mind_meld_max", 0)

    text = "🏆 <b>Global Win-Registry</b>\n"
    text += "━━━━━━━━━━━━━━━━━━━━\n\n"

    if wins:
        sorted_wins = sorted(wins.items(), key=lambda x: x[1], reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        for i, (uid, count) in enumerate(sorted_wins):
            try:
                member = await context.bot.get_chat_member(chat_id, int(uid))
                name = member.user.first_name
            except Exception:
                name = f"User {uid}"
            medal = medals[i] if i < len(medals) else f"{i + 1}."
            text += f"{medal} {name}: <b>{count}</b> win{'s' if count > 1 else ''}\n"
    else:
        text += "<i>Belum ada pemenang tercatat.</i>\n"

    text += "\n━━━━━━━━━━━━━━━━━━━━\n"
    text += f"🧠 Rekor Telepati Tertinggi Kita: <b>{mind_meld_max}%</b>\n"

    if message:
        await message.reply_text(text, parse_mode="HTML")
    elif query:
        await query.edit_message_text(text, parse_mode="HTML")


def register_game_handlers(app: Application):
    # Menu pemilihan game
    app.add_handler(CommandHandler("games", games_command))
    app.add_handler(CommandHandler("leaderboard", leaderboard_command))
    app.add_handler(CallbackQueryHandler(show_games_menu_callback, pattern="^show_games_menu$"))
    app.add_handler(CallbackQueryHandler(game_button_handler, pattern="^game_"))

    # Global commands (/skor & /udahan selalu merespon meski belum ada game berjalan)
    app.add_handler(CommandHandler("skor", skor_command))
    app.add_handler(CommandHandler("udahan", udahan_command))

    # Tambahan untuk sambung cerita DM mechanic
    app.add_handler(CallbackQueryHandler(sambungcerita.claim_secret_word, pattern="^sambung_secret$"))

    # Tambahan untuk family100, sesuai fungsi di family100.py
    app.add_handler(CommandHandler("next", family100.next_question, filters=IsGameRunning("family100")))  # ganti /next_family100 ke /next
    app.add_handler(CommandHandler("nyerah", family100.nyerah, filters=IsGameRunning("family100")))       # fitur baru /nyerah

    # Tambahan khusus untuk truthordare: command /truthordare untuk giliran berikutnya
    app.add_handler(CommandHandler("truthordare", truthordare.next_turn, filters=IsGameRunning("truthordare")))

    # Siapakah Aku: /clue dan /nyerah khusus game ini
    app.add_handler(CommandHandler("clue", siapakah_aku.clue_command, filters=IsGameRunning("siapakah_aku")))
    app.add_handler(CommandHandler("nyerah", siapakah_aku.nyerah_command, filters=IsGameRunning("siapakah_aku")))

    # Misteri Detektif: /clue khusus game ini
    app.add_handler(CommandHandler("clue", misteri_detektif.clue_command, filters=IsGameRunning("misteri_detektif")))

    # Papan Ouija: /clue khusus game ini
    app.add_handler(CommandHandler("clue", ouija.clue_command, filters=IsGameRunning("ouija")))

    # Telepon Kaleng: /clue khusus game ini
    app.add_handler(CommandHandler("clue", telepon_kaleng.clue_command, filters=IsGameRunning("telepon_kaleng")))

    # Duel Matematika: /nyerah to skip current equation
    app.add_handler(CommandHandler("nyerah", duel_matematika.nyerah_command, filters=IsGameRunning("duel_matematika")))

    # Trivia Cepat: inline button answer handler (NO text routing, NO /nyerah)
    app.add_handler(CallbackQueryHandler(trivia_cepat.handle_answer, pattern="^trivia_ans_"))
