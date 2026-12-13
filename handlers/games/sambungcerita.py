import random
import json
import os
import html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from data.game_state import (
    update_chat_game_state,
    get_chat_game_state,
    clear_chat_game_state,
)

MAX_TURNS = 10

SECRET_WORDS = [
    # --- ORIGINAL ---
    "Kulkas", "Mantan", "Alien", "Jemuran", "Menangis", 
    "Selingkuh", "Menikah", "Sate Ayam", "Polisi",
    
    # --- 100 KATA BARU (ABSURD, BENDA, KEJADIAN, FEELING) ---
    "Panci", "Gayung", "Tuyul", "Sapu Lidi", "Mertua", 
    "Tukang Parkir", "Skripsi", "Revisi", "Deadline", "Gajian", 
    "Tanggal Tua", "Utang", "Pinjol", "Pocong", "Kuntilanak", 
    "Bakso Urat", "Nasi Padang", "Seblak", "Cilok", "Angkot", 
    "Warnet", "KUA", "Sandal Jepit", "Helm", "Remote TV", 
    "Galon", "Dispenser", "Gantungan Baju", "Kipas Angin", "Odol", 
    "Cobek", "Ninja", "Zombie", "Detektif", "Badut", 
    "Hacker", "Kurir Paket", "Anak Kos", "Tersandung", "Ketahuan", 
    "Kabur", "Terbang", "Menjerit", "Kesetrum", "Kehujanan", 
    "Dikejar Anjing", "Lupa Ingatan", "Nyasar", "Dompet Kosong", "Diskon", 
    "Giveaway", "Flash Sale", "Pelet", "Santet", "Janji Manis", 
    "Es Cendol", "Martabak Manis", "Sambal Terasi", "Petai", "Jengkol", 
    "Durian", "Kuburan", "Pasar Malam", "Atap Rumah", "Gorong-gorong", 
    "Rumah Sakit", "Kereta Api", "Halte Bus", "Gosip", "Tetangga", 
    "Ibu Kos", "Satpam", "Kucing Oyen", "Buaya Darat", "Patah Hati", 
    "Ditikung", "Dilamar", "Buku Nikah", "Undangan", "Kondangan", 
    "Prank", "Viral", "Trending", "Kamera CCTV", "Selingkuhan", 
    "Pelakor", "Pebinor", "Kencan", "Bioskop", "Netflix", 
    "Boba", "Matcha", "Healing", "Staycation", "Overthinking", 
    "Insecure", "Red Flag", "Green Flag", "Ghosting", "Bucin", "Salfok"
]

