"""
Siapakah Aku? — 5-Round Interactive Guessing Game Engine
========================================================
Architecture:
  - Casual Mode string matching (strip punctuation, lowercase, trim)
  - Atomic anti-repetition via asyncio.Lock + tempfile + os.replace
  - PTB JobQueue for 30s auto-clue and 60s round timeout
  - Round-number guards on all job callbacks (anti-ghost)
  - RAM cache for question data (single disk read)
"""

import asyncio
import json
import logging
import os
import random
import re
import tempfile
from pathlib import Path

from telegram import Update
from telegram.ext import ContextTypes

from data.game_state import (
    get_chat_game_state,
    update_chat_game_state,
    clear_chat_game_state,
)

# ─── Constants ───────────────────────────────────────────────────────────────

GAME_NAME = "siapakah_aku"
MAX_ROUNDS = 5
CLUE_TIMEOUT = 30   # seconds before auto-clue broadcast
ROUND_TIMEOUT = 60   # seconds before round skip



# ─── Absolute Paths ──────────────────────────────────────────────────────────

_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
QUESTIONS_FILE = _DATA_DIR / "siapakah_aku_data.json"
USED_FILE = _DATA_DIR / "used_siapakah_aku.json"

# ─── Locks & Caches ─────────────────────────────────────────────────────────

_sa_lock = asyncio.Lock()          # guards used_siapakah_aku.json
_SA_QUESTIONS_CACHE = None         # RAM cache for question data

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════════
#  QUESTION LOADER (RAM Cache)
# ═══════════════════════════════════════════════════════════════════════════

def _load_questions_sync():
    """Load questions into RAM cache; single disk read on first call."""
    global _SA_QUESTIONS_CACHE
    if _SA_QUESTIONS_CACHE is not None:
        return _SA_QUESTIONS_CACHE

    if not QUESTIONS_FILE.exists():
        logger.error(f"[SA] File pertanyaan tidak ditemukan: {QUESTIONS_FILE}")
        _SA_QUESTIONS_CACHE = []
        return _SA_QUESTIONS_CACHE

    try:
        with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
            _SA_QUESTIONS_CACHE = json.load(f)
    except Exception as e:
        logger.error(f"[SA] Gagal memuat pertanyaan: {e}")
        _SA_QUESTIONS_CACHE = []

    return _SA_QUESTIONS_CACHE


# ═══════════════════════════════════════════════════════════════════════════
#  ANTI-REPETITION ENGINE (Atomic I/O)
# ═══════════════════════════════════════════════════════════════════════════

