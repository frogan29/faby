"""
Mind Meld (Pikiran Kita Sama?) — 2-Player Intimate DM Mini-Game
================================================================
Architecture:
  - Cross-Chat State Bridging: game lives under group chat_id,
    answers collected via Private DMs
  - DM Interceptor: route_input_based_on_state (Group 10) routes
    private messages here via process_dm_answer()
  - Atomic Mutability: asyncio.Lock via game_state.py APIs
  - Anti-Zombie: 10-minute JobQueue timeout (no asyncio.sleep)
  - Exact Match scoring with Sassy/Roasting templates
"""

import asyncio
import json
import logging
import random
import re
from pathlib import Path

from telegram import Update
from telegram.ext import ContextTypes

from data.game_state import (
    get_chat_game_state,
    update_chat_game_state,
    clear_chat_game_state,
    find_game_for_user,
)
from data.user import owner_id, partner_id, group_chat_id

# ─── Constants ───────────────────────────────────────────────────────────────

GAME_NAME = "mind_meld"
WORD_COUNT = 5
GAME_TIMEOUT = 600  # 10 minutes



# ─── Absolute Paths ──────────────────────────────────────────────────────────

_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
WORDS_FILE = _DATA_DIR / "mind_meld_words.json"

# ─── RAM Cache ───────────────────────────────────────────────────────────────

_WORDS_CACHE = None

logger = logging.getLogger(__name__)

# ─── Dedicated Lock for DM answer processing ────────────────────────────────
# Needed because two players may submit answers at the exact same millisecond.
# This wraps a full read-modify-write cycle on the game state, separate from
# the game_state.py global lock to avoid nested-lock deadlocks.
_dm_answer_lock = asyncio.Lock()

# ═══════════════════════════════════════════════════════════════════════════
#  WORD LOADER (RAM Cache)
# ═══════════════════════════════════════════════════════════════════════════

def _load_words_sync() -> list:
    """Load words into RAM cache; single disk read on first call."""
    global _WORDS_CACHE
    if _WORDS_CACHE is not None:
        return _WORDS_CACHE

    if not WORDS_FILE.exists():
        logger.error(f"[MM] File kata tidak ditemukan: {WORDS_FILE}")
        _WORDS_CACHE = []
        return _WORDS_CACHE

    try:
        with open(WORDS_FILE, "r", encoding="utf-8") as f:
            _WORDS_CACHE = json.load(f)
    except Exception as e:
        logger.error(f"[MM] Gagal memuat kata: {e}")
        _WORDS_CACHE = []

    return _WORDS_CACHE


# ═══════════════════════════════════════════════════════════════════════════
#  CASUAL MODE STRING SANITIZATION
# ═══════════════════════════════════════════════════════════════════════════

def _sanitize(text: str) -> str:
    """Strip all punctuation, lowercase, and trim whitespace."""
    return re.sub(r'[^a-zA-Z0-9\s]', '', text).lower().strip()


# ═══════════════════════════════════════════════════════════════════════════
#  JOB CANCELLATION HELPER
# ═══════════════════════════════════════════════════════════════════════════

def _cancel_timeout_job(context: ContextTypes.DEFAULT_TYPE, gid: int):
    """Cancel the pending 10-minute timeout job for this game."""
    for job in context.job_queue.get_jobs_by_name(f"mm_timeout_{gid}"):
        job.schedule_removal()


# ═══════════════════════════════════════════════════════════════════════════
#  SASSY ROASTING TEMPLATES
# ═══════════════════════════════════════════════════════════════════════════

SASSY_TEMPLATES = {
    0: "Beneran pacaran atau cuma temen nugas? 💀",
    20: "Nyambungnya dikit banget... yakin udah kenal lama? 😬",
    40: "Hmm pas-pasan. Mungkin perlu liburan bareng biar lebih nyatu! 🤷",
    60: "Lumayan nyambung sih, tapi masih banyak PR buat saling ngerti! 😏",
    80: "Hampir telepati! Satu lagi dikit dan kalian resmi soulmate 🔥",
    100: "Telepati tingkat dewa! Nikah besok gih! 💍✨",
}