PLOT_TWISTS = [
    # --- ORIGINAL ---
    "Genre mendadak berubah jadi Horor!",
    "Kalimat selanjutnya harus menceritakan sebuah pengkhianatan!",
    "Seseorang tiba-tiba pingsan di cerita ini!",

    # --- 100 PLOT TWISTS BARU (DRAMA, KOCAK, ANEH) ---
    "Tiba-tiba lampu mati total!",
    "Genre mendadak berubah jadi Sinetron Azab!",
    "Ternyata selama ini dia cuma ngomong sama tembok!",
    "Seseorang tiba-tiba kentut dengan suara sangat keras!",
    "Ternyata tokoh utamanya adalah hantu!",
    "Mendadak ada portal dimensi terbuka di tengah ruangan!",
    "Kurir paket teriak 'PAKET!' di momen yang sangat tidak tepat.",
    "Kalimat selanjutnya harus diakhiri dengan tawa jahat!",
    "Ternyata orang yang disukai adalah saudara kandungnya sendiri!",
    "Hujan turun tapi airnya warna merah!",
    "Mantan pacar mendadak datang bawa undangan nikah!",
    "Tiba-tiba semua orang di ruangan itu menari ala film Bollywood!",
    "Ternyata dia sudah meninggal 5 tahun yang lalu!",
    "Ada yang menemukan koper berisi uang 1 Milyar!",
    "Tiba-tiba ada zombie yang ikut campur!",
    "Kalimat selanjutnya harus menggunakan bahasa gaul Jaksel!",
    "Tokohnya mendadak lupa ingatan!",
    "Ternyata semua kejadian ini cuma mimpi buruk!",
    "HP-nya mendadak meledak!",
    "Polisi tiba-tiba mendobrak pintu!",
    "Seseorang melempar sepatu dan mengenai wajahnya!",
    "Ternyata dia adalah agen rahasia yang sedang menyamar!",
    "Mendadak ada suara anak kecil menangis dari dalam lemari!",
    "Ada alien yang turun menanyakan arah!",
    "Kalimat selanjutnya harus diucapkan dengan nada marah!",
    "Semua uang di dompetnya tiba-tiba berubah jadi daun!",
    "Orang yang paling dipercaya ternyata berkhianat!",
    "Mendadak ada gempa bumi yang dahsyat!",
    "Baju yang dipakai tiba-tiba robek di tempat umum!",
    "Ternyata dia bisa membaca pikiran orang lain!",
    "Ada bapak-ibu kos nagih uang sewa sekarang juga!",
    "Seseorang tak sengaja menelan cincin kawin!",
    "Mendadak ada meteor jatuh di halaman depan!",
    "Tokohnya mendadak berubah jadi Kucing Oyen!",
    "Kalimat selanjutnya harus pakai pantun!",
    "Ternyata dia terjebak di dalam sebuah video game!",
    "Seseorang tiba-tiba menyatakan cinta di depan umum!",
    "Rahasia terbesarnya tiba-tiba terbongkar di live streaming!",
    "Ada tukang bakso bawa walkie-talkie mengintai mereka!",
    "Tiba-tiba waktu berhenti untuk semua orang kecuali dia!",
    "Ternyata minuman yang diminum tadi ada obat pencaharnya!",
    "Ada hantu yang tiba-tiba ikutan ngobrol santai!",
    "Mendadak dia memenangkan lotre 10 Triliun!",
    "Seseorang tak sengaja memencet tombol pemusnah massal!",
    "Kalimat selanjutnya tokohnya harus menangis tersedu-sedu!",
    "Ternyata dia adalah pewaris tahta kerajaan yang hilang!",
    "Kucing peliharaannya tiba-tiba bisa bicara manusia!",
    "Mendadak dia diculik oleh sekawanan ninja!",
    "Ada yang kesurupan roh nenek moyang!",
    "Ternyata bosnya adalah seekor siluman buaya!",
    "Semua orang di ruangan tiba-tiba kehilangan suara!",
    "Seseorang menemukan peta harta karun di kantong celananya!",
    "Tiba-tiba dia menyadari kalau dia bisa terbang!",
    "Ada pembunuh bayaran yang salah sasaran!",
    "Mendadak cuaca berubah jadi badai salju di tengah musim panas!",
    "Kalimat selanjutnya harus berisi rayuan gombal (bucin)!",
    "Ternyata dia alergi terhadap kebohongan, kalau bohong dia bersin!",
    "Seseorang tak sengaja menginjak jebakan tikus!",
    "Mendadak ada flashmob terjadi di sekitarnya!",
    "Ada helikopter mendarat darurat di atap rumah!",
    "Ternyata dia sedang diprank di acara reality show televisi!",
    "Seseorang tiba-tiba mengeluarkan bazoka dari dalam tasnya!",
    "Mendadak rambutnya rontok semua karena stres!",
    "Ada yang menemukan mesin waktu di dalam garasi!",
    "Tokohnya mendadak kesetrum mic saat sedang bicara!",
    "Ternyata dia tertukar di rumah sakit saat masih bayi!",
    "Seseorang tiba-tiba pingsan lagi, tapi kali ini ngorok keras!",
    "Kalimat selanjutnya harus diketik seolah-olah sedang ketakutan!",
    "Mendadak ada suara sirine ambulans mendekat dengan cepat!",
    "Ada yang menyamar jadi tukang pijat keliling!",
    "Ternyata dia punya kembaran jahat yang berniat menggantikannya!",
    "Seseorang tak sengaja memakan surat wasiat penting!",
    "Mendadak gravitasi hilang, semua benda dan orang melayang!",
    "Tokohnya tiba-tiba kebelet BAB di momen yang paling krusial!",
    "Ternyata dia adalah buronan internasional yang paling dicari!",
    "Ada dinosaurus T-Rex lewat begitu saja di depan jendela!",
    "Kalimat selanjutnya harus menggunakan kata 'bro' atau 'sis' di setiap jeda!",
    "Seseorang tiba-tiba berubah wujud menjadi patung batu!",
    "Ternyata selama ini dia diikuti oleh detektif swasta!",
    "Mendadak bensin kendaraannya habis di tengah kuburan!",
    "Ada yang tersedak biji rambutan sampai mukanya biru!",
    "Ternyata dia bisa mengendalikan elemen air (Waterbender)!",
    "Seseorang menyalakan lagu dangdut koplo dengan volume maksimal!",
    "Mendadak dia tersedot ke masa lalu, ke zaman Majapahit!",
    "Tokohnya tiba-tiba tersandung dan jatuh nyungsep ke selokan!",
    "Ternyata tas yang dia pegang berisi bom waktu yang tinggal 10 detik!",
    "Kalimat selanjutnya harus bernada sangat sarkas atau nyindir!",
    "Ada perampok bank yang tiba-tiba masuk minta sembunyi!",
    "Tiba-tiba ada kerumunan orang berteriak 'KEBAKARAN!'",
    "Mendadak dia bisa mengerti obrolan nyamuk dan lalat!",
    "Ternyata dia baru sadar kalau resleting celananya terbuka dari tadi!",
    "Seseorang tiba-tiba melempar surat cerai ke wajahnya!",
    "Ada mobil yang nyasar dan menabrak masuk ke ruang tamu!",
    "Ternyata dia diam-diam dijodohkan dengan musuh bebuyutannya!",
    "Kalimat selanjutnya harus dibuat sangat dramatis dan lebay!",
    "Seseorang tiba-tiba bersin dan gigi palsunya copot!",
    "Mendadak dia ditelepon dan diangkat jadi CEO perusahaan besar!",
    "Ternyata mata pada lukisan di dinding ruangan itu bisa bergerak!",
    "Ada yang tidak sengaja menjatuhkan kue ulang tahun ke lantai!",
    "Tokoh utama tiba-tiba memutuskan untuk kabur ke hutan dan jadi pertapa!"
]

