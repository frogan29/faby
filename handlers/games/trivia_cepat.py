"""
Trivia Cepat — Inline-Button Fast Trivia Engine
=================================================
Architecture:
  - FIRST game to bypass Group 10 text routing entirely
  - Driven 100% by CallbackQueryHandler (pattern: ^trivia_ans_)
  - Toast UX: query.answer(show_alert=True) for silent wrong-answer feedback
  - One-Life Mechanic: locked_users per round (no retry on wrong)
  - 15-second JobQueue timeout per round (auto-progression)
  - Anti-ghost guards via active_question_id in state & job data
  - "First to 5 Points" win condition
  - Atomic anti-repetition via asyncio.Lock + tempfile + os.replace
  - RAM cache for question data (single disk read)
"""

import json
import os
import random
import asyncio
import logging
import tempfile
from pathlib import Path

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from data.game_state import (
    get_chat_game_state,
    update_chat_game_state,
    clear_chat_game_state,
)

# ─── Constants ───────────────────────────────────────────────────────────────

GAME_NAME = "trivia_cepat"
WIN_SCORE = 5
ROUND_TIMEOUT = 15  # seconds

# ─── Absolute Paths ──────────────────────────────────────────────────────────

_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
QUESTIONS_FILE = _DATA_DIR / "trivia_cepat_data.json"
USED_FILE = _DATA_DIR / "used_trivia_cepat.json"

# ─── Locks & Caches ─────────────────────────────────────────────────────────

_tc_lock = asyncio.Lock()          # guards used_trivia_cepat.json
_TC_QUESTIONS_CACHE = None         # RAM cache for question data

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
#  QUESTION LOADER (RAM Cache)
# ═══════════════════════════════════════════════════════════════════════════

def _load_questions_sync():
    """Load questions into RAM cache; single disk read on first call."""
    global _TC_QUESTIONS_CACHE
    if _TC_QUESTIONS_CACHE is not None:
        return _TC_QUESTIONS_CACHE

    if not QUESTIONS_FILE.exists():
        logger.error(f"[TC] File pertanyaan tidak ditemukan: {QUESTIONS_FILE}")
        _TC_QUESTIONS_CACHE = []
        return _TC_QUESTIONS_CACHE

    try:
        with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
            _TC_QUESTIONS_CACHE = json.load(f)
    except Exception as e:
        logger.error(f"[TC] Gagal memuat pertanyaan: {e}")
        _TC_QUESTIONS_CACHE = []

    return _TC_QUESTIONS_CACHE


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
    async with _tc_lock:
        await asyncio.to_thread(_save_used_sync, chat_id, used_ids)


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


def _find_question_by_id(question_id: str | None) -> dict | None:
    """Lookup a question from the RAM cache by its ID."""
    if not question_id:
        return None
    questions = _load_questions_sync()
    for q in questions:
        if q["id"] == question_id:
            return q
    return None


# ═══════════════════════════════════════════════════════════════════════════
#  INLINE KEYBOARD BUILDER
# ═══════════════════════════════════════════════════════════════════════════

def _build_answer_keyboard(question: dict) -> InlineKeyboardMarkup:
    """Build a 2×2 inline keyboard for the question's options.

    Callback data format: trivia_ans_{question_id}_{letter}
    """
    qid = question["id"]
    options = question["options"]

    buttons = [
        InlineKeyboardButton(
            f"{letter}: {text}",
            callback_data=f"trivia_ans_{qid}_{letter}",
        )
        for letter, text in options.items()
    ]

    # Arrange in a 2×2 grid
    keyboard = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(keyboard)


# ═══════════════════════════════════════════════════════════════════════════
#  JOB CANCELLATION HELPER
# ═══════════════════════════════════════════════════════════════════════════

