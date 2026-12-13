"""
Duel Matematika — Free-For-All Math Competition Engine
======================================================
Architecture:
  - Dynamic Algorithmic Generation (zero JSON dataset)
  - SECURITY: No eval() — answer computed programmatically during generation
  - 3-Level Difficulty Escalation based on highest player score
  - "First to 5 Points" win condition
  - Manual /nyerah progression (no JobQueue timeouts)
  - Atomic state via asyncio.Lock + game_state.py
  - Negative answers allowed at Level 2/3
"""

import logging
import random

from telegram import Update
from telegram.ext import ContextTypes

from data.game_state import (
    get_chat_game_state,
    update_chat_game_state,
    clear_chat_game_state,
)

# ─── Constants ───────────────────────────────────────────────────────────────

GAME_NAME = "duel_matematika"
WIN_SCORE = 5


logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
#  DYNAMIC MATH GENERATOR ENGINE
#  SECURITY: No eval() — answer is calculated during generation.
# ═══════════════════════════════════════════════════════════════════════════

def _get_difficulty_level(scores: dict) -> int:
    """Determine difficulty based on the current highest score among players.

    Level 1 (score 0-1): Simple 2-operand addition/subtraction.
    Level 2 (score 2-3): Introduction of multiplication/division (KABATAKU).
    Level 3 (score 4+):  3-operand mixed operations.
    """
    if not scores:
        return 1
    max_score = max(scores.values())
    if max_score <= 1:
        return 1
    elif max_score <= 3:
        return 2
    else:
        return 3


def _generate_equation(level: int) -> tuple[str, int]:
    """Generate a math equation and its pre-computed answer.

    Returns:
        (equation_string, correct_answer)

    CRITICAL SECURITY: The correct answer is calculated programmatically
    during generation. Python's eval() is NEVER used.
    """
    if level == 1:
        return _generate_level_1()
    elif level == 2:
        return _generate_level_2()
    else:
        return _generate_level_3()


def _generate_level_1() -> tuple[str, int]:
    """Level 1: Simple 2-operand addition/subtraction.

    Operands range 1–99. Results are always non-negative.
    """
    a = random.randint(1, 99)
    b = random.randint(1, 99)
    op = random.choice(["+", "-"])

    if op == "+":
        answer = a + b
    else:
        # Guarantee non-negative for Level 1
        if a < b:
            a, b = b, a
        answer = a - b

    equation = f"{a} {op} {b}"
    return equation, answer


def _generate_level_2() -> tuple[str, int]:
    """Level 2: Multiplication/division with KABATAKU priority.

    Includes mixed expressions like "10 + 5 × 4" where operator
    precedence must be respected. Division always yields integers.
    Negative answers are allowed.
    """
    variant = random.choice(["pure_mul", "pure_div", "add_mul", "sub_mul"])

    if variant == "pure_mul":
        a = random.randint(2, 15)
        b = random.randint(2, 15)
        answer = a * b
        equation = f"{a} × {b}"

    elif variant == "pure_div":
        b = random.randint(2, 12)
        quotient = random.randint(2, 12)
        a = b * quotient  # guarantees integer division
        answer = quotient
        equation = f"{a} ÷ {b}"

    elif variant == "add_mul":
        # e.g. "10 + 5 × 4" → KABATAKU: 10 + (5*4) = 30
        a = random.randint(10, 99)
        b = random.randint(2, 15)
        c = random.randint(2, 15)
        answer = a + b * c
        equation = f"{a} + {b} × {c}"

    else:  # sub_mul
        # e.g. "10 - 5 × 4" → KABATAKU: 10 - (5*4) = -10
        # Negative answers allowed
        a = random.randint(10, 99)
        b = random.randint(2, 15)
        c = random.randint(2, 15)
        answer = a - b * c
        equation = f"{a} - {b} × {c}"

    return equation, answer


