"""Guards that keep a public deployment cheap (D53). All OFF unless set in the environment:

  MAX_CONCURRENT_CALLS  how many calls may run at the same time (cloud: 1)
  DAILY_BUDGET_USD      no new call once the calls of the last 24 hours cost this much (cloud: e.g. 3)
  MAX_CALL_MINUTES      a call is closed after this long, whatever happens (default 15; normal calls end ~7)

Why: one call costs ~$0.30 (Phase 7). Without limits, a leaked password or a stuck call could run up the
Anthropic, Deepgram and ElevenLabs bills. These limits are the app's own; set spending limits at the
providers too (defence in depth).
"""
import logging
import os
from datetime import datetime, timedelta, timezone

from . import storage

log = logging.getLogger("limit")

BUSY = "Gerade läuft schon ein Gespräch. Bitte in ein paar Minuten noch einmal versuchen."
BUDGET = "Das Budget für heute ist aufgebraucht. Bitte morgen wieder versuchen."
NO_DB = "Der Speicher ist gerade nicht erreichbar. Bitte gleich noch einmal versuchen."


def _number(name: str, default: float = 0) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        log.error("%s=%r is not a number - ignored", name, os.environ.get(name))
        return default


def too_many(active_calls: int) -> str | None:
    limit = int(_number("MAX_CONCURRENT_CALLS"))
    return BUSY if limit and active_calls >= limit else None


def over_budget(now: datetime | None = None) -> str | None:
    """Blocking (reads the database) - call it in a worker thread."""
    budget = _number("DAILY_BUDGET_USD")
    if not budget:
        return None
    since = (now or datetime.now(timezone.utc)) - timedelta(hours=24)   # rolling 24 h: no reset rush at midnight
    try:
        spent = storage.cost_since(since.isoformat(timespec="seconds"))
    except storage.DB_ERRORS:
        log.exception("could not read today's costs - refusing the call to be safe")
        return NO_DB          # fail closed: when we cannot count, we do not spend
    if spent >= budget:
        log.warning("budget reached: $%.2f of $%.2f in the last 24 h", spent, budget)
        return BUDGET
    return None


def max_call_seconds() -> float:
    return _number("MAX_CALL_MINUTES", 15) * 60
