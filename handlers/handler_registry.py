from telegram import Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .getid import getid
from .help import help_button_handler, help_command
from .start import start
from .games_menu import register_game_handlers

from handlers.games import (
    duel_matematika,
    mind_meld,
    misteri_detektif,
    ouija,
    sambungcerita,
    siapakah_aku,
    speedtyping,
    telepon_kaleng,
    truthordare,
)
from handlers.games.family100 import process_answer as family100_process_answer
from handlers.games.tebakangka import process_guess
from handlers.gemini import ai_control_callback, ai_control_command

from data.game_state import get_chat_game_state


async def route_input_based_on_state(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    chat_id = update.effective_chat.id

    # Private Chat -> DM Interceptor (Mind Meld & Telepon Kaleng)
    if update.effective_chat.type == "private":
        if await mind_meld.process_dm_answer(update, context):
            return
        if await telepon_kaleng.process_dm_answer(update, context):
            return
        return

    game_family100 = await get_chat_game_state(chat_id, "family100")
    if game_family100 and game_family100.get("is_playing"):
        await family100_process_answer(update, context)
        return

    game_tebakangka = await get_chat_game_state(chat_id, "tebakangka")
    if game_tebakangka and game_tebakangka.get("is_playing"):
        await process_guess(update, context)
        return

    game_truthordare = await get_chat_game_state(chat_id, "truthordare")
    if (
        game_truthordare
        and not game_truthordare.get("is_playing")
        and game_truthordare.get("awaiting_password")
    ):
        await truthordare.process_password(update, context)
        return

    game_speedtyping = await get_chat_game_state(chat_id, "speedtyping")
    if game_speedtyping and game_speedtyping.get("is_playing"):
        await speedtyping.handle_typing(update, context)
        return

    game_sambungcerita = await get_chat_game_state(chat_id, "sambungcerita")
    if game_sambungcerita and game_sambungcerita.get("is_playing"):
        await sambungcerita.handle_response(update, context)
        return

    game_sa = await get_chat_game_state(chat_id, "siapakah_aku")
    if game_sa and game_sa.get("is_playing"):
        await siapakah_aku.process_answer(update, context)
        return

    game_dm = await get_chat_game_state(chat_id, "duel_matematika")
    if game_dm and game_dm.get("is_playing"):
        await duel_matematika.process_answer(update, context)
        return

    game_md = await get_chat_game_state(chat_id, "misteri_detektif")
    if game_md and game_md.get("is_playing"):
        await misteri_detektif.process_answer(update, context)
        return

    game_oj = await get_chat_game_state(chat_id, "ouija")
    if game_oj and game_oj.get("is_playing"):
        await ouija.process_answer(update, context)
        return

    game_tk = await get_chat_game_state(chat_id, "telepon_kaleng")
    if game_tk and game_tk.get("is_playing"):
        await telepon_kaleng.process_answer(update, context)
        return


def register_handlers(app):
    # Basic utility commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("getid", getid))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CallbackQueryHandler(help_button_handler, pattern="^help_"))

    # AI Control (for AI games)
    app.add_handler(CommandHandler("ai", ai_control_command), group=0)
    app.add_handler(
        CallbackQueryHandler(ai_control_callback, pattern="^ai_(toggle|model)_|^ignore$"),
        group=0,
    )

    # All Games & Leaderboard
    register_game_handlers(app)

    # Fallback Group 10: Active game text & DM input router
    app.add_handler(
        MessageHandler(filters.TEXT & (~filters.COMMAND), route_input_based_on_state),
        group=10,
    )
