import asyncio
import random
from telegram import Update
from telegram.ext import ContextTypes
from data.game_state import get_chat_game_state, update_chat_game_state, clear_chat_game_state
import json

GAME_KEY = "ouija"

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    from handlers.gemini.ai_control import get_ai_state
    if not await get_ai_state():
        await update.callback_query.edit_message_text(
            "⚠️ <b>Dunia roh sedang tertutup (AI sedang dimatikan).</b> Nyalakan AI terlebih dahulu untuk memanggil Papan Ouija!",
            parse_mode="HTML"
        )
        return

    msg = await update.callback_query.edit_message_text("⏳ Menyalakan lilin ritual...")

    chaos_seed = random.randint(10000, 99999)
    prompt = (
        "Hasilkan 1 skenario misteri kematian horor untuk permainan ala Ouija Board. "
        "Format jawabanmu HARUS persis seperti ini tanpa tambahan teks lain:\n\n"
        "HANTU: [Nama Hantu]\n"
        "KEMATIAN: [Cerita sebenarnya bagaimana dia mati, ini hanya untuk referensimu]\n"
        "CLUE: [Pesan awal yang menyeramkan dan sedikit terbata-bata untuk para pemain]"
        f"\n\n[PENTING: Gunakan elemen Chaos Seed '{chaos_seed}' ini sebagai pemicu acak di sistem internalmu untuk memastikan skenario yang kamu buat 100% baru dan berbeda dari sebelum-sebelumnya.]"
    )

    system_override = "Kamu adalah entitas roh pencatat kematian. DILARANG KERAS menyapa pemain, menggunakan nama pemain, atau menyebut dirimu 'Faby'."

    from ai.gemini_service import generate_gemini_response
    response = await generate_gemini_response(prompt, update.effective_user.id, system_override)
    
    if response["type"] != "text":
        await msg.edit_text("❌ Lilinnya padam... Gagal memanggil arwah. Coba lagi nanti.")
        return

    content = response["content"]

    hantu = ""
    kematian = ""
    clue = ""

    for line in content.split("\n"):
        if line.startswith("HANTU:"):
            hantu = line.replace("HANTU:", "").strip()
        elif line.startswith("KEMATIAN:"):
            kematian = line.replace("KEMATIAN:", "").strip()
        elif line.startswith("CLUE:"):
            clue = line.replace("CLUE:", "").strip()

    if not kematian or not clue:
        await msg.edit_text("❌ Roh tidak merespon dengan jelas. Coba ulangi ritualnya.")
        return

    # Inisialisasi State
    state = {
        "is_playing": True,
        "hantu": hantu,
        "kematian": kematian,
        "lilin": 15,
        "clue": clue,
        "history": [],
        "participants": [],
        "clue_count": 0
    }

    await update_chat_game_state(chat_id, GAME_KEY, state)

    text = (
        f"🕯️ <b>PAPAN OUIJA AKTIF!</b> 🕯️\n\n"
        f"Kalian telah memanggil roh bernama: <b>{hantu}</b>\n\n"
        f"📜 Papan bergerak... <i>\"{clue}\"</i>\n\n"
        f"Berikan pertanyaan atau tebakan kalian secara langsung di sini. Roh akan membalas dengan mengetik tulisan aneh!\n"
        f"Kalian hanya memiliki nyawa <b>15 lilin</b> padam.\n\n"
        f"Ketik /udahan untuk nyerah."
    )

    await msg.edit_text(text, parse_mode="HTML")