# ═══════════════════════════════════════════════════════════════════════════
#  GAME LIFECYCLE: START
# ═══════════════════════════════════════════════════════════════════════════

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Initialize a Mind Meld session: pick 5 words, DM both players."""
    gid = update.effective_chat.id

    # ── Load words ──
    words_pool = await asyncio.to_thread(_load_words_sync)
    if not words_pool or len(words_pool) < WORD_COUNT:
        await update.callback_query.edit_message_text(
            "❌ Maaf, data kata belum tersedia atau kurang dari 5."
        )
        return

    selected_words = random.sample(words_pool, WORD_COUNT)

    # ── Resolve player names ──
    players_info = {}
    player_ids = [str(owner_id), str(partner_id)]

    for pid_str in player_ids:
        pid = int(pid_str)
        try:
            member = await context.bot.get_chat_member(gid, pid)
            name = member.user.first_name
        except Exception:
            name = f"Player {pid_str}"
        players_info[pid_str] = {
            "answers": [],
            "finished": False,
            "name": name,
        }

    # ── Build game state ──
    game_data = {
        "is_playing": True,
        "game_type": GAME_NAME,
        "words": selected_words,
        "current_word_index": {pid: 0 for pid in player_ids},
        "players": players_info,
        "group_chat_id": gid,
    }

    await update_chat_game_state(gid, GAME_NAME, game_data)

    logger.info(
        f"[MM] Game dimulai di chat {gid} | "
        f"Kata: {selected_words}"
    )

    # ── Announce in group ──
    p_names = [p["name"] for p in players_info.values()]
    await update.callback_query.edit_message_text(
        f"🧠 <b>Mind Meld — Pikiran Kita Sama?</b>\n\n"
        f"Game dimulai untuk <b>{p_names[0]}</b> & <b>{p_names[1]}</b>!\n\n"
        f"📩 Cek DM kalian masing-masing.\n"
        f"Bot akan kirim <b>5 kata</b>, balas dengan <b>1 kata pertama</b> "
        f"yang terlintas di pikiran kalian.\n\n"
        f"⏱️ Batas waktu: <b>10 menit</b>\n"
        f"🤫 Jangan ngintip jawaban pasangan ya!",
        parse_mode="HTML",
    )

    # ── DM both players with Kata 1 ──
    first_word = selected_words[0]
    dm_success = True

    for pid_str in player_ids:
        pid = int(pid_str)
        try:
            await context.bot.send_message(
                chat_id=pid,
                text=(
                    f"🧠 <b>Mind Meld dimulai!</b>\n\n"
                    f"Balas pesan ini dengan <b>1 kata pertama</b> "
                    f"yang terlintas di pikiranmu.\n"
                    f"Jangan mikir lama-lama ya!\n\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📝 <b>Kata 1/{WORD_COUNT}: {first_word}</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━"
                ),
                parse_mode="HTML",
            )
        except Exception as e:
            logger.error(f"[MM] Gagal DM user {pid}: {e}")
            dm_success = False
            await context.bot.send_message(
                chat_id=gid,
                text=(
                    f"❌ Gagal mengirim DM ke <b>{players_info[pid_str]['name']}</b>!\n"
                    f"Pastikan sudah pernah chat bot secara personal.\n"
                    f"Game dibatalkan."
                ),
                parse_mode="HTML",
            )
            await clear_chat_game_state(gid, GAME_NAME)
            return

    # ── Schedule 10-minute timeout ──
    context.job_queue.run_once(
        _mind_meld_timeout_job,
        when=GAME_TIMEOUT,
        data={"group_chat_id": gid},
        name=f"mm_timeout_{gid}",
    )


# ═══════════════════════════════════════════════════════════════════════════
#  DM ANSWER INTERCEPTOR (Called by Group 10 Router)
# ═══════════════════════════════════════════════════════════════════════════

async def process_dm_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Intercept a private chat text message as a Mind Meld answer.

    Called by route_input_based_on_state when chat.type == 'private'.
    Returns True if intercepted, False if user is not an active player.
    """
    if not update.message or not update.message.text:
        return False

    user_id = str(update.effective_user.id)

    # ── Find the group game this user belongs to ──
    target_chat_id, game = await find_game_for_user(GAME_NAME, user_id)

    if target_chat_id is None or game is None:
        return False  # User is not in an active Mind Meld game

    # ── Check if player already finished ──
    player = game.get("players", {}).get(user_id)
    if not player or player.get("finished"):
        return False

    # ── Sanitize input ──
    raw_text = update.message.text.strip()
    answer = _sanitize(raw_text)

    if not answer:
        await update.message.reply_text(
            "⚠️ Jawaban tidak valid. Balas dengan 1 kata ya!"
        )
        return True

    # ── Atomic read-modify-write under dedicated lock ──
    async with _dm_answer_lock:
        # Re-read state to ensure freshness (another player may have written)
        fresh_game = await get_chat_game_state(target_chat_id, GAME_NAME)
        if not fresh_game or not fresh_game.get("is_playing"):
            return True  # Game ended while waiting for lock

        fresh_player = fresh_game["players"].get(user_id)
        if not fresh_player or fresh_player.get("finished"):
            return True

        # Append answer
        fresh_player["answers"].append(answer)

        # Advance word index
        word_idx = fresh_game["current_word_index"].get(user_id, 0)
        next_idx = word_idx + 1
        fresh_game["current_word_index"][user_id] = next_idx

        # Check if player finished all 5 words
        if len(fresh_player["answers"]) >= WORD_COUNT:
            fresh_player["finished"] = True

        # Save atomically
        await update_chat_game_state(target_chat_id, GAME_NAME, fresh_game)

        # Snapshot values for response (outside lock scope)
        player_finished = fresh_player["finished"]
        both_finished = all(
            p.get("finished") for p in fresh_game["players"].values()
        )
        words = fresh_game.get("words", [])
        game_snapshot = fresh_game.copy() if both_finished else None

    # ── Reply to player's DM ──
    if player_finished:
        # This player is done
        if both_finished:
            await update.message.reply_text(
                "✅ Tercatat! Semua jawaban sudah lengkap.\n\n"
                "🎉 Kedua pemain sudah selesai! "
                "Cek grup untuk hasilnya~ 🧠"
            )
        else:
            await update.message.reply_text(
                "✅ Tercatat!\n\n"
                "🎉 Kamu sudah selesai menjawab semua 5 kata!\n"
                "⏳ Tunggu pasanganmu menyelesaikan jawaban mereka..."
            )
    else:
        # Send next word
        next_word = words[next_idx] if next_idx < len(words) else "?"
        await update.message.reply_text(
            f"✅ Tercatat!\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>Kata {next_idx + 1}/{WORD_COUNT}: {next_word}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML",
        )

    # ── Both finished → broadcast results to group ──
    if both_finished and game_snapshot:
        _cancel_timeout_job(context, target_chat_id)
        await _calculate_and_broadcast(
            context, target_chat_id, game_snapshot
        )
        await clear_chat_game_state(target_chat_id, GAME_NAME)

    return True