def _cancel_pending_jobs(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    """Cancel all pending timeout jobs for this chat."""
    for job in context.job_queue.get_jobs_by_name(f"tc_timeout_{chat_id}"):
        job.schedule_removal()


# ═══════════════════════════════════════════════════════════════════════════
#  GAME LIFECYCLE: START
# ═══════════════════════════════════════════════════════════════════════════

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initialize a new Trivia Cepat session. Round 1 starts immediately."""
    chat_id = update.effective_chat.id

    question = await _pick_question(chat_id)
    if not question:
        await update.callback_query.edit_message_text(
            "❌ Maaf, data pertanyaan belum tersedia."
        )
        return

    reply_markup = _build_answer_keyboard(question)

    msg = await update.callback_query.edit_message_text(
        f"⚡ <b>Trivia Cepat</b> — Game dimulai!\n\n"
        f"📜 Siapa duluan sampai <b>{WIN_SCORE} poin</b>, dia pemenangnya!\n"
        f"⏱️ Waktu per ronde: <b>{ROUND_TIMEOUT} detik</b>\n"
        f"💀 Jawab salah = terkunci sampai ronde berikutnya!\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"❓ <b>{question['question']}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━",
        parse_mode="HTML",
        reply_markup=reply_markup,
    )

    game_data = {
        "is_playing": True,
        "game_type": GAME_NAME,
        "scores": {},
        "participants": [],
        "active_question_id": question["id"],
        "locked_users": [],
        "message_id": msg.message_id,
    }

    await update_chat_game_state(chat_id, GAME_NAME, game_data)

    logger.info(
        f"[TC] Game dimulai di chat {chat_id} | "
        f"Pertanyaan: {question['id']} | Jawaban: {question['correct']}"
    )

    # Schedule 15s timeout
    context.job_queue.run_once(
        _timeout_job,
        ROUND_TIMEOUT,
        data={"chat_id": chat_id, "question_id": question["id"]},
        name=f"tc_timeout_{chat_id}",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  CALLBACK HANDLER: ANSWER PROCESSING
# ═══════════════════════════════════════════════════════════════════════════

async def handle_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Process inline button clicks for trivia answers.

    Pattern: ^trivia_ans_{question_id}_{letter}$
    UX: Toast popups only — no group chat spam for wrong answers.
    """
    query = update.callback_query
    user_id = query.from_user.id
    user_name = query.from_user.first_name

    # Parse callback data: trivia_ans_{qid}_{letter}
    parts = query.data.split("_")
    # Expected: ["trivia", "ans", "{qid}", "{letter}"]
    if len(parts) < 4:
        await query.answer("❓ Data tidak valid.", show_alert=False)
        return

    # Reconstruct question_id (handles IDs with underscores like "tc_001")
    chosen_letter = parts[-1]  # Last part is the letter (A/B/C/D)
    question_id = "_".join(parts[2:-1])  # Everything between "ans" and the letter

    chat_id = query.message.chat.id if query.message else None
    if not chat_id:
        await query.answer("❌ Error: chat tidak ditemukan.", show_alert=True)
        return

    # ── Load state ──────────────────────────────────────────────────────
    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        await query.answer("⚠️ Tidak ada game yang sedang berjalan.", show_alert=False)
        return

    # ── Anti-ghost guard: stale button from previous round? ────────────
    if game.get("active_question_id") != question_id:
        await query.answer("⏳ Ronde ini sudah berakhir.", show_alert=False)
        return

    # ── Locked guard: already answered wrong this round? ───────────────
    locked_users = game.get("locked_users", [])
    if user_id in locked_users:
        await query.answer(
            "⚠️ Kamu sudah menjawab salah di ronde ini!",
            show_alert=True,
        )
        return

    # ── Track participation (any button click = participated) ──
    participants = game.get("participants", [])
    if user_id not in participants:
        participants.append(user_id)
        game["participants"] = participants

    # ── Find question and validate answer ──────────────────────────────
    question = _find_question_by_id(question_id)
    if not question:
        await query.answer("❌ Pertanyaan tidak ditemukan.", show_alert=True)
        return

    correct_letter = question["correct"]

    if chosen_letter == correct_letter:
        # ══════════════════════════════════════════════════════════════
        #  CORRECT ANSWER
        # ══════════════════════════════════════════════════════════════

        # 1. Award point
        scores = game.get("scores", {})
        uid_str = str(user_id)
        scores[uid_str] = scores.get(uid_str, 0) + 1
        current_points = scores[uid_str]
        game["scores"] = scores

        await update_chat_game_state(chat_id, GAME_NAME, game)

        # 2. Acknowledge the callback (required before edits)
        await query.answer("✅ Benar!", show_alert=False)

        # 3. IMMEDIATELY remove inline buttons from the message
        try:
            await context.bot.edit_message_reply_markup(
                chat_id=chat_id,
                message_id=game.get("message_id"),
                reply_markup=None,
            )
        except Exception as e:
            logger.warning(f"[TC] Gagal hapus tombol: {e}")

        # 4. Cancel pending timeout job
        _cancel_pending_jobs(context, chat_id)

        correct_text = question["options"].get(correct_letter, "?")

        logger.info(
            f"[TC] {user_name} (ID: {user_id}) benar! "
            f"Skor: {current_points}/{WIN_SCORE} | Chat: {chat_id}"
        )

        # 5. Announce round winner
        await context.bot.send_message(
            chat_id=chat_id,
            text=(
                f"✅ <b>{user_name}</b> benar! +1 poin 🎉\n"
                f"Jawaban: <b>{correct_letter}. {correct_text}</b>\n"
                f"Skor: <b>{current_points}/{WIN_SCORE}</b>"
            ),
            parse_mode="HTML",
        )

        # 6. Check win condition
        if current_points >= WIN_SCORE:
            game_snap = await get_chat_game_state(chat_id, GAME_NAME)
            await _announce_winner(chat_id, context, user_name, scores, game_snap.get("participants", []) if game_snap else [])
            await clear_chat_game_state(chat_id, GAME_NAME)
            return

        # 7. Start next round
        await _start_new_round(chat_id, context, scores)

    else:
        # ══════════════════════════════════════════════════════════════
        #  WRONG ANSWER — One-Life Lockout
        # ══════════════════════════════════════════════════════════════

        # 1. Lock user for this round
        locked_users.append(user_id)
        game["locked_users"] = locked_users
        await update_chat_game_state(chat_id, GAME_NAME, game)

        # 2. Silent toast feedback — do NOT edit the message
        await query.answer(
            "❌ Salah! Kamu tidak bisa menjawab lagi di ronde ini.",
            show_alert=True,
        )

        logger.info(
            f"[TC] {user_name} (ID: {user_id}) salah & terkunci | "
            f"Q: {question_id} | Chat: {chat_id}"
        )


# ═══════════════════════════════════════════════════════════════════════════
#  ROUND ADVANCEMENT
# ═══════════════════════════════════════════════════════════════════════════

async def _start_new_round(
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    scores: dict,
):
    """Pick the next question, send it with inline buttons, schedule timeout."""
    question = await _pick_question(chat_id)
    if not question:
        await context.bot.send_message(
            chat_id=chat_id,
            text="❌ Pertanyaan habis! Game berakhir.",
        )
        # Announce current standings
        game = await get_chat_game_state(chat_id, GAME_NAME)
        if game:
            best = max(scores.values()) if scores else 0
            winners = [uid for uid, pts in scores.items() if pts == best]
            if winners:
                try:
                    member = await context.bot.get_chat_member(
                        chat_id, int(winners[0])
                    )
                    name = member.user.first_name
                except Exception:
                    name = f"User {winners[0]}"
                await _announce_winner(chat_id, context, name, scores)
        await clear_chat_game_state(chat_id, GAME_NAME)
        return

    reply_markup = _build_answer_keyboard(question)

    # Build mini-scoreboard
    scoreboard = await _build_scoreboard(chat_id, context, scores)

    msg = await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"⚡ <b>Ronde Berikutnya!</b>\n"
            + (f"\n{scoreboard}\n" if scoreboard else "\n")
            + f"❓ <b>{question['question']}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n\n"
            f"⏱️ <i>{ROUND_TIMEOUT} detik...</i>"
        ),
        parse_mode="HTML",
        reply_markup=reply_markup,
    )

    # Update state: new question, reset locks, new message_id
    # Preserve participants list across rounds
    prev_game = await get_chat_game_state(chat_id, GAME_NAME)
    carried_participants = prev_game.get("participants", []) if prev_game else []

    game_data = {
        "is_playing": True,
        "game_type": GAME_NAME,
        "scores": scores,
        "participants": carried_participants,
        "active_question_id": question["id"],
        "locked_users": [],
        "message_id": msg.message_id,
    }
    await update_chat_game_state(chat_id, GAME_NAME, game_data)

    logger.info(
        f"[TC] Ronde baru | Pertanyaan: {question['id']} | "
        f"Jawaban: {question['correct']} | Chat: {chat_id}"
    )

    # Schedule 15s timeout
    context.job_queue.run_once(
        _timeout_job,
        ROUND_TIMEOUT,
        data={"chat_id": chat_id, "question_id": question["id"]},
        name=f"tc_timeout_{chat_id}",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  SCOREBOARD HELPER
# ═══════════════════════════════════════════════════════════════════════════

async def _build_scoreboard(
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    scores: dict,
) -> str:
    """Build a mini scoreboard string for mid-round display."""
    if not scores:
        return ""

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    lines = []
    for uid, pts in sorted_scores[:5]:  # top 5
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        bar = "🟩" * pts + "⬜" * (WIN_SCORE - pts)
        lines.append(f"  {name}: {bar} ({pts}/{WIN_SCORE})")

    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════
#  JOBQUEUE: 15-SECOND TIMEOUT
# ═══════════════════════════════════════════════════════════════════════════

async def _timeout_job(context: ContextTypes.DEFAULT_TYPE):
    """Job callback: auto-progress round after 15 seconds of no correct answer.

    Anti-ghost guard: aborts if active_question_id has changed.
    """
    job = context.job
    chat_id = job.data["chat_id"]
    expected_question_id = job.data["question_id"]

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    # Anti-ghost: question ID must still match
    if game.get("active_question_id") != expected_question_id:
        return

    # 1. Remove inline buttons from the message
    message_id = game.get("message_id")
    if message_id:
        try:
            await context.bot.edit_message_reply_markup(
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=None,
            )
        except Exception as e:
            logger.warning(f"[TC] Timeout: gagal hapus tombol: {e}")

    # 2. Find correct answer text
    question = _find_question_by_id(expected_question_id)
    if question:
        correct_letter = question["correct"]
        correct_text = question["options"].get(correct_letter, "?")
        answer_display = f"{correct_letter}. {correct_text}"
    else:
        answer_display = "?"

    scores = game.get("scores", {})

    # 3. Announce timeout
    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"⏰ <b>Waktu habis!</b>\n\n"
            f"Tidak ada yang menjawab dengan benar.\n"
            f"Jawaban yang benar: <b>{answer_display}</b>"
        ),
        parse_mode="HTML",
    )

    logger.info(
        f"[TC] Timeout | Q: {expected_question_id} | "
        f"Jawaban: {answer_display} | Chat: {chat_id}"
    )

    # 4. Start next round
    await _start_new_round(chat_id, context, scores)