async def process_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user = update.effective_user
    user_id = str(user.id)
    user_name = user.first_name
    guess = update.message.text.strip()

    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return

    # Track participants for anti-cheat
    participants = state.get("participants", [])
    if user_id not in participants:
        participants.append(user_id)
        
    kematian = state.get("kematian", "")
    lilin = state.get("lilin", 15)
    history = state.get("history", [])

    # Update history and decrement lilin early to prevent missing it
    history.append({"user": user.first_name, "guess": guess})
    history = history[-15:]
    lilin -= 1

    state["history"] = history
    state["participants"] = participants
    state["lilin"] = lilin
    await update_chat_game_state(chat_id, GAME_KEY, state)

    holding_msg = await update.message.reply_text("🕯️ <i>Papan bergerak perlahan...</i>", parse_mode="HTML")

    system_override = (
        "Kamu adalah hantu mengerikan yang berkomunikasi lewat Papan Ouija.\n"
        "User akan memberikan tebakan tentang rahasia atau penyebab kematianmu.\n\n"
        "ATURAN MUTLAK:\n"
        "1. Jika tebakan user salah atau hanya sebagian benar, kamu WAJIB mengawali balasanmu dengan 'OUIJA: '. Teks setelahnya harus bergaya seram, terbata-bata, atau seperti dieja oleh papan Ouija (contoh: 'OUIJA: k-o-s-o-n-g... t-i-d-a-k...'). JANGAN membocorkan cerita kematianmu.\n"
        "2. JIKA pemain menebak benar, balas dengan 'VICTORY: [Cerita lengkap di balik kematian]'. PENTING: Di bagian VICTORY ini, LEPASKAN persona hantu. Tuliskan cerita dengan teks NORMAL, jelas, dan mudah dibaca (JANGAN gunakan tanda strip, jangan terbata-bata).\n"
        "3. Kamu dilarang keras membalas dengan awalan lain selain 'OUIJA: ' atau 'VICTORY: '."
    )

    hist_text = "\n".join([f"- {h['user']}: {h['guess']}" for h in history])
    mega_prompt = (
        f"Konteks Kematian Hantu:\nKebenaran (Rahasia): {kematian}\n\n"
        f"Riwayat Percakapan (Papan):\n{hist_text}\n\n"
        f"Tebakan Terbaru dari {user.first_name}: {guess}\n"
    )

    from ai.gemini_service import generate_gemini_response
    ai_response = await generate_gemini_response(mega_prompt, user_id, system_override)

    if ai_response["type"] != "text":
        await holding_msg.edit_text("🕯️ Papan diam tanpa pergerakan... (Gagal fokus)")
        return

    result = ai_response["content"].strip()
    
    # Parse prefixes
    if result.startswith("VICTORY:"):
        story = result.replace("VICTORY:", "").strip()
        await _handle_victory(chat_id, holding_msg, user_id, user_name, participants, story)
    else:
        ouija_text = result.replace("OUIJA:", "").strip()
        if not ouija_text:
            ouija_text = "k-r-i-k... k-r-i-k..."
            
        final_text = f"🪦 <b>OUIJA:</b> <i>\"{ouija_text}\"</i>\n\n(🕯️ Sisa lilin: {lilin})"
        await holding_msg.edit_text(final_text, parse_mode="HTML")
        
        # Check Defeat
        if lilin <= 0:
            await _handle_defeat(update, context, chat_id, kematian)

async def _handle_victory(chat_id, message, winner_id, winner_name, participants, story):
    from handlers.games_menu import get_post_game_keyboard
    
    # Fallback sanitization in case AI bypasses the prompt and adds Ouija formatting
    story = story.replace("-", "").replace(". . .", ".").replace("...", ".").replace("..", ".")

    # Check leaderboard logic (anti-cheat: need >1 participants to award PvP score)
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
        f"🕯️ <b>ARWAH BERHASIL DITENANGKAN</b> 🕯️\n\n"
        f"Medium <b>{winner_name}</b> berhasil mengungkap kebenaran dan menenangkan arwah gentayangan...\n\n"
        f"📖 <b>KEBENARAN TRAGIS:</b>\n"
        f"<i>{story}</i>\n\n"
    )

    if win_awarded:
         text += f"⚜️ <b>{winner_name}</b> mendapatkan +10 Poin (Detektif Utama)!\n"
         text += "🤝 <b>Rekan lainnya</b> mendapatkan +5 Poin (Asisten Investigasi)!"
    else:
         text += "🏷️ <b>Mode Latihan</b>: Kamu butuh lebih dari 1 pemain untuk mendapatkan skor leaderboard!"

    keyboard = get_post_game_keyboard(GAME_KEY)
    await message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)


