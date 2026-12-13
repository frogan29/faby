# utils/time_helper.py
"""
Single Source of Truth (SSOT) untuk semua logika temporal di proyek TB.

Module ini menyediakan:
- Konstanta timezone WIB (Asia/Jakarta)
- Konstanta indeks hari (PTB v20 / Python datetime.weekday() standard)
- Tuple hari untuk PTB JobQueue `run_daily(days=...)`
- Helper function get_wib_now() dan parse_iso_to_wib()

Semua modul lain WAJIB mengimpor dari sini — DILARANG membuat
instance ZoneInfo("Asia/Jakarta") secara lokal.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

# ─── Immutable Timezone Constant ─────────────────────────────────────
WIB = ZoneInfo("Asia/Jakarta")

# ─── Day-of-Week Constants (Python datetime.weekday() standard) ──────
# PTB v20 JobQueue `run_daily(days=...)` menggunakan konvensi yang sama.
MONDAY = 0
TUESDAY = 1
WEDNESDAY = 2
THURSDAY = 3
FRIDAY = 4
SATURDAY = 5
SUNDAY = 6

# ─── Scheduler Tuple Constants ───────────────────────────────────────
# Gunakan ini di parameter `days=` pada `run_daily()`.
WEEKDAYS = (1, 2, 3, 4, 5, 6)
WEEKEND = (0,)
EVERY_DAY = tuple(range(7))


def get_wib_now() -> datetime:
    """Kembalikan datetime saat ini dengan timezone Asia/Jakarta (WIB)."""
    return datetime.now(WIB)


def parse_iso_to_wib(timestamp_str: str) -> datetime:
    """Parse string ISO 8601 ke datetime yang dijamin tz-aware (WIB).

    Jika string menghasilkan datetime naive (tanpa tzinfo),
    otomatis di-attach ke WIB sebagai fallback defensif.

    Args:
        timestamp_str: String ISO 8601 (contoh: "2026-04-11T18:00:00+07:00"
                       atau "2026-04-11T18:00:00").

    Returns:
        datetime object yang tz-aware (WIB).

    Raises:
        ValueError: Jika string tidak bisa di-parse oleh fromisoformat().
    """
    dt = datetime.fromisoformat(timestamp_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=WIB)
    return dt
