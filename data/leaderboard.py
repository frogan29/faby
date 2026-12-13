"""
Global Win-Registry — Leaderboard Data Layer
=============================================
Architecture:
  - Dedicated asyncio.Lock (_LB_LOCK) separate from game_state.py's _lock
    to prevent nested-lock deadlocks.
  - Atomic disk I/O via tempfile.mkstemp + os.replace.
  - Two data tracks:
      • wins: {user_id: cumulative_win_count}
      • records: {mind_meld_max: highest_percentage}
"""

import json
import os
import asyncio
import tempfile
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# ─── Absolute Paths ──────────────────────────────────────────────────────────

_DATA_DIR = Path(__file__).resolve().parent
LB_FILE = _DATA_DIR / "leaderboard.json"

# ─── Dedicated Lock (anti-deadlock: separate from game_state._lock) ──────────

_LB_LOCK = asyncio.Lock()

# ═══════════════════════════════════════════════════════════════════════════
#  ATOMIC I/O ENGINE
# ═══════════════════════════════════════════════════════════════════════════

_DEFAULT_SCHEMA = {"wins": {}, "records": {"mind_meld_max": 0}}


def _load_lb_sync() -> dict:
    """Load leaderboard from disk. Returns default schema if missing/corrupt."""
    if not LB_FILE.exists():
        return dict(_DEFAULT_SCHEMA)

    try:
        with open(LB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Ensure required keys exist
            if "wins" not in data:
                data["wins"] = {}
            if "records" not in data:
                data["records"] = {"mind_meld_max": 0}
            if "mind_meld_max" not in data["records"]:
                data["records"]["mind_meld_max"] = 0
            return data
    except (json.JSONDecodeError, FileNotFoundError):
        return dict(_DEFAULT_SCHEMA)


def _save_lb_sync(data: dict):
    """Atomic blocking save: tempfile.mkstemp → os.replace."""
    os.makedirs(LB_FILE.parent, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        dir=str(LB_FILE.parent), suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, str(LB_FILE))
    except Exception:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


# ═══════════════════════════════════════════════════════════════════════════
#  PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════

async def award_win(user_id: str):
    """Increment a player's cumulative win count by 1.

    Thread-safe via _LB_LOCK. Atomic disk write.
    """
    async with _LB_LOCK:
        data = await asyncio.to_thread(_load_lb_sync)
        uid = str(user_id)
        data["wins"][uid] = data["wins"].get(uid, 0) + 1
        await asyncio.to_thread(_save_lb_sync, data)
        logger.info(f"[LB] +1 win for user {uid} → total: {data['wins'][uid]}")


async def award_points(user_id: str, points: int):
    """Increment a player's cumulative win count by a variable amount.

    Supports the Hybrid Co-op/PvP Scoring System where solvers receive
    +10 points and assisting partners receive +5 points.

    Thread-safe via _LB_LOCK. Atomic disk write.
    """
    async with _LB_LOCK:
        data = await asyncio.to_thread(_load_lb_sync)
        uid = str(user_id)
        data["wins"][uid] = data["wins"].get(uid, 0) + points
        await asyncio.to_thread(_save_lb_sync, data)
        logger.info(f"[LB] +{points} points for user {uid} → total: {data['wins'][uid]}")


async def update_mind_meld_record(percentage: int) -> bool:
    """Update the Mind Meld high-score record if new percentage beats current.

    Returns True if a new record was set, False otherwise.
    """
    async with _LB_LOCK:
        data = await asyncio.to_thread(_load_lb_sync)
        current_max = data["records"].get("mind_meld_max", 0)

        if percentage > current_max:
            data["records"]["mind_meld_max"] = percentage
            await asyncio.to_thread(_save_lb_sync, data)
            logger.info(
                f"[LB] Mind Meld record broken! {current_max}% → {percentage}%"
            )
            return True

        return False


async def get_leaderboard() -> dict:
    """Return the full leaderboard data for display purposes."""
    async with _LB_LOCK:
        return await asyncio.to_thread(_load_lb_sync)
