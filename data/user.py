# data/user.py
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _parse_int_env(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


owner_id = _parse_int_env("OWNER_ID", 1085091908)
partner_id = _parse_int_env("PARTNER_ID", 0)
group_chat_id = _parse_int_env("GROUP_CHAT_ID", 0)