async def _handle_defeat(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id, kematian):
    from handlers.games_menu import get_post_game_keyboard
    
    await clear_chat_game_state(chat_id, GAME_KEY)

    text = (
        f"💀 <b>LILIN TERAKHIR PADAM...</b> 💀\n\n"
        f"<i>Kalian gagal menebak kebenaran tepat waktu. Ruh jahat mengambil alih papan.</i>\n\n"
        f"📖 <b>CERITA ASLI YANG TERKUBUR:</b>\n"
        f"<i>{kematian}</i>"
    )

    keyboard = get_post_game_keyboard(GAME_KEY)
    await context.bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML", reply_markup=keyboard)


async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return

    from handlers.games_menu import get_post_game_keyboard
    kematian = state.get("kematian", "Tidak ada")
    await clear_chat_game_state(chat_id, GAME_KEY)
    
    text = (
        f"🕯️ <b>OUIJA DITINGGALKAN (Nyerah)</b>\n\n"
        f"Kalian lari ketakutan meninggalkan papan... \n\n"
        f"Kebenaran Asli: <b>{kematian}</b>"
    )
    
    keyboard = get_post_game_keyboard(GAME_KEY)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)
    if not state or not state.get("is_playing"):
        return
        
    lilin = state.get("lilin", 15)
    hantu = state.get("hantu", "Tidak diketahui")
    clue = state.get("clue", "Tidak ada")
    
    text = (
        f"🕯️ <b>STATUS OUIJA</b>\n\n"
        f"👻 Nama Arwah: <b>{hantu}</b>\n"
        f"📜 Clue Awal: <i>{clue}</i>\n\n"
        f"Kalian hanya memiliki nyawa <b>{lilin} lilin</b> tersisa. Hati-hati!"
    )
    
    await update.message.reply_text(text, parse_mode="HTML")

async def clue_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    state = await get_chat_game_state(chat_id, GAME_KEY)

    if not state or not state.get("is_playing"):
        return

    clue_count = state.get("clue_count", 0)
    if clue_count >= 3:
        await update.message.reply_text("💀 Energi roh telah habis untuk sesi ini... Papan Ouija menolak menjawab.")
        return

    # Increment and save atomically
    state["clue_count"] = clue_count + 1
    await update_chat_game_state(chat_id, GAME_KEY, state)

    holding_msg = await update.message.reply_text("⏳ <i>Papan Ouija bergetar hebat... Roh merespon...</i>", parse_mode="HTML")

    hantu = state.get("hantu", "")
    kematian = state.get("kematian", "")
    history = state.get("history", [])

    hist_text = "\n".join([f"- {h['user']}: {h['guess']}" for h in history])

    prompt = (
        f"Konteks Misteri:\nHantu: {hantu}\nKematian (Rahasia): {kematian}\n\n"
        f"Riwayat Interaksi:\n{hist_text}\n\n"
        f"Berikan SATU kalimat petunjuk singkat yang sangat samar (cryptic, menyeramkan, terbata-bata seperti dieja papan Ouija) "
        f"untuk membimbing pemain ke arah yang benar tentang kematianmu. JANGAN pernah membocorkan "
        f"jawaban/kematian sebenarnya secara eksplisit!"
    )

    system_override = "Kamu adalah arwah penasaran yang berkomunikasi melalui papan Ouija. Berikan petunjuk kematianmu dengan cara yang sangat menyeramkan dan terbata-bata (gunakan strip, misal: s-a-k-i-t). DILARANG KERAS memperkenalkan diri, menyapa nama pemain, atau menyebut dirimu 'Faby'."

    from ai.gemini_service import generate_gemini_response
    ai_response = await generate_gemini_response(prompt, update.effective_user.id, system_override)

    if ai_response["type"] != "text":
        # Rollback decrement
        state["clue_count"] -= 1
        await update_chat_game_state(chat_id, GAME_KEY, state)
        await holding_msg.edit_text("⏳ Kontak dengan dunia roh terputus sementara. Coba minta petunjuk lagi (jatah petunjuk tidak berkurang).")
        return

    clue_text = ai_response["content"].strip()
    await holding_msg.edit_text(f"💡 <b>PENGAKUAN {hantu.upper()}:</b>\n<i>\"{clue_text}\"</i>\n\n(Sisa bantuan roh: {3 - (clue_count + 1)})", parse_mode="HTML")

