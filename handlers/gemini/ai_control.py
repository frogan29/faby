import asyncio
import html
import json
import os
import tempfile
from datetime import timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from data.user import owner_id
from utils.time_helper import get_wib_now

STATE_FILE = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "data", "ai_state.json")
)
STATE_LOCK = asyncio.Lock()


async def _read_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


async def _write_state(data: dict) -> bool:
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


async def increment_ai_usage(model_name: str = "auto") -> dict:
    """Increment monthly AI usage count per resolved model."""
    async with STATE_LOCK:
        data = await _read_state()
        effective_now = get_wib_now() - timedelta(hours=15)
        effective_month_str = effective_now.strftime("%Y-%m")

        usage_month = data.get("usage_month", "")
        if usage_month != effective_month_str or "usage_counts" not in data:
            data["usage_month"] = effective_month_str
            data["usage_counts"] = {}

        data["last_model"] = model_name
        data["usage_counts"][model_name] = data["usage_counts"].get(model_name, 0) + 1
        await _write_state(data)

        return {
            "last_model": model_name,
            "monthly_usage_count": data["usage_counts"][model_name],
        }


def _get_control_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🟢 Nyala (ON)", callback_data="ai_toggle_on"),
                InlineKeyboardButton("🔴 Mati (OFF)", callback_data="ai_toggle_off"),
            ]
        ]
    )


async def _get_status_text() -> str:
    async with STATE_LOCK:
        data = await _read_state()

    is_active = data.get("is_active", True)
    status = "🟢 AKTIF" if is_active else "🔴 MATI"
    last_model = data.get("last_model", "-")
    usage_counts = data.get("usage_counts", {})
    total_usage = sum(usage_counts.values()) if isinstance(usage_counts, dict) else 0

    return (
        f"🤖 <b>Status Faby AI (untuk Game AI):</b> {status}\n"
        f"⚡ <b>Model Terakhir Dipakai:</b> <code>{html.escape(str(last_model))}</code>\n"
        f"📈 <b>Total Request Bulan Ini:</b> <code>{total_usage}</code>\n\n"
        f"🛡️ <b>Auto-Fallback Hierarchy (FJR Architecture):</b>\n"
        f"1. Gemini 3.5 Flash-Lite → 3.1 Flash-Lite → 2.5 Flash-Lite\n"
        f"2. Gemma 4 26B → Gemma 4 31B\n"
        f"3. Groq → NVIDIA NIM → OpenRouter"
    )


async def ai_control_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id != owner_id:
        await update.message.reply_text("⛔ Cuma Fajar (owner) yang bisa atur AI Faby.")
        return

    text = await _get_status_text()
    await update.message.reply_text(
        text,
        reply_markup=_get_control_keyboard(),
        parse_mode="HTML",
    )


async def ai_control_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id

    if user_id != owner_id:
        await query.answer("⛔ Cuma Fajar (owner) yang bisa tekan ini.")
        return

    if query.data == "ai_toggle_on":
        await set_ai_state(True)
    elif query.data == "ai_toggle_off":
        await set_ai_state(False)

    await query.answer()

    text = await _get_status_text()
    try:
        await query.edit_message_text(
            text,
            reply_markup=_get_control_keyboard(),
            parse_mode="HTML",
        )
    except Exception:
        pass
