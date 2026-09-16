"""Issue times and prediction windows (§2). All times are timezone-aware UTC."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import List, Tuple

import pandas as pd

UTC = timezone.utc


def to_utc(ts: "datetime | pd.Timestamp | str") -> pd.Timestamp:
    """Parse to a UTC pandas Timestamp. Naive input is rejected: it hides timezone bugs."""
    t = pd.Timestamp(ts)
    if t.tzinfo is None:
        raise ValueError(f"naive timestamp {ts!r}; timestamps must carry a timezone (§2.2)")
    return t.tz_convert("UTC")


def issue_time(day: date, issue_hour_utc: int) -> pd.Timestamp:
    return pd.Timestamp(datetime.combine(day, time(hour=issue_hour_utc), tzinfo=UTC))


def issue_times(start: date, end: date, issue_hour_utc: int) -> List[pd.Timestamp]:
    """One issue time per day, start and end inclusive."""
    n = (end - start).days + 1
    return [issue_time(start + timedelta(days=i), issue_hour_utc) for i in range(n)]


def window_for(issue: "datetime | pd.Timestamp", hours: int = 24) -> Tuple[pd.Timestamp, pd.Timestamp]:
    """The prediction window [issue, issue + hours) (§2)."""
    t = to_utc(issue)
    return t, t + pd.Timedelta(hours=hours)