def _load_used_sync(chat_id: str) -> set:
    """Load used question IDs for a specific chat from disk."""
    if not USED_FILE.exists():
        return set()
    try:
        with open(USED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return set(data.get(str(chat_id), []))
    except (json.JSONDecodeError, FileNotFoundError):
        return set()


def _save_used_sync(chat_id: str, used_ids: set):
    """Atomic blocking save: tempfile.mkstemp → os.replace."""
    chat_id_str = str(chat_id)

    data = {}
    if USED_FILE.exists():
        try:
            with open(USED_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            data = {}

    data[chat_id_str] = list(used_ids)

    os.makedirs(USED_FILE.parent, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        dir=str(USED_FILE.parent), suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, str(USED_FILE))
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


async def _load_used(chat_id: str) -> set:
    """Async wrapper for loading used IDs."""
    return await asyncio.to_thread(_load_used_sync, chat_id)


async def _save_used(chat_id: str, used_ids: set):
    """Async atomic save under lock."""
    async with _sa_lock:
        await asyncio.to_thread(_save_used_sync, chat_id, used_ids)


# ═══════════════════════════════════════════════════════════════════════════
#  CASUAL MODE STRING MATCHING
# ═══════════════════════════════════════════════════════════════════════════

def _sanitize(text: str) -> str:
    """Strip all punctuation, lowercase, and trim whitespace."""
    return re.sub(r'[^a-zA-Z0-9\s]', '', text).lower().strip()


# ═══════════════════════════════════════════════════════════════════════════
#  JOB CANCELLATION HELPER
# ═══════════════════════════════════════════════════════════════════════════

def _cancel_pending_jobs(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    """Cancel all pending clue and timeout jobs for this chat."""
    for job in context.job_queue.get_jobs_by_name(f"sa_clue_{chat_id}"):
        job.schedule_removal()
    for job in context.job_queue.get_jobs_by_name(f"sa_timeout_{chat_id}"):
        job.schedule_removal()


# ═══════════════════════════════════════════════════════════════════════════
#  QUESTION PICKER (with anti-repetition)
# ═══════════════════════════════════════════════════════════════════════════

async def _pick_question(chat_id: int) -> dict | None:
    """Pick a random unused question. Resets pool if exhausted."""
    questions = await asyncio.to_thread(_load_questions_sync)
    if not questions:
        return None

    chat_id_str = str(chat_id)
    used_ids = await _load_used(chat_id_str)

    all_ids = {q["id"] for q in questions}
    available_ids = all_ids - used_ids

    # Pool exhausted → reset
    if not available_ids:
        used_ids = set()
        available_ids = all_ids

    chosen_id = random.choice(list(available_ids))
    used_ids.add(chosen_id)
    await _save_used(chat_id_str, used_ids)

    # Find the question object
    for q in questions:
        if q["id"] == chosen_id:
            return q

    return None


# ═══════════════════════════════════════════════════════════════════════════
#  GAME LIFECYCLE: START
# ═══════════════════════════════════════════════════════════════════════════

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initialize a new 5-round Siapakah Aku? session."""
    chat_id = update.effective_chat.id

    question = await _pick_question(chat_id)
    if not question:
        await update.callback_query.edit_message_text(
            "❌ Maaf, data pertanyaan belum tersedia."
        )
        return

    game_data = {
        "is_playing": True,
        "game_type": GAME_NAME,
        "current_round": 1,
        "scores": {},
        "participants": [],
        "active_question_id": question["id"],
        "clue_revealed": False,
        "round_active": True,
    }

    await update_chat_game_state(chat_id, GAME_NAME, game_data)

    logger.info(
        f"[SA] Game dimulai di chat {chat_id} | "
        f"Ronde 1 | Pertanyaan: {question['id']} | "
        f"Jawaban: {question['jawaban']}"
    )

    await update.callback_query.edit_message_text(
        f"🎭 <b>Siapakah Aku?</b> — Game dimulai!\n\n"
        f"📜 Ada <b>{MAX_ROUNDS} ronde</b>. Tebak siapa/apa yang dimaksud!\n"
        f"⏱️ Clue otomatis muncul setelah 30 detik.\n"
        f"⏰ Waktu per ronde: 60 detik.\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🔮 <b>Ronde 1/{MAX_ROUNDS}</b>\n\n"
        f"<i>{question['pertanyaan']}</i>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💡 Ketik jawabanmu langsung di chat!\n"
        f"📎 /clue — minta petunjuk\n"
        f"🏳️ /nyerah — lewati ronde ini",
        parse_mode="HTML",
    )

    # Schedule auto-clue (30s) and round timeout (60s)
    _schedule_round_jobs(context, chat_id, current_round=1)


# ═══════════════════════════════════════════════════════════════════════════
#  ROUND ADVANCEMENT
# ═══════════════════════════════════════════════════════════════════════════

async def _advance_round(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    """Advance to the next round or end the game at round 5."""
    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    next_round = game["current_round"] + 1

    if next_round > MAX_ROUNDS:
        # Game over — announce winner
        await _announce_winner(chat_id, context, game)
        await clear_chat_game_state(chat_id, GAME_NAME)
        return

    # Pick new question
    question = await _pick_question(chat_id)
    if not question:
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ Pertanyaan habis! Game berakhir.",
        )
        await _announce_winner(chat_id, context, game)
        await clear_chat_game_state(chat_id, GAME_NAME)
        return

    # Update state
    game["current_round"] = next_round
    game["active_question_id"] = question["id"]
    game["clue_revealed"] = False
    game["round_active"] = True
    await update_chat_game_state(chat_id, GAME_NAME, game)

    logger.info(
        f"[SA] Ronde {next_round} di chat {chat_id} | "
        f"Pertanyaan: {question['id']} | "
        f"Jawaban: {question['jawaban']}"
    )

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🔮 <b>Ronde {next_round}/{MAX_ROUNDS}</b>\n\n"
            f"<i>{question['pertanyaan']}</i>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"💡 Ketik jawabanmu langsung di chat!"
        ),
        parse_mode="HTML",
    )

    # Schedule jobs for the new round
    _schedule_round_jobs(context, chat_id, current_round=next_round)


# ═══════════════════════════════════════════════════════════════════════════
#  JOBQUEUE SCHEDULING
# ═══════════════════════════════════════════════════════════════════════════

def _schedule_round_jobs(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, current_round: int
):
    """Schedule the 30s auto-clue and 60s round-timeout jobs."""
    context.job_queue.run_once(
        _auto_clue_job,
        CLUE_TIMEOUT,
        data={"chat_id": chat_id, "round": current_round},
        name=f"sa_clue_{chat_id}",
    )
    context.job_queue.run_once(
        _round_timeout_job,
        ROUND_TIMEOUT,
        data={"chat_id": chat_id, "round": current_round},
        name=f"sa_timeout_{chat_id}",
    )


async def _auto_clue_job(context: ContextTypes.DEFAULT_TYPE):
    """Job callback: broadcast clue after 30 seconds of silence."""
    job = context.job
    chat_id = job.data["chat_id"]
    expected_round = job.data["round"]

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    # Anti-ghost: verify round number hasn't changed
    if game.get("current_round") != expected_round:
        return

    # Already revealed (e.g., via /clue command)
    if game.get("clue_revealed"):
        return

    # Find the active question's clue
    question = _find_question_by_id(game.get("active_question_id"))
    if not question:
        return

    game["clue_revealed"] = True
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"💡 <b>Petunjuk!</b>\n\n"
            f"{question['clue']}\n\n"
            f"⏰ Sisa waktu 30 detik lagi..."
        ),
        parse_mode="HTML",
    )


async def _round_timeout_job(context: ContextTypes.DEFAULT_TYPE):
    """Job callback: timeout after 60 seconds — reveal answer, advance round."""
    job = context.job
    chat_id = job.data["chat_id"]
    expected_round = job.data["round"]

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    # Anti-ghost: verify round number hasn't changed
    if game.get("current_round") != expected_round:
        return

    # Round already resolved (someone answered)
    if not game.get("round_active"):
        return

    question = _find_question_by_id(game.get("active_question_id"))
    answer_display = ", ".join(question["jawaban"][:3]) if question else "?"

    game["round_active"] = False
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"⏰ <b>Waktu habis!</b>\n\n"
            f"Tidak ada yang berhasil menjawab.\n"
            f"Jawabannya adalah: <b>{answer_display}</b>"
        ),
        parse_mode="HTML",
    )

    await _advance_round(chat_id, context)


# ═══════════════════════════════════════════════════════════════════════════
#  ANSWER PROCESSING (Group 10 Router Target)
# ═══════════════════════════════════════════════════════════════════════════

async def process_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Evaluate a user's text guess against the active question's answers."""
    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id
    user_id = str(update.effective_user.id)
    user_name = update.effective_user.first_name

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing") or not game.get("round_active"):
        return

    question = _find_question_by_id(game.get("active_question_id"))
    if not question:
        return

    # ── Track participation (correct or wrong) ──
    participants = game.get("participants", [])
    if user_id not in participants:
        participants.append(user_id)
        game["participants"] = participants
        await update_chat_game_state(chat_id, GAME_NAME, game)

    # Casual Mode: sanitize user input
    user_text = _sanitize(update.message.text)
    if not user_text:
        return

    # Check against all accepted answers (also sanitized)
    is_correct = any(
        user_text == _sanitize(ans) for ans in question["jawaban"]
    )

    if is_correct:
        # ── Award point ──
        scores = game.get("scores", {})
        scores[user_id] = scores.get(user_id, 0) + 1
        game["scores"] = scores
        game["round_active"] = False
        await update_chat_game_state(chat_id, GAME_NAME, game)

        # ── Cancel pending jobs ──
        _cancel_pending_jobs(context, chat_id)

        current_round = game["current_round"]
        await update.message.reply_text(
            f"✅ <b>{user_name}</b> benar! +1 poin 🎉\n"
            f"Jawabannya: <b>{question['jawaban'][0]}</b>",
            parse_mode="HTML",
        )

        # Advance or end
        await _advance_round(chat_id, context)
    else:
        # ── Wrong answer feedback ──
        await update.message.reply_text(
            f"❌ <b>{user_name}</b>, salah! Coba lagi~",
            parse_mode="HTML",
        )


# ═══════════════════════════════════════════════════════════════════════════
#  COMMAND: /clue
# ═══════════════════════════════════════════════════════════════════════════

async def clue_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manually reveal the clue for the current round."""
    chat_id = update.effective_chat.id

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    if game.get("clue_revealed"):
        await update.message.reply_text("💡 Petunjuk sudah ditampilkan sebelumnya!")
        return

    question = _find_question_by_id(game.get("active_question_id"))
    if not question:
        await update.message.reply_text("❌ Pertanyaan tidak ditemukan.")
        return

    # Cancel the auto-clue job (no longer needed)
    for job in context.job_queue.get_jobs_by_name(f"sa_clue_{chat_id}"):
        job.schedule_removal()

    game["clue_revealed"] = True
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await update.message.reply_text(
        f"💡 <b>Petunjuk!</b>\n\n{question['clue']}",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  COMMAND: /nyerah
# ═══════════════════════════════════════════════════════════════════════════

async def nyerah_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Surrender the current round: reveal answer and advance."""
    chat_id = update.effective_chat.id

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    if not game.get("round_active"):
        await update.message.reply_text("⏳ Ronde ini sudah selesai, tunggu ronde berikutnya...")
        return

    question = _find_question_by_id(game.get("active_question_id"))
    answer_display = ", ".join(question["jawaban"][:3]) if question else "?"

    # Cancel pending jobs
    _cancel_pending_jobs(context, chat_id)

    game["round_active"] = False
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await update.message.reply_text(
        f"🏳️ <b>Menyerah!</b>\n\n"
        f"Jawabannya adalah: <b>{answer_display}</b>",
        parse_mode="HTML",
    )

    await _advance_round(chat_id, context)


# ═══════════════════════════════════════════════════════════════════════════
#  SCORE DISPLAY & WINNER ANNOUNCEMENT
# ═══════════════════════════════════════════════════════════════════════════

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display current scores mid-game."""
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)

    if not game or not game.get("is_playing"):
        await update.message.reply_text("📭 Belum ada game Siapakah Aku? yang berjalan.")
        return

    scores = game.get("scores", {})
    if not scores:
        await update.message.reply_text("📊 Belum ada yang mendapat poin.")
        return

    text = f"📊 <b>Skor Siapakah Aku? — Ronde {game['current_round']}/{MAX_ROUNDS}</b>\n\n"
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    medals = ["🥇", "🥈", "🥉"]
    for i, (uid, pts) in enumerate(sorted_scores):
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        medal = medals[i] if i < len(medals) else "  "
        text += f"{medal} {name}: <b>{pts}</b> poin\n"

    await update.message.reply_text(text, parse_mode="HTML")


async def _announce_winner(
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    game: dict,
):
    """Calculate leaderboard and announce the winner after round 5."""
    scores = game.get("scores", {})
    participants = game.get("participants", [])
    is_practice = len(participants) <= 1

    if not scores:
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                "🎭 <b>Game Siapakah Aku? selesai!</b>\n\n"
                "Tidak ada yang mendapat poin. Coba lagi lain kali! 💪"
            ),
            parse_mode="HTML",
        )
        return

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    max_score = sorted_scores[0][1]
    winners = [uid for uid, pts in sorted_scores if pts == max_score]

    text = "🎭 <b>Game Siapakah Aku? selesai!</b>\n\n"

    if len(winners) == 1:
        uid = winners[0]
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        text += f"🏆 Pemenang: <b>{name}</b> dengan {max_score} poin!\n\n"

        # ── Global Leaderboard Credit ──
        if not is_practice:
            from data.leaderboard import award_win
            await award_win(uid)
    else:
        text += "🤝 <b>Seri!</b>\n"
        for uid in winners:
            try:
                member = await context.bot.get_chat_member(chat_id, int(uid))
                name = member.user.first_name
            except Exception:
                name = f"User {uid}"
            text += f"  • {name}\n"
        text += f"\nSkor tertinggi: {max_score} poin\n\n"

    # Full leaderboard
    text += "📊 <b>Leaderboard Akhir:</b>\n"
    medals = ["🥇", "🥈", "🥉"]
    for i, (uid, pts) in enumerate(sorted_scores):
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        medal = medals[i] if i < len(medals) else f"{i+1}."
        text += f"{medal} {name}: {pts} poin\n"

    if is_practice:
        text += "\n🏷️ <i>Mode Latihan — tidak dihitung ke Leaderboard.</i>\n"

    text += "\n🎉 Terima kasih sudah bermain!"

    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=chat_id, text=text, parse_mode="HTML",
        reply_markup=get_post_game_keyboard("siapakah_aku")
    )


# ═══════════════════════════════════════════════════════════════════════════
#  END GAME (called by /udahan via games_menu.py)
# ═══════════════════════════════════════════════════════════════════════════

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Forcefully end the game via /udahan."""
    chat_id = update.effective_chat.id

    # Cancel all pending jobs
    _cancel_pending_jobs(context, chat_id)

    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text(
        "⛔ Game <b>Siapakah Aku?</b> dibatalkan.",
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("siapakah_aku"),
    )


# ═══════════════════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _find_question_by_id(question_id: str | None) -> dict | None:
    """Lookup a question from the RAM cache by its ID."""
    if not question_id:
        return None
    questions = _load_questions_sync()
    for q in questions:
        if q["id"] == question_id:
            return q
    return None
