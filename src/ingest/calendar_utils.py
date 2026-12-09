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


def latest_trading_day(
    as_of: dt.date | None = None,
    *,
    now_utc: dt.datetime | None = None,
    require_sip_settled: bool = True,
    settle_delay_minutes: int = 16,
) -> dt.date:
    """Return the most recent completed NYSE trading day.

    When `as_of` is omitted and `require_sip_settled` is True, if today is an
    open NYSE session that has not yet passed `session_close + 16 minutes`
    (the Alpaca Free Basic SIP 15-minute delay boundary), steps back to the
    previous completed trading session so intraday runs never hit 403.
    """
    current_utc = (now_utc or dt.datetime.now(UTC_TZ)).astimezone(UTC_TZ)
    today_et = current_utc.astimezone(ET_TZ).date()
    target = as_of or today_et

    cal = _get_xnys_calendar()
    candidate: dt.date | None = None
    if cal is not None:
        try:
            first_session = cal.first_session.date()
            last_session = cal.last_session.date()
            if first_session <= target <= last_session:
                candidate = cal.date_to_session(target.isoformat(), direction="previous").date()
        except Exception as exc:
            logger.debug("latest_trading_day fallback for %s: %s", target, exc)

    if candidate is None:
        cursor = target
        while cursor.weekday() >= 5:
            cursor -= dt.timedelta(days=1)
        candidate = cursor

    if as_of is None and require_sip_settled and candidate == today_et:
        settled_utc = session_close_utc(candidate) + dt.timedelta(minutes=settle_delay_minutes)
        if current_utc < settled_utc:
            return shift_trading_days(candidate, -1)

    return candidate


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


def is_in_et_time_range(
    start_hour: int,
    start_minute: int,
    end_hour: int,
    end_minute: int,
    current_et: dt.datetime | None = None,
) -> bool:
    """Return True if `current_et` falls within `[start, end]` inclusive in America/New_York.

    Asymmetric forward-tolerant windows (e.g., 16:18–17:15 ET for prelim and
    21:20–22:20 ET for EOD) prevent off-DST triggers from running early while
    tolerating up to ~50 minutes of GitHub Actions cron queue jitter.
    """
    now = current_et.astimezone(ET_TZ) if current_et is not None else now_et()
    cur_mins = now.hour * 60 + now.minute
    start_mins = start_hour * 60 + start_minute
    end_mins = end_hour * 60 + end_minute
    if start_mins <= end_mins:
        return start_mins <= cur_mins <= end_mins
    return cur_mins >= start_mins or cur_mins <= end_mins
