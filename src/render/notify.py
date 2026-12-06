"""Optional Telegram and Discord daily digest notifications."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from config.settings import Settings

logger = logging.getLogger(__name__)


def format_digest_text(summary: dict[str, Any], dashboard_url: str = "") -> str:
    """Format a concise multi-line market digest from `summary.json`."""
    mkt = summary["market"]
    ind = summary["industry_summary"]
    tag = "PRELIM" if summary.get("is_prelim") else "EOD"

    def _f(v: float | None, fmt: str = ".2f", suffix: str = "") -> str:
        return f"{v:{fmt}}{suffix}" if v is not None else "—"

    lines = [
        f"US Market Monitor [{tag}] — {summary['date']}",
        f"S&P 500: {_f(mkt.get('sp500_close'), ',.2f')} ({_f(mkt.get('sp500_chg_pct'), '+.2f', '%')})",
        f"4% Pulse: UP {mkt.get('up_4pct', 0)} / DN {mkt.get('dn_4pct', 0)} | 10d Ratio: {_f(mkt.get('ratio_10d'))}",
        f"Breadth: >20D {_f(mkt.get('pct_above_20d'), '.1f', '%')} | >50D {_f(mkt.get('pct_above_50d'), '.1f', '%')} | N={mkt.get('breadth_universe_n', 0):,}",
        f"ATR Ext: SPY {_f(mkt.get('spy_atr_ext'), '+.2f')} | QQQ {_f(mkt.get('qqq_atr_ext'), '+.2f')}",
        f"MLI: {_f(mkt.get('mli_pct'), '.1f', '%')} ({mkt.get('mlt_n', 0)}/{mkt.get('mom_universe_n', 0)}) — {mkt.get('mli_regime', '')}",
        f"Rotation r(Δlift, pace): {_f(ind.get('correlation_r'), '+.2f')}",
    ]

    top_strong = ind.get("top_strong") or []
    if top_strong:
        strong_str = ", ".join(f"{x['industry']} ({x['lift']:.2f}x)" for x in top_strong[:3])
        lines.append(f"Top Strong: {strong_str}")

    top_up = ind.get("top_strengthening") or []
    if top_up:
        up_str = ", ".join(f"{x['industry']} ({x['delta_lift']:+.2f})" for x in top_up[:3])
        lines.append(f"Strengthening: {up_str}")

    top_dn = ind.get("top_weakening") or []
    if top_dn:
        dn_str = ", ".join(f"{x['industry']} ({x['delta_lift']:+.2f})" for x in top_dn[:3])
        lines.append(f"Weakening: {dn_str}")

    if dashboard_url:
        lines.append(f"Dashboard: {dashboard_url}")

    return "\n".join(lines)


def send_notifications(summary: dict[str, Any], settings: Settings) -> list[str]:
    """Send configured Telegram / Discord digests. Returns list of channels notified."""
    sent: list[str] = []
    text = format_digest_text(summary, dashboard_url=settings.public_dashboard_url)

    with httpx.Client(timeout=15.0) as client:
        if settings.telegram_bot_token and settings.telegram_chat_id:
            url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
            resp = client.post(
                url,
                json={
                    "chat_id": settings.telegram_chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
            )
            resp.raise_for_status()
            sent.append("telegram")
            logger.info("Sent Telegram daily digest.")

        if settings.discord_webhook_url:
            resp = client.post(settings.discord_webhook_url, json={"content": f"```\n{text}\n```"})
            resp.raise_for_status()
            sent.append("discord")
            logger.info("Sent Discord daily digest.")

    return sent
