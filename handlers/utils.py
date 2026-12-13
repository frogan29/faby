import json
import logging
import asyncio
import os
import tempfile
from pathlib import Path
from telegram import Update

logger = logging.getLogger(__name__)
SENT_FILES_PATH = str(Path(__file__).resolve().parent.parent / "data" / "sent_files.json")
_sent_lock = asyncio.Lock()

def log_command(update: Update, command_name: str):
    user = update.effective_user
    chat = update.effective_chat
    logger.info(
        f"Menerima /{command_name} dari {user.username or user.first_name} (ID: {user.id}) di chat {chat.id} ({chat.type})"
    )

def _load_sent_files_sync():
    try:
        with open(SENT_FILES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except (FileNotFoundError, json.JSONDecodeError):
        return []

def _save_sent_files_sync(data):
    os.makedirs(os.path.dirname(SENT_FILES_PATH) or ".", exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=os.path.dirname(SENT_FILES_PATH) or ".", suffix=".tmp")
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, SENT_FILES_PATH)
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise

async def load_sent_files():
    async with _sent_lock:
        return await asyncio.to_thread(_load_sent_files_sync)

async def save_sent_files(sent_list):
    async with _sent_lock:
        await asyncio.to_thread(_save_sent_files_sync, sent_list)