def _generate_level_3() -> tuple[str, int]:
    """Level 3: 3-operand mixed operations with KABATAKU priority.

    Negative answers are allowed. Division always yields integers.
    """
    template = random.choice([
        "add_mul", "sub_mul", "mul_add", "mul_sub", "div_add", "div_sub",
    ])

    if template == "add_mul":
        # e.g. "50 + 12 × 2" → 50 + 24 = 74
        a = random.randint(10, 50)
        b = random.randint(2, 12)
        c = random.randint(2, 12)
        equation = f"{a} + {b} × {c}"
        answer = a + b * c

    elif template == "sub_mul":
        # e.g. "50 - 12 × 2" → 50 - 24 = 26 (can be negative)
        a = random.randint(10, 50)
        b = random.randint(2, 12)
        c = random.randint(2, 12)
        equation = f"{a} - {b} × {c}"
        answer = a - b * c

    elif template == "mul_add":
        # e.g. "3 × 12 + 15" → 36 + 15 = 51
        a = random.randint(2, 12)
        b = random.randint(2, 12)
        c = random.randint(1, 30)
        equation = f"{a} × {b} + {c}"
        answer = a * b + c

    elif template == "mul_sub":
        # e.g. "3 × 12 - 15" → 36 - 15 = 21 (can be negative)
        a = random.randint(2, 12)
        b = random.randint(2, 12)
        c = random.randint(1, 50)
        equation = f"{a} × {b} - {c}"
        answer = a * b - c

    elif template == "div_add":
        # e.g. "24 ÷ 6 + 15" → 4 + 15 = 19
        b = random.randint(2, 12)
        quotient = random.randint(2, 12)
        a = b * quotient
        c = random.randint(1, 30)
        equation = f"{a} ÷ {b} + {c}"
        answer = quotient + c

    else:  # div_sub
        # e.g. "24 ÷ 6 - 15" → 4 - 15 = -11 (can be negative)
        b = random.randint(2, 12)
        quotient = random.randint(2, 12)
        a = b * quotient
        c = random.randint(1, 30)
        equation = f"{a} ÷ {b} - {c}"
        answer = quotient - c

    return equation, answer


# ═══════════════════════════════════════════════════════════════════════════
#  LEVEL LABEL HELPER
# ═══════════════════════════════════════════════════════════════════════════

_LEVEL_LABELS = {
    1: "🟢 Easy",
    2: "🟡 Medium",
    3: "🔴 Hard",
}


def _level_label(level: int) -> str:
    return _LEVEL_LABELS.get(level, "❓")


# ═══════════════════════════════════════════════════════════════════════════
#  GAME LIFECYCLE: START
# ═══════════════════════════════════════════════════════════════════════════

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initialize a new Duel Matematika FFA session.

    No lobby required — Round 1 starts immediately.
    """
    chat_id = update.effective_chat.id

    level = 1  # Always start at Level 1
    equation, answer = _generate_equation(level)

    game_data = {
        "is_playing": True,
        "game_type": GAME_NAME,
        "scores": {},
        "participants": [],
        "current_equation": equation,
        "correct_answer": answer,
        "round_active": True,
    }

    await update_chat_game_state(chat_id, GAME_NAME, game_data)

    logger.info(
        f"[DM] Game dimulai di chat {chat_id} | "
        f"Soal: {equation} | Jawaban: {answer}"
    )

    await update.callback_query.edit_message_text(
        f"🧮 <b>Duel Matematika</b> — Game dimulai!\n\n"
        f"📜 Siapa duluan sampai <b>{WIN_SCORE} poin</b>, dia pemenangnya!\n"
        f"🎯 Ketik jawaban langsung di chat.\n"
        f"🏳️ /nyerah — lewati soal ini\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 Difficulty: {_level_label(level)}\n\n"
        f"❓ <b>{equation} = ?</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━",
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  EQUATION BROADCAST HELPER
# ═══════════════════════════════════════════════════════════════════════════

async def _broadcast_equation(
    chat_id: int,
    context: ContextTypes.DEFAULT_TYPE,
    equation: str,
    level: int,
    scores: dict,
):
    """Generate and broadcast a new equation to the group."""
    # Build mini-scoreboard
    scoreboard = ""
    if scores:
        sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        for uid, pts in sorted_scores[:5]:  # top 5
            try:
                member = await context.bot.get_chat_member(chat_id, int(uid))
                name = member.user.first_name
            except Exception:
                name = f"User {uid}"
            bar = "🟩" * pts + "⬜" * (WIN_SCORE - pts)
            scoreboard += f"  {name}: {bar} ({pts}/{WIN_SCORE})\n"

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📊 Difficulty: {_level_label(level)}\n"
            + (f"\n{scoreboard}\n" if scoreboard else "\n")
            + f"❓ <b>{equation} = ?</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        ),
        parse_mode="HTML",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  ANSWER PROCESSING (Group 10 Router Target)
# ═══════════════════════════════════════════════════════════════════════════

async def process_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Evaluate a user's text input against the current equation's answer.

    Called from the Group 10 Ultimate Fallback router.
    """
    if not update.message or not update.message.text:
        return

    chat_id = update.effective_chat.id
    user_id = str(update.effective_user.id)
    user_name = update.effective_user.first_name

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing") or not game.get("round_active"):
        return

    # Sanitize input: strip whitespace
    user_text = update.message.text.strip()

    # Only process inputs that look like numbers (including negative)
    # This prevents random chat text from triggering "❌ Salah!"
    try:
        user_answer = int(user_text)
    except ValueError:
        return  # Not a number — silently ignore non-numeric chat

    # ── Track participation (correct or wrong) ──
    participants = game.get("participants", [])
    if user_id not in participants:
        participants.append(user_id)
        game["participants"] = participants

    correct_answer = game.get("correct_answer")

    if user_answer == correct_answer:
        # ── CORRECT: Award point (atomic via game_state lock) ──
        scores = game.get("scores", {})
        scores[user_id] = scores.get(user_id, 0) + 1
        current_points = scores[user_id]
        game["scores"] = scores
        game["round_active"] = False
        await update_chat_game_state(chat_id, GAME_NAME, game)

        logger.info(
            f"[DM] {user_name} (ID: {user_id}) benar! "
            f"Skor: {current_points}/{WIN_SCORE} | Chat: {chat_id}"
        )

        await update.message.reply_text(
            f"✅ <b>{user_name}</b> benar! +1 poin 🎉\n"
            f"Jawaban: <b>{correct_answer}</b>\n"
            f"Skor: <b>{current_points}/{WIN_SCORE}</b>",
            parse_mode="HTML",
        )

        # ── Check win condition: First to 5 ──
        if current_points >= WIN_SCORE:
            await _announce_winner(chat_id, context, user_name, scores, game.get("participants", []))
            await clear_chat_game_state(chat_id, GAME_NAME)
            return

        # ── Generate next equation ──
        level = _get_difficulty_level(scores)
        equation, answer = _generate_equation(level)

        game["current_equation"] = equation
        game["correct_answer"] = answer
        game["round_active"] = True
        await update_chat_game_state(chat_id, GAME_NAME, game)

        logger.info(
            f"[DM] Soal baru | Level: {level} | "
            f"Soal: {equation} | Jawaban: {answer} | Chat: {chat_id}"
        )

        await _broadcast_equation(chat_id, context, equation, level, scores)

    else:
        # ── WRONG: Explicit feedback ──
        await update.message.reply_text(
            f"❌ <b>{user_name}</b>, salah! Coba lagi~",
            parse_mode="HTML",
        )


