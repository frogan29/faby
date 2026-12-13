import asyncio
import random
from telegram import Update
from telegram.ext import ContextTypes
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state

GAME_KEY = "telepon_kaleng"

SABOTAGE_STYLES = [
    "Bahasa Gen Z / TikTok Brainrot (pake kata skibidi, mewing, sigma, rizz, dll)",
    "Penyair Kuno yang Dramatis (pake bahasa sastra lebay)",
    "Preman Pasar yang Ngegas tapi baik hati",
    "Birokrat / Bahasa Hukum Kaku (pake pasal, kebijakan)",
    "Bocil Epep yang marah-marah",
    "Customer Service ramah tamah berlebihan"
]

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    from handlers.gemini.ai_control import get_ai_state
    if not await get_ai_state():
        await update.callback_query.edit_message_text(
            "⚠️ <b>Teleponnya lagi di service.</b> Nyalakan AI terlebih dahulu!",
            parse_mode="HTML"
        )
        return

    sender_id = update.effective_user.id
    sender_name = update.effective_user.first_name

    state = {
        "is_playing": True,
        "phase": "WAITING_FOR_SECRET",
        "guess_count": 15,
        "clue_count": 0,
        "participants": [],
        "players": {str(sender_id): {"name": sender_name}}
    }
    await update_chat_game_state(chat_id, GAME_KEY, state)

    text = (
        f"☎️ <b>TELEPON KALENG RUSAK</b> ☎️\n\n"
        f"Game dimulai! <b>{sender_name}</b> perlu membisikkan sesuatu ke bot.\n\n"
        f"📩 <b>{sender_name}</b>, silakan cek DM bot dan kirim pesan rahasiamu (1-2 kalimat).\n"
        f"Nanti AI akan 'menyabotase' pesan itu, dan pasanganmu harus menebak aslinya!\n\n"
        f"⏳ Batas waktu kirim DM: <b>5 menit</b>."
    )
    await update.callback_query.edit_message_text(text, parse_mode="HTML")

    context.job_queue.run_once(
        _timeout_job,
        when=300,
        data={"chat_id": chat_id, "phase": "WAITING_FOR_SECRET"},
        name=f"tk_timeout_{chat_id}",
    )

async def _timeout_job(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    chat_id = job.data["chat_id"]
    state = await get_chat_game_state(chat_id, GAME_KEY)

    if not state or not state.get("is_playing"):
        return
    
    if state.get("phase") == job.data["phase"]:
        await clear_chat_game_state(chat_id, GAME_KEY)
        from handlers.games_menu import get_post_game_keyboard
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"⏰ <b>Waktu Habis!</b>\n\nGame dibatalkan karena tidak ada pesan rahasia yang masuk (Timeout 5 Menit).",
            parse_mode="HTML",
            reply_markup=get_post_game_keyboard(GAME_KEY)
        )

def _cancel_timeout_job(context: ContextTypes.DEFAULT_TYPE, chat_id: int):
    for job in context.job_queue.get_jobs_by_name(f"tk_timeout_{chat_id}"):
        job.schedule_removal()

async def process_dm_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not update.message or not update.message.text:
        return False

    user_id = str(update.effective_user.id)
    from data.game_state import find_game_for_user
    target_chat_id, game = await find_game_for_user(GAME_KEY, user_id)

    if target_chat_id is None or game is None:
        return False

    if game.get("phase") != "WAITING_FOR_SECRET":
        return False

    secret_message = update.message.text.strip()
    
    _cancel_timeout_job(context, target_chat_id)

    msg = await update.message.reply_text("📞 Menyabotase pesanmu...")

    style = random.choice(SABOTAGE_STYLES)
    prompt = (
        f"Ubah pesan rahasia berikut menjadi versi 'Telepon Kaleng Rusak' dengan gaya persona ini: {style}\n\n"
        f"Pesan Rahasia: {secret_message}\n\n"
        f"Hasil sabotasemu TIDAK BOLEH mengandung kata-kata penting yang terlalu jelas dari pesan asli. Buat jadi absurd tapi intinya secara aneh masih sedikit nyambung."
    )
    system_override = "Kamu adalah operator telepon kaleng rusak. DILARANG KERAS memperkenalkan diri, menyapa nama, atau menyebut dirimu Faby. Langsung berikan hasil pesan sabotase saja."

    from ai.gemini_service import generate_gemini_response
    response = await generate_gemini_response(prompt, update.effective_user.id, system_override)

    if response.get("type") != "text" or not response.get("content"):
        await msg.edit_text("❌ Jaringan telepon sedang jelek. AI gagal menyabotase pesan. Silakan coba kirim ulang pesannya.")
        return True

    sabotaged_message = response["content"].strip()

    game["phase"] = "WAITING_FOR_GUESS"
    game["secret_message"] = secret_message
    game["sabotaged_message"] = sabotaged_message
    await update_chat_game_state(target_chat_id, GAME_KEY, game)

    await msg.edit_text(f"✅ Pesanmu sudah disabotase dan diteruskan ke grup!\n\nHasil sabotase:\n<i>{sabotaged_message}</i>", parse_mode="HTML")

    sender_name = game["players"][user_id]["name"]
    group_text = (
        f"☎️ <b>TELEPON KALENG BERDERING!</b>\n\n"
        f"Pesan rahasia dari <b>{sender_name}</b> telah disabotase!\n\n"
        f"🗣️ <i>\"{sabotaged_message}\"</i>\n\n"
        f"Tebak apa makna sebenarnya dari pesan di atas!\n"
        f"Kalian punya batas nyawa <b>15 tebakan</b>.\n"
        f"Ketik tebakan kalian langsung di chat ini."
    )
    await context.bot.send_message(chat_id=target_chat_id, text=group_text, parse_mode="HTML")

    return True