# ═══════════════════════════════════════════════════════════════════════════
#  SCORING & SASSY BROADCAST
# ═══════════════════════════════════════════════════════════════════════════

async def _calculate_and_broadcast(
    context: ContextTypes.DEFAULT_TYPE,
    group_chat_id_val: int,
    game: dict,
):
    """Compute exact-match scoring and broadcast sassy results to the group."""
    words = game.get("words", [])
    player_ids = list(game.get("players", {}).keys())

    if len(player_ids) < 2:
        return

    p1_id, p2_id = player_ids[0], player_ids[1]
    p1 = game["players"][p1_id]
    p2 = game["players"][p2_id]

    p1_name = p1.get("name", "Player 1")
    p2_name = p2.get("name", "Player 2")
    p1_answers = p1.get("answers", [])
    p2_answers = p2.get("answers", [])

    # ── Build result table ──
    matches = []
    table_rows = []

    for i in range(WORD_COUNT):
        word = words[i] if i < len(words) else "?"
        a1 = p1_answers[i] if i < len(p1_answers) else "-"
        a2 = p2_answers[i] if i < len(p2_answers) else "-"
        is_match = (a1 == a2) and a1 != "-"
        matches.append(is_match)

        icon = "✅" if is_match else "❌"
        table_rows.append(f"│ {word:<10} │ {a1:<10} │ {a2:<10} │ {icon} │")

    match_count = sum(matches)
    percentage = match_count * 20

    # ── Get sassy comment ──
    sassy = SASSY_TEMPLATES.get(percentage, "Hmm, menarik... 🤔")

    # ── Update Mind Meld Record in Global Leaderboard ──
    from data.leaderboard import update_mind_meld_record, get_leaderboard
    record_broken = await update_mind_meld_record(percentage)
    lb_data = await get_leaderboard()
    current_max = lb_data.get("records", {}).get("mind_meld_max", 0)

    # ── Build final message ──
    header = (
        f"🧠 <b>HASIL MIND MELD — Pikiran Kita Sama?</b>\n\n"
        f"👫 <b>{p1_name}</b> vs <b>{p2_name}</b>\n\n"
    )

    # Table header
    col1 = "Kata"
    col2 = p1_name[:8]
    col3 = p2_name[:8]
    table = (
        f"<pre>"
        f"┌{'─' * 12}┬{'─' * 12}┬{'─' * 12}┬────┐\n"
        f"│ {col1:<10} │ {col2:<10} │ {col3:<10} │    │\n"
        f"├{'─' * 12}┼{'─' * 12}┼{'─' * 12}┼────┤\n"
    )

    for row in table_rows:
        table += row + "\n"

    table += (
        f"└{'─' * 12}┴{'─' * 12}┴{'─' * 12}┴────┘"
        f"</pre>\n\n"
    )

    score_line = (
        f"🎯 <b>Kecocokan: {match_count}/{WORD_COUNT} ({percentage}%)</b>\n\n"
    )

    sassy_line = f"💬 <i>\"{sassy}\"</i>"

    # ── Record line ──
    if record_broken:
        record_line = f"\n\n🏆 <b>REKOR BARU!</b> Rekor Telepati Tertinggi Kita: <b>{percentage}%</b> 🎉"
    else:
        record_line = f"\n\n🧠 Rekor Telepati Tertinggi Kita: <b>{current_max}%</b>"

    full_message = header + table + score_line + sassy_line + record_line

    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=group_chat_id_val,
        text=full_message,
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("mind_meld"),
    )

    logger.info(
        f"[MM] Hasil broadcast ke {group_chat_id_val}: "
        f"{match_count}/{WORD_COUNT} ({percentage}%) | Record broken: {record_broken}"
    )


