import html
import random
import logging
from telegram import Update
from telegram.ext import ContextTypes
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state

GAME_NAME = "tebakangka"

def get_max_range(round_num: int) -> int:
    if round_num <= 2:
        return 50
    elif round_num <= 4:
        return 100
    else:
        return 500

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_name = update.effective_user.first_name

    game_data = {
        "is_playing": True,
        "scores": {},
        "participants": [],
        "round": 1,
        "max_rounds": 5,
        "target": random.randint(1, get_max_range(1)),
        "last_correct_user": None,
    }

    logging.info(f"[TebakAngka] Game dimulai di chat {chat_id} | Target: {game_data['target']}")
    await update_chat_game_state(chat_id, GAME_NAME, game_data)

    await update.callback_query.edit_message_text(
        f"🎮 <b>Game Tebak Angka dimulai!</b>\n"
        f"Ada {game_data['max_rounds']} ronde. Tebak angka dari 1-{get_max_range(1)}!\n"
        f"Skor dihitung berdasarkan siapa yang berhasil menebak lebih banyak dalam 5 ronde.\n\n"
        f"Silakan mulai menebak dengan kirim angka.",
        parse_mode="HTML"
    )

async def process_guess(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    user_name = update.effective_user.first_name
    message = update.effective_message

    game = await get_chat_game_state(chat_id, GAME_NAME)
    if not game or not game.get("is_playing"):
        return  # Tidak ada game aktif

    if game["round"] > game["max_rounds"]:
        return  # Game sudah selesai tapi belum dibersihkan

    try:
        guess = int(message.text)
    except ValueError:
        return  # Bukan angka

    # Track participation (correct or wrong)
    uid_str = str(user_id)
    participants = game.get("participants", [])
    if uid_str not in participants:
        participants.append(uid_str)
        game["participants"] = participants

    target = game["target"]
    if guess == target:
        game["scores"][str(user_id)] = game["scores"].get(str(user_id), 0) + 1
        game["last_correct_user"] = user_id
        response = f"✅ {user_name} berhasil menebak angka yang benar ({target})!\n"

        game["round"] += 1
        if game["round"] > game["max_rounds"]:
            game["is_playing"] = False
            await update_chat_game_state(chat_id, GAME_NAME, game)

            scores = game["scores"]
            if not scores:
                result_text = "Tidak ada yang berhasil menebak angka 😅"
            else:
                sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
                max_score = sorted_scores[0][1]
                winners = [uid for uid, score in sorted_scores if score == max_score]

                result_text = "🏁 <b>Game selesai!</b> Skor akhir:\n"
                for uid, score in sorted_scores:
                    name = await context.bot.get_chat_member(chat_id, int(uid))
                    result_text += f"- {html.escape(name.user.first_name)}: {score}\n"

                if len(winners) == 1:
                    winner_name = await context.bot.get_chat_member(chat_id, int(winners[0]))
                    result_text += f"\n🥇 <b>Pemenang:</b> {html.escape(winner_name.user.first_name)}!"

                    # ── Global Leaderboard Credit ──
                    is_practice = len(game.get("participants", [])) <= 1
                    if not is_practice:
                        from data.leaderboard import award_win
                        await award_win(winners[0])
                else:
                    result_text += "\n🤝 <b>Hasil seri!</b>"

                # Practice mode label
                is_practice = len(game.get("participants", [])) <= 1
                if is_practice:
                    result_text += "\n\n🏷️ <i>Mode Latihan — tidak dihitung ke Leaderboard.</i>"

            from handlers.games_menu import get_post_game_keyboard
            await message.reply_text(result_text, parse_mode="HTML", reply_markup=get_post_game_keyboard("tebakangka"))
            await clear_chat_game_state(chat_id, GAME_NAME)
            return
        else:
            new_max_range = get_max_range(game["round"])
            game["target"] = random.randint(1, new_max_range)
            logging.info(f"[TebakAngka] Ronde {game['round']} | Target baru: {game['target']}")
            response += f"⏭️ Masuk ke ronde {game['round']}! Silakan tebak angka dari 1-{new_max_range}."
    else:
        diff = abs(guess - target)
        if diff <= 5:
            clue = " (Mendidih! 🔥 Dikit lagi!)"
        elif diff <= 15:
            clue = " (Panas! 🌡️ Udah deket!)"
        elif diff <= 30:
            clue = " (Hangat 🌤️ Lumayan...)"
        else:
            clue = " (Dingin Beku 🥶 Jauh banget!)"

        if guess < target:
            response = f"🔼 {user_name}, terlalu kecil!{clue}"
        else:
            response = f"🔽 {user_name}, terlalu besar!{clue}"

    await update_chat_game_state(chat_id, GAME_NAME, game)
    await message.reply_text(response)

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await clear_chat_game_state(chat_id, GAME_NAME)
    from handlers.games_menu import get_post_game_keyboard
    await update.effective_message.reply_text("⛔ Game Tebak Angka dibatalkan.", reply_markup=get_post_game_keyboard("tebakangka"))

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    game = await get_chat_game_state(chat_id, GAME_NAME)

    if not game or not game.get("is_playing"):
        await update.effective_message.reply_text("📭 Belum ada game yang berjalan.")
        return

    scores = game.get("scores", {})
    if not scores:
        await update.effective_message.reply_text("📊 Belum ada yang berhasil menebak dengan benar.")
        return

    text = f"📊 <b>Skor saat ini (Ronde {game['round']} dari {game['max_rounds']}):</b>\n"
    for uid, score in scores.items():
        member = await context.bot.get_chat_member(chat_id, int(uid))
        text += f"- {html.escape(member.user.first_name)}: {score}\n"

    await update.effective_message.reply_text(text, parse_mode="HTML")