# ═══════════════════════════════════════════════════════════════════════════
#  COMMAND: /nyerah (Manual Round Progression)
# ═══════════════════════════════════════════════════════════════════════════

async def nyerah_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Skip the current equation: reveal answer and generate a new one.

    Does NOT end the game. Does NOT deduct points.
    """
    chat_id = update.effective_chat.id

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return

    if not game.get("round_active"):
        await update.message.reply_text(
            "⏳ Soal ini sudah dijawab, tunggu soal berikutnya..."
        )
        return

    correct_answer = game.get("correct_answer")
    equation = game.get("current_equation", "?")
    scores = game.get("scores", {})

    # Mark current round as resolved
    game["round_active"] = False
    await update_chat_game_state(chat_id, GAME_NAME, game)

    await update.message.reply_text(
        f"🏳️ <b>Menyerah!</b>\n\n"
        f"Soal: <b>{equation}</b>\n"
        f"Jawaban yang benar: <b>{correct_answer}</b>",
        parse_mode="HTML",
    )

    # Generate next equation (recalculate difficulty)
    level = _get_difficulty_level(scores)
    new_equation, new_answer = _generate_equation(level)

    game["current_equation"] = new_equation
    game["correct_answer"] = new_answer
    game["round_active"] = True
    await update_chat_game_state(chat_id, GAME_NAME, game)

    logger.info(
        f"[DM] /nyerah | Soal baru | Level: {level} | "
        f"Soal: {new_equation} | Jawaban: {new_answer} | Chat: {chat_id}"
    )

    await _broadcast_equation(chat_id, context, new_equation, level, scores)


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
        f"🧮 <b>{winner_name}</b> berhasil mencapai "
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

    text += "\n🎉 Terima kasih sudah bermain Duel Matematika!"

    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=chat_id, text=text, parse_mode="HTML",
        reply_markup=get_post_game_keyboard("duel_matematika")
    )

    logger.info(f"[DM] Game selesai | Pemenang: {winner_name} | Chat: {chat_id}")


# ═══════════════════════════════════════════════════════════════════════════
#  SCORE DISPLAY (called by /skor via games_menu.py)
# ═══════════════════════════════════════════════════════════════════════════

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display current scores mid-game."""
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)

    if not game or not game.get("is_playing"):
        await update.message.reply_text(
            "📭 Belum ada game Duel Matematika yang berjalan."
        )
        return

    scores = game.get("scores", {})
    if not scores:
        await update.message.reply_text("📊 Belum ada yang mendapat poin.")
        return

    level = _get_difficulty_level(scores)
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)

    text = f"📊 <b>Skor Duel Matematika</b>  |  {_level_label(level)}\n\n"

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

    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text(
        "⛔ Game <b>Duel Matematika</b> dibatalkan.",
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("duel_matematika"),
    )

    logger.info(f"[DM] Game dibatalkan via /udahan | Chat: {chat_id}")