# ═══════════════════════════════════════════════════════════════════════════
#  TIMEOUT JOB CALLBACK
# ═══════════════════════════════════════════════════════════════════════════

async def _mind_meld_timeout_job(context: ContextTypes.DEFAULT_TYPE):
    """Job callback: cancel game after 10 minutes if not completed."""
    job = context.job
    gid = job.data["group_chat_id"]

    game = await get_chat_game_state(gid, GAME_NAME)
    if not game or not game.get("is_playing"):
        return  # Already finished naturally

    # ── Identify who didn't finish ──
    unfinished = []
    for uid, player in game.get("players", {}).items():
        if not player.get("finished"):
            unfinished.append(player.get("name", f"User {uid}"))

    unfinished_str = ", ".join(unfinished) if unfinished else "kedua pemain"

    await clear_chat_game_state(gid, GAME_NAME)

    from handlers.games_menu import get_post_game_keyboard
    await context.bot.send_message(
        chat_id=gid,
        text=(
            f"⏰ <b>Mind Meld timeout!</b>\n\n"
            f"Waktu 10 menit habis. <b>{unfinished_str}</b> belum "
            f"selesai menjawab.\n"
            f"Game dibatalkan. Coba lagi nanti ya! 🫠"
        ),
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("mind_meld"),
    )

    logger.info(f"[MM] Game timeout di chat {gid}")


# ═══════════════════════════════════════════════════════════════════════════
#  END GAME (called by /udahan via games_menu.py)
# ═══════════════════════════════════════════════════════════════════════════

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Forcefully end the game via /udahan."""
    chat_id = update.effective_chat.id

    _cancel_timeout_job(context, chat_id)
    await clear_chat_game_state(chat_id, GAME_NAME)

    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text(
        "⛔ Game <b>Mind Meld</b> dibatalkan.",
        parse_mode="HTML",
        reply_markup=get_post_game_keyboard("mind_meld"),
    )


# ═══════════════════════════════════════════════════════════════════════════
#  SHOW SCORES (no live scoring for this game)
# ═══════════════════════════════════════════════════════════════════════════

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Mind Meld doesn't have live scoring — results shown at the end."""
    game = await get_chat_game_state(update.effective_chat.id, GAME_NAME)
    if not game or not game.get("is_playing"):
        await update.message.reply_text(
            "📭 Belum ada game Mind Meld yang berjalan."
        )
        return

    # Show progress instead
    players = game.get("players", {})
    lines = ["🧠 <b>Mind Meld — Progress</b>\n"]

    for uid, player in players.items():
        name = player.get("name", f"User {uid}")
        answered = len(player.get("answers", []))
        finished = "✅" if player.get("finished") else "⏳"
        lines.append(f"{finished} {name}: {answered}/{WORD_COUNT} kata dijawab")

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
    )