async def process_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user = update.effective_user
    user_id = str(user.id)
    guess = update.message.text.strip()

    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return
    
    if state.get("phase") != "WAITING_FOR_GUESS":
        return

    if user_id in state.get("players", {}):
        return

    participants = state.get("participants", [])
    if user_id not in participants:
        participants.append(user_id)
        
    guess_count = state.get("guess_count", 15)
    secret_message = state.get("secret_message", "")
    
    holding_msg = await update.message.reply_text("📞 <i>Mengecek tebakan...</i>", parse_mode="HTML")

    mega_prompt = (
        f"Pesan Rahasia Asli: {secret_message}\n\n"
        f"Tebakan dari {user.first_name}: {guess}\n"
    )

    system_override = (
        "Kamu adalah juri Telepon Kaleng Rusak.\n"
        "User akan mencoba menebak makna atau kata-kata dari Pesan Rahasia Asli berdasarkan tebakan yang diberikan.\n\n"
        "ATURAN MUTLAK:\n"
        "1. Jika tebakan user salah atau kurang tepat intinya, kamu WAJIB mengawali balasanmu dengan 'SALAH: '. Teks setelahnya adalah ejekan singkat (roasting) karena tebakannya meleset. JANGAN bocorkan pesan aslinya.\n"
        "2. Jika user berhasil menebak inti dari pesan secara akurat (maknanya sama), balas dengan 'VICTORY: [Pujian singkat untuk pemain]'.\n"
        "3. Kamu dilarang keras membalas dengan awalan lain selain 'SALAH: ' atau 'VICTORY: '."
    )

    from ai.gemini_service import generate_gemini_response
    ai_response = await generate_gemini_response(mega_prompt, user_id, system_override)

    if ai_response.get("type") != "text" or not ai_response.get("content"):
        await holding_msg.edit_text("⏳ <i>Sinyal telepon kaleng terganggu... AI gagal memproses kata tersebut. Coba tebakan lain!</i>", parse_mode="HTML")
        return

    result = ai_response["content"].strip()

    if result.startswith("VICTORY:"):
        praise = result.replace("VICTORY:", "").strip()
        await _handle_victory(chat_id, holding_msg, user.id, user.first_name, participants, secret_message, praise)
    else:
        guess_count -= 1
        state["guess_count"] = guess_count
        state["participants"] = participants
        await update_chat_game_state(chat_id, GAME_KEY, state)

        roast = result.replace("SALAH:", "").strip()
        if not roast:
            roast = "Tebakannya meleset!"
            
        final_text = f"❌ <b>SALAH!</b>\n<i>\"{roast}\"</i>\n\n(Sisa kesempatan: {guess_count})"
        await holding_msg.edit_text(final_text, parse_mode="HTML")
        
        if guess_count <= 0:
            await _handle_defeat(update, context, chat_id, secret_message)

async def _handle_victory(chat_id, message, winner_id, winner_name, participants, secret_message, praise):
    from handlers.games_menu import get_post_game_keyboard
    
    win_awarded = False
    if len(participants) > 1:
        from data.leaderboard import award_points
        await award_points(winner_id, 10)
        for uid in participants:
            if uid != winner_id:
                await award_points(uid, 5)
        win_awarded = True

    await clear_chat_game_state(chat_id, GAME_KEY)

    text = (
        f"🎉 <b>TEBAKAN BENAR!</b> 🎉\n\n"
        f"<b>{winner_name}</b> berhasil memecahkan makna pesan rahasia!\n"
        f"<i>\"{praise}\"</i>\n\n"
        f"🗣️ <b>PESAN ASLI:</b>\n"
        f"<i>{secret_message}</i>\n\n"
    )

    if win_awarded:
         text += f"⚜️ <b>{winner_name}</b> mendapatkan +10 Poin (Solver)!\n"
         text += "🤝 <b>Rekan lainnya</b> mendapatkan +5 Poin (Asisten)!"
    else:
         text += "🏷️ <b>Mode Latihan</b>: Kamu butuh lebih dari 1 pemain untuk mendapatkan skor leaderboard!"

    keyboard = get_post_game_keyboard(GAME_KEY)
    await message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)


