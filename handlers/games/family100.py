import json
import os
import random
import logging
import asyncio
from telegram import Update
from telegram.ext import ContextTypes
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state

from pathlib import Path

GAME_NAME = "family100"
_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
QUESTIONS_FILE = str(_DATA_DIR / "family100_questions.json")
_family100_lock = asyncio.Lock()

def load_questions():
    if not os.path.exists(QUESTIONS_FILE):
        logging.error(f"[Family100] File questions tidak ditemukan: {QUESTIONS_FILE}")
        return []
    with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def _get_family100_file_path() -> str:
    return str(_DATA_DIR / "used_family100.json")

async def _load_used_family100(chat_id: str) -> set:
    async with _family100_lock:
        f100_file = _get_family100_file_path()
        if not os.path.exists(f100_file):
            return set()
        try:
            with open(f100_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data.get(str(chat_id), []))
        except (json.JSONDecodeError, FileNotFoundError):
            return set()

async def _save_used_family100(chat_id: str, used_indexes: set):
    f100_file = _get_family100_file_path()
    chat_id_str = str(chat_id)
    
    async with _family100_lock:
        data = {}
        if os.path.exists(f100_file):
            try:
                with open(f100_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                data = {}
        
        data[chat_id_str] = list(used_indexes)
        
        tmp_file = f"{f100_file}.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
        
        os.replace(tmp_file, f100_file)

def log_answer_key(question_data, round_number):
    logging.info(f"[Family100] 🔍 Kunci jawaban ronde {round_number}:")
    for idx, ans in enumerate(question_data.get("answers", []), start=1):
        logging.info(f"{idx}. {ans['text']} ({ans['points']} poin)")

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    questions = load_questions()
    if not questions:
        await update.effective_message.reply_text("❌ Maaf, data pertanyaan belum tersedia.")
        return

    used_indexes = await _load_used_family100(str(chat_id))
    all_indexes = set(range(len(questions)))
    available_indexes = list(all_indexes - used_indexes)

    if not available_indexes:
        used_indexes = set()
        available_indexes = list(all_indexes)

    idx = random.choice(available_indexes)
    used_indexes.add(idx)
    await _save_used_family100(str(chat_id), used_indexes)

    game_data = {
        "is_playing": True,
        "scores": {},
        "participants": [],
        "current_question_idx": idx,
        "max_rounds": 5,
        "round": 1,
        "buzzed_user_id": None,
        "answered_users": [],
        "revealed_answers": [],
        "skip_count": 0
    }

    q_text = questions[idx]["question"]

    log_answer_key(questions[idx], game_data["round"])

    await update_chat_game_state(chat_id, GAME_NAME, game_data)
    await update.callback_query.edit_message_text(
        f"🎮 <b>Game Family 100 dimulai!</b>\n"
        f"Ada {game_data['max_rounds']} ronde.\n"
        f"Jawab pertanyaan dengan cepat dan dapatkan poin!\n\n"
        f"Ronde {game_data['round']}:\n"
        f"<b>{q_text}</b>\n\n"
        f"Siapa cepat dia dapat! Kirim jawaban kamu.",
        parse_mode="HTML"
    )

async def process_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    user_name = update.effective_user.first_name
    message = update.effective_message

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    if game["round"] > game["max_rounds"]:
        return

    current_idx = game["current_question_idx"]
    questions = load_questions()
    if current_idx is None or current_idx >= len(questions):
        return

    current_q = questions[current_idx]
    user_answer = message.text.strip().lower()

    # Track participation (correct or wrong)
    uid_str = str(user_id)
    participants = game.get("participants", [])
    if uid_str not in participants:
        participants.append(uid_str)
        game["participants"] = participants

    revealed = game.get("revealed_answers", [])
    matched = None
    for ans in current_q["answers"]:
        synonyms = [s.strip().lower() for s in ans["text"].split("/")]
        if user_answer in synonyms and ans["text"] not in revealed:
            matched = ans
            break

    if matched:
        scores = game["scores"]
        scores[str(user_id)] = scores.get(str(user_id), 0) + matched["points"]

        game["revealed_answers"].append(matched["text"])
        await update_chat_game_state(chat_id, GAME_NAME, game)

        await message.reply_text(
            f"✅ {user_name} benar! +{matched['points']} poin.\n"
            f"Jawaban: {matched['text']}"
        )

        board = ""
        for idx, ans in enumerate(current_q["answers"], start=1):
            if ans["text"] in game["revealed_answers"]:
                board += f"{idx}. {ans['text']} ({ans['points']} poin)\n"
            else:
                board += f"{idx}. ________\n"

        await message.reply_text(f"📋 <b>Papan Jawaban:</b>\n{board}", parse_mode="HTML")

        if len(game["revealed_answers"]) == len(current_q["answers"]):
            if game["round"] >= game["max_rounds"]:
                await announce_winner(update, context, game)
                await clear_chat_game_state(chat_id, GAME_NAME)
            else:
                await next_question_auto(update, context, game)
    else:
        await message.reply_text(f"❌ {user_name}, jawaban salah atau sudah pernah dijawab. Coba lagi!")

async def next_question_auto(update: Update, context: ContextTypes.DEFAULT_TYPE, game=None):
    chat_id = update.effective_chat.id
    if not game:
        game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        await update.effective_message.reply_text("Tidak ada game yang sedang berjalan.")
        return

    if game["round"] > game["max_rounds"]:
        await update.effective_message.reply_text("🎮 Ronde sudah selesai. Game telah berakhir!")
        return

    questions = load_questions()
    used_indexes = await _load_used_family100(str(chat_id))
    all_indexes = set(range(len(questions)))
    available_indexes = list(all_indexes - used_indexes)

    if not available_indexes:
        used_indexes = set()
        available_indexes = list(all_indexes)

    next_idx = random.choice(available_indexes)
    used_indexes.add(next_idx)
    await _save_used_family100(str(chat_id), used_indexes)
    
    game["current_question_idx"] = next_idx
    game["round"] += 1  
    game["revealed_answers"] = []
    game["answered_users"] = []

    q_text = questions[next_idx]["question"]

    log_answer_key(questions[next_idx], game["round"])

    await update_chat_game_state(chat_id, GAME_NAME, game)

    await update.effective_message.reply_text(
        f"🎮 <b>Ronde {game['round']}</b>\n"
        f"<b>{q_text}</b>\n\n"
        f"Jawab cepat ya!",
        parse_mode="HTML"
    )

async def next_question(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)
    
    if not game or not game.get("is_playing"):
        await update.effective_message.reply_text("❌ Tidak ada game yang sedang berjalan.")
        return

    current_idx = game["current_question_idx"]
    questions = load_questions()
    
    if current_idx is None or current_idx >= len(questions):
        await update.effective_message.reply_text("❌ Pertanyaan tidak ditemukan.")
        return

    current_q = questions[current_idx]
    revealed = game.get("revealed_answers", [])
    
    unrevealed = [ans for ans in current_q["answers"] if ans["text"] not in revealed]
    if unrevealed:
        game["revealed_answers"].extend([ans["text"] for ans in unrevealed])
        
        board = ""
        for idx, ans in enumerate(current_q["answers"], start=1):
            board += f"{idx}. {ans['text']} ({ans['points']} poin)\n"
            
        await update.effective_message.reply_text(
            f"🆘 Ronde di-skip! Berikut adalah jawaban yang belum terungkap:\n\n"
            f"📋 <b>Papan Jawaban:</b>\n{board}", 
            parse_mode="HTML"
        )
        
        await update_chat_game_state(chat_id, GAME_NAME, game)

    if game["round"] >= game["max_rounds"]:
        await announce_winner(update, context, game)
        await clear_chat_game_state(chat_id, GAME_NAME)
        return
    
    await next_question_auto(update, context, game)

async def nyerah(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        await update.effective_message.reply_text("Belum ada game yang berjalan.")
        return

    current_idx = game["current_question_idx"]
    questions = load_questions()
    if current_idx is None or current_idx >= len(questions):
        await update.effective_message.reply_text("Tidak ada pertanyaan aktif.")
        return

    current_q = questions[current_idx]
    revealed = game.get("revealed_answers", [])
    skip_count = game.get("skip_count", 0)

    not_revealed = [ans for ans in current_q["answers"] if ans["text"] not in revealed]

    if not not_revealed:
        await update.effective_message.reply_text("Semua jawaban sudah terungkap.")
        return

    reveal_ans = random.choice(not_revealed)

    revealed.append(reveal_ans["text"])
    game["revealed_answers"] = revealed
    game["skip_count"] = skip_count + 1
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await update.effective_message.reply_text(
        f"🆘 Jawaban terbuka (tanpa poin): {reveal_ans['text']}"
    )

    board = ""
    for idx, ans in enumerate(current_q["answers"], start=1):
        if ans["text"] in revealed:
            board += f"{idx}. {ans['text']} ({ans['points']} poin)\n"
        else:
            board += f"{idx}. ________\n"

    await update.effective_message.reply_text(f"📋 <b>Papan Jawaban:</b>\n{board}", parse_mode="HTML")

    if len(revealed) == len(current_q["answers"]):
        if game["round"] >= game["max_rounds"]:
            await announce_winner(update, context, game)
            await clear_chat_game_state(chat_id, GAME_NAME)
        else:
            await next_question_auto(update, context, game)

async def announce_winner(update: Update, context: ContextTypes.DEFAULT_TYPE, game):
    chat_id = update.effective_chat.id
    scores = game.get("scores", {})
    participants = game.get("participants", [])
    is_practice = len(participants) <= 1

    if not scores:
        await update.effective_message.reply_text("Game selesai, tapi tidak ada yang mendapat poin.")
        return

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    max_score = sorted_scores[0][1]
    winners = [uid for uid, pts in sorted_scores if pts == max_score]

    text = "🏆 <b>Game selesai!</b>\n\n"
    if len(winners) == 1:
        uid = winners[0]
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except:
            name = f"User {uid}"
        text += f"🥇 Pemenang: {name} dengan {max_score} poin!"

        # ── Global Leaderboard Credit ──
        if not is_practice:
            from data.leaderboard import award_win
            await award_win(uid)
    else:
        text += "🤝 Seri antara:\n"
        for uid in winners:
            try:
                member = await context.bot.get_chat_member(chat_id, int(uid))
                name = member.user.first_name
            except:
                name = f"User {uid}"
            text += f"- {name}\n"
        text += f"\nSkor tertinggi: {max_score} poin"

    if is_practice:
        text += "\n\n🏷️ <i>Mode Latihan — tidak dihitung ke Leaderboard.</i>"

    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text(text, parse_mode="HTML", reply_markup=get_post_game_keyboard("family100"))

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)

    if not game or not game.get("is_playing"):
        await update.effective_message.reply_text("📭 Belum ada game yang berjalan.")
        return

    scores = game.get("scores", {})
    if not scores:
        await update.effective_message.reply_text("📊 Belum ada yang mendapat poin.")
        return

    text = f"📊 <b>Skor Family 100 saat ini:</b>\n"
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    for uid, pts in sorted_scores:
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except:
            name = f"User {uid}"
        text += f"- {name}: {pts} poin\n"

    await update.effective_message.reply_text(text, parse_mode="HTML")

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text("⛔ Game Family 100 dibatalkan.", reply_markup=get_post_game_keyboard("family100"))
