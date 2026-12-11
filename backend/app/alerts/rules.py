"""When orders fill and alerts fire. No database or network access."""
from __future__ import annotations

from datetime import date


def order_triggered(side: str, type_: str, level: float, price: float) -> bool:
    """
    limit buy: at or below the level (buy no higher than it); limit sell: at or above.
    stop buy: at or above (buy on the way up); stop sell: at or below (cut a loss, or lock in a gain).
    """
    if type_ == "limit":
        return price <= level if side == "buy" else price >= level
    return price >= level if side == "buy" else price <= level


def describe_order(side: str, type_: str) -> str:
    return {
        ("buy", "limit"): "buys once the price is at or below",
        ("sell", "limit"): "sells once the price is at or above",
        ("buy", "stop"): "buys once the price rises to",
        ("sell", "stop"): "sells once the price falls to",
    }[(side, type_)]


def alert_check(kind: str, threshold: float, armed: bool, price: float | None, change: float | None,
                triggered_on: date | None, today: date) -> tuple[bool, bool]:
    """
    (fires, armed afterwards). above/below fire on crossing the level while armed and re-arm once
    the price is back on the other side; move fires when the day's move reaches the threshold
    (a percentage, either way), at most once a day.
    """
    if kind == "move":
        hit = change is not None and abs(change) * 100 >= threshold
        return hit and triggered_on != today, armed
    if price is None:
        return False, armed
    hit = price >= threshold if kind == "above" else price <= threshold
    if hit:
        return armed, False
    return False, True