# ═══════════════════════════════════════════════════════════════════════════
#  WINNER ANNOUNCEMENT (First to 5)
# ═══════════════════════════════════════════════════════════════════════════

async def _announce_winner(
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    winner_name: str,
    scores: dict,
    participants: list | None = None,
):
    """Announce the Grand Winner and display final leaderboard."""
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    participants = participants or []
    is_practice = len(participants) <= 1

    # ── Global Leaderboard Credit ──
    if not is_practice:
        winner_uid = sorted_scores[0][0]
        from data.leaderboard import award_win
        await award_win(winner_uid)

    text = (
        f"🎊🎊🎊🎊🎊🎊🎊🎊🎊🎊\n\n"
        f"🏆 <b>GRAND WINNER!</b> 🏆\n\n"
        f"⚡ <b>{winner_name}</b> berhasil mencapai "
        f"<b>{WIN_SCORE} poin</b> duluan!\n\n"
        f"🎊🎊🎊🎊🎊🎊🎊🎊🎊🎊\n\n"
        f"📊 <b>Leaderboard Akhir:</b>\n"
    )

    medals = ["🥇", "🥈", "🥉"]
    for i, (uid, pts) in enumerate(sorted_scores):
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        medal = medals[i] if i < len(medals) else f"{i + 1}."
        bar = "🟩" * pts + "⬜" * (WIN_SCORE - pts)
        text += f"{medal} {name}: {bar} <b>{pts}</b> poin\n"

    if is_practice:
        text += "\n🏷️ <i>Mode Latihan — tidak dihitung ke Leaderboard.</i>\n"

    text += "\n🎉 Terima kasih sudah bermain Trivia Cepat!"

    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=chat_id, text=text, parse_mode="HTML",
        reply_markup=get_post_game_keyboard("trivia_cepat")
    )

    logger.info(f"[TC] Game selesai | Pemenang: {winner_name} | Chat: {chat_id}")


