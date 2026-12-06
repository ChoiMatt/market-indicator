"""NYSE (XNYS) trading calendar and America/New_York DST schedule utilities."""

from __future__ import annotations

import datetime as dt
import logging
from functools import lru_cache
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

ET_TZ = ZoneInfo("America/New_York")
UTC_TZ = ZoneInfo("UTC")


@lru_cache(maxsize=1)
def _get_xnys_calendar():
    """Load the NYSE calendar via `exchange_calendars`, returning None if unavailable."""
    try:
        import exchange_calendars as xcals  # type: ignore[import-untyped]

        return xcals.get_calendar("XNYS")
    except Exception as exc:  # pragma: no cover - fallback only if library unavailable
        logger.warning("Failed to initialize exchange_calendars XNYS (%s); using weekday fallback.", exc)
        return None


def now_et() -> dt.datetime:
    """Return current time in America/New_York."""
    return dt.datetime.now(ET_TZ)


def is_trading_day(day: dt.date) -> bool:
    """Return True if `day` is an open NYSE trading session."""
    cal = _get_xnys_calendar()
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if first_session <= day <= last_session:
                return bool(cal.is_session(day.isoformat()))
        except Exception as exc:
            logger.debug("Calendar lookup fallback for %s: %s", day, exc)
    return day.weekday() < 5


def latest_trading_day(as_of: dt.date | None = None) -> dt.date:
    """Return the most recent NYSE trading day on or before `as_of` (defaults to today ET)."""
    target = as_of or now_et().date()
    cal = _get_xnys_calendar()
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if first_session <= target <= last_session:
                session = cal.date_to_session(target.isoformat(), direction="previous")
                return session.date()
        except Exception as exc:
            logger.debug("latest_trading_day fallback for %s: %s", target, exc)

    cursor = target
    while cursor.weekday() >= 5:
        cursor -= dt.timedelta(days=1)
    return cursor


def trading_days_between(start: dt.date, end: dt.date) -> list[dt.date]:
    """Return all NYSE trading days in `[start, end]` inclusive."""
    if start > end:
        return []
    cal = _get_xnys_calendar()
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if start >= first_session and end <= last_session:
                sessions = cal.sessions_in_range(start.isoformat(), end.isoformat())
                return [s.date() for s in sessions]
        except Exception as exc:
            logger.debug("trading_days_between fallback: %s", exc)

    days: list[dt.date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += dt.timedelta(days=1)
    return days


def shift_trading_days(anchor: dt.date, offset: int) -> dt.date:
    """Shift `anchor` by `offset` NYSE trading days (negative looks backward)."""
    cal = _get_xnys_calendar()
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if first_session <= anchor <= last_session:
                direction = "previous" if offset <= 0 else "next"
                base_session = cal.date_to_session(anchor.isoformat(), direction=direction)
                sessions = cal.sessions
                idx = sessions.get_loc(base_session)
                target_idx = max(0, min(len(sessions) - 1, idx + offset))
                return sessions[target_idx].date()
        except Exception as exc:
            logger.debug("shift_trading_days fallback: %s", exc)

    cursor = anchor
    remaining = abs(offset)
    step = 1 if offset >= 0 else -1
    while remaining > 0:
        cursor += dt.timedelta(days=step)
        if cursor.weekday() < 5:
            remaining -= 1
    return cursor


def session_close_utc(day: dt.date) -> dt.datetime:
    """Return the official NYSE market close time in UTC (handles 13:00 ET early closes)."""
    cal = _get_xnys_calendar()
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if first_session <= day <= last_session and cal.is_session(day.isoformat()):
                close_ts = cal.session_close(day.isoformat())
                return close_ts.to_pydatetime().astimezone(UTC_TZ)
        except Exception as exc:
            logger.debug("session_close_utc fallback for %s: %s", day, exc)

    close_et = dt.datetime(day.year, day.month, day.day, 16, 0, tzinfo=ET_TZ)
    return close_et.astimezone(UTC_TZ)


def is_within_et_window(
    target_hour: int,
    target_minute: int,
    tolerance_minutes: int = 35,
    current_et: dt.datetime | None = None,
) -> bool:
    """DST-safe check used by dual-cron GitHub Actions triggers.

    Returns True when `current_et` is within `±tolerance_minutes` of
    `(target_hour, target_minute)` in `America/New_York`.
    """
    now = current_et.astimezone(ET_TZ) if current_et is not None else now_et()
    target = now.replace(hour=target_hour, minute=target_minute, second=0, microsecond=0)
    delta_minutes = abs((now - target).total_seconds()) / 60.0
    # Handle midnight wrap-around safely (e.g., 23:55 vs 00:05)
    delta_minutes = min(delta_minutes, 1440.0 - delta_minutes)
    return delta_minutes <= tolerance_minutes
