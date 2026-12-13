import json
import os
import asyncio
import tempfile
from pathlib import Path

GAME_STATE_FILE = Path(__file__).resolve().parent / "game_state.json"
_lock = asyncio.Lock()
_GAME_STATE_CACHE = None

def _load_state_sync():
    """Load from RAM cache; fallback to disk read."""
    global _GAME_STATE_CACHE
    if _GAME_STATE_CACHE is not None:
        return _GAME_STATE_CACHE
    
    if not GAME_STATE_FILE.exists():
        _GAME_STATE_CACHE = {}
        return _GAME_STATE_CACHE
        
    try:
        with open(GAME_STATE_FILE, "r", encoding="utf-8") as f:
            _GAME_STATE_CACHE = json.load(f)
    except Exception:
        _GAME_STATE_CACHE = {}
        
    return _GAME_STATE_CACHE

def _save_state_sync(state):
    """Atomic blocking save to disk and update RAM cache."""
    global _GAME_STATE_CACHE
    _GAME_STATE_CACHE = state
    
    os.makedirs(GAME_STATE_FILE.parent, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=str(GAME_STATE_FILE.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, str(GAME_STATE_FILE))
    except Exception:
        os.remove(temp_path)
        raise

async def get_chat_game_state(chat_id, game_name):
    """Ambil state game tertentu berdasarkan chat_id dan nama game."""
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        chat_state = state.get(str(chat_id), {})
        return chat_state.get(game_name, {})

async def update_chat_game_state(chat_id, game_name, game_data):
    """Update atau tambahkan state game tertentu berdasarkan chat_id dan game_name."""
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        cid = str(chat_id)
        if cid not in state:
            state[cid] = {}
        state[cid][game_name] = game_data
        await asyncio.to_thread(_save_state_sync, state)

async def clear_chat_game_state(chat_id, game_name=None):
    """Hapus salah satu atau semua game state dari chat_id."""
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        cid = str(chat_id)
        if cid in state:
            if game_name:
                state[cid].pop(game_name, None)
            else:
                state.pop(cid, None)
        await asyncio.to_thread(_save_state_sync, state)

async def is_any_game_running(chat_id):
    """Cek apakah ada game apapun yang sedang berjalan di chat_id ini."""
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        cid = str(chat_id)
        if cid not in state:
            return False
        return any(game_data.get("is_playing") or game_data.get("awaiting_password") for game_data in state[cid].values())

async def get_running_game(chat_id):
    """Ambil nama game yang sedang aktif (is_playing=True) di chat ini."""
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        cid = str(chat_id)
        if cid in state:
            for game_name, game_data in state[cid].items():
                if isinstance(game_data, dict) and (game_data.get("is_playing") or game_data.get("awaiting_password")):
                    return game_name
        return None


async def find_game_for_user(game_name: str, user_id: str):
    """Scan all chats to find an active game where user_id is a player.

    Used by Mind Meld to resolve which group a DM-replying user belongs to.
    Returns (chat_id: int, game_data: dict) or (None, None).
    """
    async with _lock:
        state = await asyncio.to_thread(_load_state_sync)
        for cid, games in state.items():
            if not isinstance(games, dict):
                continue
            game = games.get(game_name)
            if (game
                    and game.get("is_playing")
                    and user_id in game.get("players", {})):
                return int(cid), game
        return None, None