PREMIS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "sambung_cerita_premis.json")
def load_premis():
    if not os.path.exists(PREMIS_FILE):
        return ["Suatu hari kita tersesat di hutan..."]
    with open(PREMIS_FILE, "r") as f:
        return json.load(f)

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id

    premis_list = load_premis()
    premis = random.choice(premis_list)
    premis_escaped = html.escape(premis)

    title = "📝 <b>Sambung Cerita Dimulai!</b>"
    label = "<i>Premis:</i>"
    instruksi = "Game dalam status <b>Lobby Lock</b> 🔒\nDua pemain harus mengambil <b>Kata Rahasia</b> agar permainan dapat dimulai!"

    state = {
        "is_playing": True,
        "cerita": [premis],
        "players": [],
        "turn_index": 0,
        "max_turns": MAX_TURNS,
        "last_player_id": None,
        "lobby_locked": True,
        "secret_claims": [],
        "secret_words": {},
        "player_names": {}
    }

    await update_chat_game_state(chat_id, "sambungcerita", state)

    keyboard = [[InlineKeyboardButton("Ambil Kata Rahasia 🤫", callback_data="sambung_secret")]]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.callback_query.edit_message_text(
        f"{title}\n\n{label} <b>{premis_escaped}</b>\n\n{instruksi}",
        parse_mode='HTML',
        reply_markup=reply_markup
    )

