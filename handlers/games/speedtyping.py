import random
import re
from telegram import Update
from telegram.ext import ContextTypes
from telegram.helpers import escape_markdown
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state
from data import speedtyping_data

GAME_NAME = "speedtyping"
MAX_ROUNDS = 5

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    state = await get_chat_game_state(chat_id, GAME_NAME)
    if state and state.get("is_playing"):
        await update.callback_query.edit_message_text("Game Speed Typing Duel sedang berlangsung. Ketik /udahan untuk mengakhiri.")
        return

    new_state = {
        "is_playing": True,
        "round": 1,
        "phrase": None,
        "scores": {},  # Reset skor saat mulai game baru
        "participants": [],
        "answered": False,
    }
    await update_chat_game_state(chat_id, GAME_NAME, new_state)
    await update.callback_query.edit_message_text("🎮 *Speed Typing Duel* segera dimulai...\nPersiapkan jarimu!", parse_mode="Markdown")
    await send_next_phrase(chat_id, context)

async def send_next_phrase(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    state = await get_chat_game_state(chat_id, GAME_NAME)
    if not state:
        return

    if state["round"] > MAX_ROUNDS:
        await _end_game(chat_id, context, final=True)
        return

    phrase = random.choice(speedtyping_data.PHRASES)
    state["phrase"] = phrase
    state["answered"] = False
    await update_chat_game_state(chat_id, GAME_NAME, state)

    await context.bot.send_message(
        chat_id=chat_id,
        text=f"✍️ Ronde {state['round']}\nBersiap... 3... 2... 1... GO!"
    )
    
    context.job_queue.run_once(dispatch_phrase, 3, data={"chat_id": chat_id, "round": state["round"]}, name=f"st_dispatch_{chat_id}")


async def dispatch_phrase(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    chat_id = job.data["chat_id"]
    round_no = job.data["round"]
    
    state = await get_chat_game_state(chat_id, GAME_NAME)
    if not state or not state.get("is_playing") or state.get("answered") or state.get("round") != round_no:
        return
        
    await context.bot.send_message(
        chat_id=chat_id,
        text=f"✍️ Ronde {state['round']}\nKetik kalimat ini secepat mungkin:\n\n{state['phrase']}"
    )
    
    context.job_queue.run_once(timeout_round, 60, data={"chat_id": chat_id, "round": round_no}, name=f"st_timeout_{chat_id}")


async def timeout_round(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    chat_id = job.data["chat_id"]
    round_no = job.data["round"]
    
    state = await get_chat_game_state(chat_id, GAME_NAME)
    if not state or not state.get("is_playing") or state.get("answered") or state.get("round") != round_no:
        return
        
    await context.bot.send_message(
        chat_id=chat_id,
        text="⏰ Waktu habis! Tidak ada yang berhasil menjawab."
    )
    
    state["round"] += 1
    state["answered"] = True
    await update_chat_game_state(chat_id, GAME_NAME, state)
    
    await send_next_phrase(chat_id, context)


async def handle_typing(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_NAME)

    if not state or not state.get("is_playing") or state.get("answered"):
        return

    user_text = re.sub(r'[^a-zA-Z0-9\s]', '', update.message.text).lower().strip()
    target_phrase = re.sub(r'[^a-zA-Z0-9\s]', '', state.get("phrase", "")).lower().strip()

    if user_text == target_phrase:
        user_id = str(update.effective_user.id)
        username = update.effective_user.first_name

        # Track participation
        participants = state.get("participants", [])
        if user_id not in participants:
            participants.append(user_id)
            state["participants"] = participants

        scores = state.get("scores") or {}
        if user_id not in scores:
            scores[user_id] = {"name": username, "score": 0}
        scores[user_id]["score"] += 1

        state["scores"] = scores
        state["answered"] = True
        state["round"] += 1

        await update_chat_game_state(chat_id, GAME_NAME, state)

        await update.message.reply_text(f"✅ {username} menjawab dengan benar dan mendapat 1 poin!")
        await send_next_phrase(chat_id, context)

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_NAME)

    if not state or not state.get("is_playing"):
        await update.effective_message.reply_text("Belum ada game Speed Typing Duel yang berjalan.")
        return

    await update.effective_message.reply_text(format_scores(state.get("scores", {})), parse_mode="Markdown")

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE, final=False):
    await _end_game(update.effective_chat.id, context, final)

async def _end_game(chat_id: int, context: ContextTypes.DEFAULT_TYPE, final=False):
    state = await get_chat_game_state(chat_id, GAME_NAME)

    if not state or not state.get("is_playing"):
        await context.bot.send_message(chat_id=chat_id, text="Tidak ada game Speed Typing Duel yang sedang berjalan.")
        return

    # Cancel pending jobs to prevent zombie execution
    for prefix in ("st_dispatch_", "st_timeout_"):
        for job in context.job_queue.get_jobs_by_name(f"{prefix}{chat_id}"):
            job.schedule_removal()

    scores = state.get("scores", {})
    await clear_chat_game_state(chat_id, GAME_NAME)

    from handlers.games_menu import get_post_game_keyboard
    post_game_kb = get_post_game_keyboard("speedtyping")

    if final:
        message = "\n\n🏁 *Game selesai!*\n"
        message += format_scores(scores)

        # ── Global Leaderboard Credit ──
        if scores:
            sorted_scores = sorted(scores.items(), key=lambda x: x[1]["score"], reverse=True)
            max_score = sorted_scores[0][1]["score"]
            winners = [uid for uid, data in sorted_scores if data["score"] == max_score]

            is_practice = len(state.get("participants", []) if state else []) <= 1
            if not is_practice and len(winners) == 1:
                from data.leaderboard import award_win
                await award_win(winners[0])

            if is_practice:
                message += "\n🏷️ _Mode Latihan — tidak dihitung ke Leaderboard._"

        await context.bot.send_message(chat_id=chat_id, text=message, parse_mode="Markdown", reply_markup=post_game_kb)
    else:
        await context.bot.send_message(chat_id=chat_id, text="Game Speed Typing Duel dihentikan.", reply_markup=post_game_kb)

def format_scores(scores: dict) -> str:
    if not scores:
        return "Belum ada yang menjawab dengan benar."

    sorted_scores = sorted(scores.items(), key=lambda x: x[1]["score"], reverse=True)
    lines = ["🏆 *Skor Akhir* 🏆"]
    for i, (user_id, data) in enumerate(sorted_scores, start=1):
        lines.append(f"{i}. {data['name']}: {data['score']} poin")
    return "\n".join(lines)