async def _handle_defeat(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id, secret_message):
    from handlers.games_menu import get_post_game_keyboard
    
    await clear_chat_game_state(chat_id, GAME_KEY)

    text = (
        f"💀 <b>KESEMPATAN HABIS...</b> 💀\n\n"
        f"Kalian gagal menebak makna pesan yang disabotase.\n\n"
        f"📖 <b>PESAN RAHASIA ASLI ADALAH:</b>\n"
        f"<i>{secret_message}</i>"
    )

    keyboard = get_post_game_keyboard(GAME_KEY)
    await context.bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=keyboard)


async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return

    _cancel_timeout_job(context, chat_id)

    from handlers.games_menu import get_post_game_keyboard
    secret_message = state.get("secret_message", "Belum ada pesan rahasia yang terkirim")
    await clear_chat_game_state(chat_id, GAME_KEY)
    
    text = (
        f"☎️ <b>TELEPON KALENG DIPUTUS (Nyerah)</b>\n\n"
        f"Kalian menyerah menebak pesan...\n\n"
        f"Pesan Rahasia Asli: <b>{secret_message}</b>"
    )
    
    keyboard = get_post_game_keyboard(GAME_KEY)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return
        
    phase = state.get("phase")
    if phase == "WAITING_FOR_SECRET":
        await update.message.reply_text("☎️ Masih menunggu pesan rahasia di-DM ke bot...", parse_mode="HTML")
        return

    guess_count = state.get("guess_count", 15)
    sabotaged_message = state.get("sabotaged_message", "")
    
    text = (
        f"☎️ <b>STATUS TELEPON KALENG</b>\n\n"
        f"Pesan Tersabotase:\n<i>\"{sabotaged_message}\"</i>\n\n"
        f"Kalian memiiki batas nyawa <b>{guess_count} tebakan</b> tersisa."
    )
    
    await update.message.reply_text(text, parse_mode="HTML")

async def clue_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)

    if not state or not state.get("is_playing"):
        return
        
    if state.get("phase") != "WAITING_FOR_GUESS":
        await update.message.reply_text("❌ Pesan rahasia belum masuk! Belum bisa minta clue.")
        return

    clue_count = state.get("clue_count", 0)
    if clue_count >= 3:
        await update.message.reply_text("💀 Jatah petunjuk sudah habis! Gunakan sisa tebakan kalian.")
        return

    state["clue_count"] = clue_count + 1
    await update_chat_game_state(chat_id, GAME_KEY, state)

    holding_msg = await update.message.reply_text("⏳ <i>Menyadap jalur telepon...</i>", parse_mode="HTML")

    secret_message = state.get("secret_message", "")

    prompt = (
        f"Konteks Pesan Rahasia asli: {secret_message}\n\n"
        f"Berikan SATU kalimat petunjuk yang SANGAT JELAS, SPESIFIK, dan SANGAT MEMBANTU agar pasangan pemain bisa langsung menebak "
        f"pesan rahasia tersebut. JANGAN mengulangi kata per kata secara persis, tetapi berikan bocoran kuat yang membuat pesan aslinya sangat mudah ditebak. "
        f"Gunakan gaya layaknya operator telepon yang membocorkan rahasia penting."
    )

    system_override = "Kamu adalah operator nakal yang memberi petunjuk rahasia. DILARANG KERAS memperkenalkan diri, menyapa nama pemain, atau menyebut dirimu 'Faby'."

    from ai.gemini_service import generate_gemini_response
    ai_response = await generate_gemini_response(prompt, update.effective_user.id, system_override)

    if ai_response.get("type") != "text" or not ai_response.get("content"):
        state["clue_count"] -= 1
        await update_chat_game_state(chat_id, GAME_KEY, state)
        await holding_msg.edit_text("⏳ Gangguan telepon. Petunjuk gagal didapat (jatah clue dikembalikan).")
        return

    clue_text = ai_response["content"].strip()
    await holding_msg.edit_text(f"💡 <b>BOCORAN OPERATOR:</b>\n<i>\"{clue_text}\"</i>\n\n(Sisa bantuan clue: {3 - (clue_count + 1)})", parse_mode="HTML")