async def claim_secret_word(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query.message or not query.message.chat:
        return

    chat_id = query.message.chat.id
    user_id = update.effective_user.id
    first_name = update.effective_user.first_name

    state = await get_chat_game_state(chat_id, "sambungcerita")
    if not state or not state.get("is_playing"):
        await query.answer("Game tidak aktif.", show_alert=True)
        return
        
    if not state.get("lobby_locked"):
        await query.answer("Game sudah dimulai!", show_alert=True)
        return

    if user_id in state["secret_claims"]:
        await query.answer("Keserakahan itu tidak baik, kamu sudah punya kata rahasia!", show_alert=True)
        return

    word = random.choice(SECRET_WORDS)
    state["secret_words"][str(user_id)] = word
    state["player_names"][str(user_id)] = first_name
    state["secret_claims"].append(user_id)

    try:
        await context.bot.send_message(
            chat_id=user_id,
            text=f"Kata Rahasia kamu: <b>{html.escape(word)}</b>. Selipkan di ceritamu secara natural!",
            parse_mode="HTML",
        )
    except Exception as e:
        await query.answer("Gagal mengirim DM! Pastikan kamu sudah chat bot ini secara personal.", show_alert=True)
        state["secret_claims"].remove(user_id)
        if str(user_id) in state["secret_words"]:
            del state["secret_words"][str(user_id)]
        if str(user_id) in state["player_names"]:
            del state["player_names"][str(user_id)]
        return
        
    await query.answer("Cek DM kamu bro!", show_alert=False)

    if len(state["secret_claims"]) >= 2:
        state["lobby_locked"] = False
        user_names = list(state["player_names"].values())
        name1 = html.escape(user_names[0])
        name2 = html.escape(user_names[1])
        
        await update_chat_game_state(chat_id, "sambungcerita", state)
        
        await query.edit_message_reply_markup(reply_markup=None)
        
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"🚀 <b>Game dimulai!</b> Silakan <b>{name1}</b> atau <b>{name2}</b> kirim kalimat pertama.\nIngat, <b>balas 1 kalimat</b> (minimal 2 kata) untuk melanjutkan cerita.",
            parse_mode='HTML'
        )
    else:
        await update_chat_game_state(chat_id, "sambungcerita", state)

async def handle_response(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    text = update.message.text.strip()

    state = await get_chat_game_state(chat_id, "sambungcerita")
    if not state or not state.get("is_playing"):
        return  # Bukan sesi aktif
        
    if state.get("lobby_locked"):
        return

    if state.get("last_player_id") == user_id:
        await update.message.reply_text("⛔ Tunggu giliran pemain lain dulu sebelum kamu menambahkan kalimat.")
        return

    if len(text.split()) < 2:
        await update.message.reply_text("⚠️ Kalimat terlalu pendek. Berikan minimal 2 kata untuk melanjutkan cerita.")
        return

    state["cerita"].append(text)
    state["players"].append(user_id)
    state["turn_index"] += 1
    state["last_player_id"] = user_id

    if state["turn_index"] in [3, 7]:
        random_twist = random.choice(PLOT_TWISTS)
        twist_escaped = html.escape(random_twist)
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"🚨 <b>PLOT TWIST DADAKAN:</b> {twist_escaped}",
            parse_mode='HTML'
        )

    if state["turn_index"] >= MAX_TURNS:
        cerita_lengkap = "\n".join(state["cerita"])
        cerita_escaped = html.escape(cerita_lengkap)
        
        reveal_texts = []
        for uid, word in state.get("secret_words", {}).items():
            name = html.escape(state.get("player_names", {}).get(uid, "Unknown"))
            word_escaped = html.escape(word)
            reveal_texts.append(f"• <b>{name}</b> mendapat kata '<b>{word_escaped}</b>'")
            
        reveal_section = "\n".join(reveal_texts)
        if reveal_section:
            reveal_section = f"\n\n🕵️‍♂️ <b>Misi Rahasia Terbongkar:</b>\n{reveal_section}\n\n<i>Siapa yang paling jago nyelipin katanya?</i>"

        header = "📖 <b>Cerita Lengkapmu:</b>"
        from handlers.games_menu import get_post_game_keyboard
        await update.message.reply_text(
            f"{header}\n\n{cerita_escaped}{reveal_section}",
            parse_mode='HTML',
            reply_markup=get_post_game_keyboard("sambungcerita")
        )
        await clear_chat_game_state(chat_id, "sambungcerita")
    else:
        await update_chat_game_state(chat_id, "sambungcerita", state)
        await update.message.reply_text("✅ Kalimat diterima! Tunggu giliran berikutnya.")

async def end_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    await clear_chat_game_state(chat_id, "sambungcerita")
    from handlers.games_menu import get_post_game_keyboard
    await update.message.reply_text("❌ Game Sambung Cerita dihentikan.", reply_markup=get_post_game_keyboard("sambungcerita"))

async def show_scores(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Game Sambung Cerita tidak menggunakan sistem skor, ayo lanjut ceritanya!")
