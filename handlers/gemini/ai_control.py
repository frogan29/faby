import asyncio
import html
import json
import os
import tempfile
from datetime import timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from data.user import owner_id
from utils.time_helper import get_wib_now

STATE_FILE = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "ai_state.json")
)
STATE_LOCK = asyncio.Lock()

MODEL_NAMES = {
    "gemma-4-31b-it": "Gemma 4 31B",
    "gemma-4-26b-a4b-it": "Gemma 4 26B",
    "gemma-3-27b-it": "Gemma 3 27B",
    "gemma-3-12b-it": "Gemma 3 12B",
    "gemma-3-4b-it": "Gemma 3 4B",
    "gemma-3-1b-it": "Gemma 3 1B",
    "gemini-2.5-flash-lite": "Gemini 2.5 Flash L",
    "gemini-3.1-flash-lite-preview": "Gemini 3.1 Flash L",
    "gemini-2.5-flash": "Gemini 2.5 Flash",
    "gemini-3-flash-preview": "Gemini 3 Flash",
}


async def _read_state():
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def _write_state(data: dict):
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(STATE_FILE))
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
        os.replace(tmp_path, STATE_FILE)
        return True
    except Exception as e:
        print(f"[AI State] Gagal menyimpan state: {e}")
        return False


async def get_ai_state() -> bool:
    async with STATE_LOCK:
        data = await _read_state()
        return data.get("is_active", True)


async def set_ai_state(is_active: bool) -> bool:
    async with STATE_LOCK:
        data = await _read_state()
        data["is_active"] = is_active
        return await _write_state(data)


async def get_ai_model() -> str:
    async with STATE_LOCK:
        data = await _read_state()
        return data.get("current_model", "gemma-4-31b-it")


async def set_ai_model(model: str) -> bool:
    async with STATE_LOCK:
        data = await _read_state()
        data["current_model"] = model
        return await _write_state(data)


async def increment_ai_usage() -> dict:
    """Increments the monthly usage count and resets it if it's a new month."""
    async with STATE_LOCK:
        data = await _read_state()
        effective_now = get_wib_now() - timedelta(hours=15)
        effective_month_str = effective_now.strftime("%Y-%m")
        current_model = data.get("current_model", "gemma-4-31b-it")

        usage_month = data.get("usage_month", "")
        if usage_month != effective_month_str or "usage_counts" not in data:
            data["usage_month"] = effective_month_str
            data["usage_counts"] = {}

        data["usage_counts"][current_model] = data["usage_counts"].get(current_model, 0) + 1
        await _write_state(data)

        return {
            "current_model": current_model,
            "monthly_usage_count": data["usage_counts"][current_model],
        }


def _get_control_keyboard():
    keyboard = [
        [
            InlineKeyboardButton("Nyala (ON)", callback_data="ai_toggle_on"),
            InlineKeyboardButton("Mati (OFF)", callback_data="ai_toggle_off"),
        ],
        [InlineKeyboardButton("--- GEMMA ---", callback_data="ignore")],
        [
            InlineKeyboardButton("Gemma 4 31B", callback_data="ai_model_gemma-4-31b-it"),
            InlineKeyboardButton("Gemma 4 26B", callback_data="ai_model_gemma-4-26b-a4b-it"),
        ],
        [
            InlineKeyboardButton("Gemma 3 27B", callback_data="ai_model_gemma-3-27b-it"),
            InlineKeyboardButton("Gemma 3 12B", callback_data="ai_model_gemma-3-12b-it"),
        ],
        [
            InlineKeyboardButton("Gemma 3 4B", callback_data="ai_model_gemma-3-4b-it"),
            InlineKeyboardButton("Gemma 3 1B", callback_data="ai_model_gemma-3-1b-it"),
        ],
        [InlineKeyboardButton("--- GEMINI ---", callback_data="ignore")],
        [
            InlineKeyboardButton("Gemini 2.5 Flash L", callback_data="ai_model_gemini-2.5-flash-lite"),
            InlineKeyboardButton("Gemini 3.1 Flash L", callback_data="ai_model_gemini-3.1-flash-lite-preview"),
        ],
        [
            InlineKeyboardButton("Gemini 2.5 Flash", callback_data="ai_model_gemini-2.5-flash"),
            InlineKeyboardButton("Gemini 3 Flash", callback_data="ai_model_gemini-3-flash-preview"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


async def _get_status_text() -> str:
    async with STATE_LOCK:
        data = await _read_state()

    is_active = data.get("is_active", True)
    status = "🟢 AKTIF" if is_active else "🔴 MATI"
    model = data.get("current_model", "gemma-4-31b-it")
    model_name = MODEL_NAMES.get(model, model)
    usage_counts = data.get("usage_counts", {})
    usage = usage_counts.get(model, 0)

    return (
        f"🤖 <b>Status Faby AI (untuk Game AI):</b> {status}\n"
        f"🧠 <b>Model Utama:</b> <code>{html.escape(model_name)}</code>\n"
        f"📈 <b>Usage (Monthly):</b> <code>{usage}</code>\n"
        f"🛡️ <b>Fallback:</b> Multi-key Gemini → Groq → NVIDIA NIM → OpenRouter\n\n"
        f"Silakan atur di bawah:"
    )


async def ai_control_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id != owner_id:
        await update.message.reply_text("⛔ Cuma Fajar (owner) yang bisa atur AI Faby.")
        return

    text = await _get_status_text()
    reply_markup = _get_control_keyboard()

    await update.message.reply_text(
        text,
        reply_markup=reply_markup,
        parse_mode="HTML",
    )


async def ai_control_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id

    if user_id != owner_id:
        await query.answer("⛔ Cuma Fajar (owner) yang bisa tekan ini.")
        return

    if query.data == "ignore":
        await query.answer()
        return

    if query.data == "ai_toggle_on":
        await set_ai_state(True)
    elif query.data == "ai_toggle_off":
        await set_ai_state(False)
    elif query.data.startswith("ai_model_"):
        new_model = query.data.replace("ai_model_", "")
        await set_ai_model(new_model)

    await query.answer()

    text = await _get_status_text()
    reply_markup = _get_control_keyboard()

    try:
        await query.edit_message_text(
            text,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )
    except Exception:
        pass