# ═══════════════════════════════════════════════════════════════════════════
#  SCORE DISPLAY (called by /skor via games_menu.py)
# ═══════════════════════════════════════════════════════════════════════════

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display current scores mid-game."""
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)

    if not game or not game.get("is_playing"):
        await update.message.reply_text(
            "📭 Belum ada game Trivia Cepat yang berjalan."
        )
        return

    scores = game.get("scores", {})
    if not scores:
        await update.message.reply_text("📊 Belum ada yang mendapat poin.")
        return

    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    text = f"📊 <b>Skor Trivia Cepat</b>\n\n"

    medals = ["🥇", "🥈", "🥉"]
    for i, (uid, pts) in enumerate(sorted_scores):
        try:
            member = await context.bot.get_chat_member(chat_id, int(uid))
            name = member.user.first_name
        except Exception:
            name = f"User {uid}"
        medal = medals[i] if i < len(medals) else "  "
        bar = "🟩" * pts + "⬜" * (WIN_SCORE - pts)
        text += f"{medal} {name}: {bar} <b>{pts}/{WIN_SCORE}</b>\n"

    text += f"\n🎯 Target: <b>{WIN_SCORE} poin</b>"

    await update.message.reply_text(text, parse_mode="HTML")


# ═══════════════════════════════════════════════════════════════════════════
#  END GAME (called by /udahan via games_menu.py)
# ═══════════════════════════════════════════════════════════════════════════

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Forcefully end the game via /udahan."""
    chat_id = update.effective_chat.id

    # Get state to clean up buttons
    game = await get_chat_game_state(chat_id, GAME_NAME)
    if game:
        message_id = game.get("message_id")
        if message_id:
            try:
                await context.bot.edit_message_reply_markup(
                    chat_id=chat_id,
                    message_id=message_id,
                    reply_markup=None,
                )
            except Exception:
                pass

    # Cancel all pending jobs
    _cancel_pending_jobs(context, chat_id)

    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text(
        "⛔ Game <b>Trivia Cepat</b> dibatalkan.",
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("trivia_cepat"),
    )

    logger.info(f"[TC] Game dibatalkan via /udahan | Chat: {chat_id}")
