"""Completed regular sessions and source-bar validation for daily refreshes."""
import math
from datetime import timedelta
from functools import lru_cache

@lru_cache(maxsize=4)
def calendar(exchange):
    import exchange_calendars as xcals
    # XNAS is the dependency's alias for the common US equity calendar.
    # Fail closed if the maintained calendar cannot determine the session.
    return xcals.get_calendar(exchange)

def session_pair(exchange, now, *, after_close=timedelta(minutes=10)):
    """Return (current, previous) exchange session dates, or None before close."""
    if now.tzinfo is None:
        raise ValueError("an aware refresh time is required")
    cal = calendar(exchange)
    today = now.astimezone(cal.tz).date().isoformat()
    if not cal.is_session(today):
        return None
    if now < cal.session_close(today) + after_close:
        return None
    return today, cal.previous_session(today).date().isoformat()

def last_completed_pair(exchange, now):
    cal = calendar(exchange)
    today = now.astimezone(cal.tz).date().isoformat()
    pair = session_pair(exchange, now)
    if pair is not None:
        return pair
    current = cal.date_to_session(today, direction="previous")
    if cal.is_session(today):
        current = cal.previous_session(current)
    return current.date().isoformat(), cal.previous_session(current).date().isoformat()

def bar_date(label, exchange):
    """A naive daily index is an exchange-local date, never a UTC instant."""
    if getattr(label, "tzinfo", None) is not None:
        label = label.astimezone(calendar(exchange).tz)
    return label.date().isoformat()

def validated_closes(series, pair, exchange):
    """Reject stale, partial-next-session, duplicated, misordered, or broken pairs."""
    rows = [(bar_date(label, exchange), float(value)) for label, value in series.items()]
    dates = [date for date, _ in rows]
    if len(rows) < 2 or tuple(reversed(dates[-2:])) != pair or dates != sorted(set(dates)):
        raise ValueError(f"expected session bars {pair}, got {[d for d in reversed(dates[-2:])]}")
    if not all(math.isfinite(value) and value > 0 for _, value in rows):
        raise ValueError("non-finite or non-positive close")
    return rows

def check_snapshot(status, market, available):
    """Keep the published snapshot if a same-session retry loses usable inputs."""
    old_date = status.get("date")
    if old_date and old_date > market["date"]:
        raise ValueError(f"refusing to move backwards from {old_date}")
    if old_date == market["date"]:
        lost = set(status.get("available_inputs", [])) - set(available)
        if lost:
            raise ValueError(f"refusing poorer same-session retry; missing {sorted(lost)}")

def quarantine(entries, dates):
    """Legacy bad rows live in the audit archive; a later verified row is valid."""
    return [row for row in entries
            if row.get("date") not in dates or row.get("previous_session")]
