"""Rate limiting and per-user daily quota enforcement."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from maintidoc.core.exceptions import QuotaExceededError
from maintidoc.core.models import UserPrincipal
from maintidoc.db.models import RunRow
from maintidoc.db.session import DatabaseManager


class QuotaManager:
    def __init__(self, db: DatabaseManager, rate_limit_per_minute: int = 30) -> None:
        self.db = db
        self.rate_limit_per_minute = rate_limit_per_minute
        self._windows: defaultdict[str, deque[float]] = defaultdict(deque)

    def check_and_consume_rate_limit(self, user_id: str) -> None:
        now = time.monotonic()
        win = self._windows[user_id]
        while win and (now - win[0]) > 60.0:
            win.popleft()
        if len(win) >= self.rate_limit_per_minute:
            raise QuotaExceededError(
                f"Limite de requêtes par minute dépassée ({self.rate_limit_per_minute}/min)."
            )
        win.append(now)

    def check_daily_quota(self, user: UserPrincipal) -> int:
        start_of_day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        with self.db.SessionLocal() as session:
            used_today = (
                session.query(RunRow)
                .filter(RunRow.user_id == user.user_id, RunRow.created_at >= start_of_day)
                .count()
            )
        if used_today >= user.daily_quota:
            raise QuotaExceededError(
                f"Quota journalier atteint ({used_today}/{user.daily_quota})."
            )
        return used_today
