"""
Technical indicators from daily prices, with a plain-language reading of the latest values.

  sma20/50/200     simple moving averages of the close
  bb_upper/lower   Bollinger bands: 20-day average +/- 2 standard deviations (population)
  rsi              14-day Relative Strength Index, Wilder's smoothing: 0-100
  macd             12-day EMA minus 26-day EMA; macd_signal is its 9-day EMA; macd_hist the difference
  atr              14-day Average True Range, Wilder's smoothing, in price units

Each series is computed over all the history passed in and is null until it has enough days
(the first 199 days of sma200, for example), so ask for more history than you show.
A description of the past, not a trading signal.
"""
from __future__ import annotations

import math

import pandas as pd

RSI_DAYS, ATR_DAYS = 14, 14
BB_DAYS, BB_K = 20, 2.0
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
CROSS_LOOKBACK = 5          # a MACD or 50/200 cross within this many days counts as "recent"
COLUMNS = ("sma20", "sma50", "sma200", "bb_upper", "bb_lower", "rsi", "macd", "macd_signal", "macd_hist", "atr")


def _wilder(series: pd.Series, days: int) -> pd.Series:
    """Wilder's moving average: seeded with the simple mean of the first `days` values."""
    out = pd.Series(float("nan"), index=series.index)
    values = series.dropna()
    if len(values) < days:
        return out
    avg = values.iloc[:days].mean()
    out[values.index[days - 1]] = avg
    for idx, v in values.iloc[days:].items():
        avg = (avg * (days - 1) + v) / days
        out[idx] = avg
    return out


def rsi(close: pd.Series, days: int = RSI_DAYS) -> pd.Series:
    delta = close.diff()
    gain = _wilder(delta.clip(lower=0), days)
    loss = _wilder((-delta).clip(lower=0), days)
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    out[(loss == 0) & gain.notna()] = 100.0           # only gains: RSI is 100 by definition
    return out


def atr(high: pd.Series, low: pd.Series, close: pd.Series, days: int = ATR_DAYS) -> pd.Series:
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    tr.iloc[0] = high.iloc[0] - low.iloc[0]
    return _wilder(tr, days)


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    """Adds the indicator columns to a frame with Close (and High, Low for ATR)."""
    close = frame["Close"].astype(float)
    out = pd.DataFrame(index=frame.index)
    for n in (20, 50, 200):
        out[f"sma{n}"] = close.rolling(n).mean()
    std = close.rolling(BB_DAYS).std(ddof=0)
    out["bb_upper"] = out["sma20"] + BB_K * std
    out["bb_lower"] = out["sma20"] - BB_K * std
    out["rsi"] = rsi(close)
    fast = close.ewm(span=MACD_FAST, adjust=False).mean()
    slow = close.ewm(span=MACD_SLOW, adjust=False).mean()
    macd = fast - slow
    macd[: MACD_SLOW - 1] = float("nan")              # not meaningful before the slow EMA has a month
    signal = macd.ewm(span=MACD_SIGNAL, adjust=False).mean()
    signal[: MACD_SLOW + MACD_SIGNAL - 2] = float("nan")
    out["macd"], out["macd_signal"], out["macd_hist"] = macd, signal, macd - signal
    if {"High", "Low"} <= set(frame.columns) and frame[["High", "Low"]].notna().all().all():
        out["atr"] = atr(frame["High"].astype(float), frame["Low"].astype(float), close)
    else:
        out["atr"] = float("nan")
    return out


def _num(v) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) or pd.isna(v) else float(v)


def _days_since_cross(a: pd.Series, b: pd.Series) -> tuple[int, str] | None:
    """Days since `a` last crossed `b`, and which way ('above' or 'below'), within the lookback."""
    diff = (a - b).dropna()
    sign = diff.gt(0)
    tail = sign.iloc[-(CROSS_LOOKBACK + 1):]
    for back in range(len(tail) - 1, 0, -1):
        if tail.iloc[back] != tail.iloc[back - 1]:
            return len(tail) - 1 - back, "above" if tail.iloc[back] else "below"
    return None


def _ago(days: int) -> str:
    return "today" if days == 0 else "yesterday" if days == 1 else f"{days} trading days ago"


def readings(frame: pd.DataFrame, ind: pd.DataFrame) -> list[dict]:
    """One plain-language line per indicator for the latest day. tone: up | down | neutral."""
    close = frame["Close"].astype(float)
    last = ind.iloc[-1]
    price = float(close.iloc[-1])
    out = []

    sma50, sma200 = _num(last["sma50"]), _num(last["sma200"])
    if sma200 is not None and sma50 is not None:
        above50, above200 = price > sma50, price > sma200
        cross = _days_since_cross(ind["sma50"], ind["sma200"])
        if above50 and above200:
            text, tone = "Price is above its 50- and 200-day averages: uptrend.", "up"
        elif not above50 and not above200:
            text, tone = "Price is below its 50- and 200-day averages: downtrend.", "down"
        else:
            text, tone = (f"Price is {'above' if above50 else 'below'} its 50-day average but "
                          f"{'above' if above200 else 'below'} its 200-day: mixed."), "neutral"
        if cross:
            name = "golden cross" if cross[1] == "above" else "death cross"
            text += f" The 50-day crossed {cross[1]} the 200-day {_ago(cross[0])} (a \"{name}\")."
        out.append({"key": "trend", "label": "Moving averages", "value": price / sma200 - 1, "unit": "pct",
                    "valueLabel": "vs 200-day", "text": text, "tone": tone})
    elif sma50 is not None:
        out.append({"key": "trend", "label": "Moving averages", "value": price / sma50 - 1, "unit": "pct",
                    "valueLabel": "vs 50-day",
                    "text": f"Price is {'above' if price > sma50 else 'below'} its 50-day average "
                            "(the 200-day needs more saved history).",
                    "tone": "up" if price > sma50 else "down"})

    r = _num(last["rsi"])
    if r is not None:
        if r >= 70:
            text, tone = "Overbought: strong recent gains, often followed by a pause or pullback.", "down"
        elif r <= 30:
            text, tone = "Oversold: heavy recent selling, often followed by a bounce.", "up"
        else:
            text, tone = f"Neutral (between 30 and 70), leaning {'positive' if r >= 50 else 'negative'}.", "neutral"
        out.append({"key": "rsi", "label": "RSI (14)", "value": r, "unit": "index", "text": text, "tone": tone})

    m, s = _num(last["macd"]), _num(last["macd_signal"])
    if m is not None and s is not None:
        above = m > s
        text = f"MACD is {'above' if above else 'below'} its signal line: momentum is {'building' if above else 'fading'}."
        cross = _days_since_cross(ind["macd"], ind["macd_signal"])
        if cross:
            text += f" It crossed {cross[1]} {_ago(cross[0])}."
        out.append({"key": "macd", "label": "MACD (12, 26, 9)", "value": m - s, "unit": "price",
                    "valueLabel": "vs signal", "text": text, "tone": "up" if above else "down"})

    up, lo = _num(last["bb_upper"]), _num(last["bb_lower"])
    if up is not None and lo is not None and up > lo:
        pct_b = (price - lo) / (up - lo)
        width = (up - lo) / _num(last["sma20"])
        if pct_b > 1:
            text, tone = "Closed above the upper band: an unusually strong move for this stock.", "neutral"
        elif pct_b < 0:
            text, tone = "Closed below the lower band: an unusually weak move for this stock.", "neutral"
        else:
            text, tone = f"Inside the bands, {'in the upper half' if pct_b >= 0.5 else 'in the lower half'}.", "neutral"
        widths = ((ind["bb_upper"] - ind["bb_lower"]) / ind["sma20"]).dropna().tail(126)
        if len(widths) >= 60 and width <= widths.quantile(0.1):
            text += " The bands are unusually narrow (a \"squeeze\"), which often comes before a bigger move."
        out.append({"key": "bollinger", "label": "Bollinger bands (20, 2)", "value": pct_b, "unit": "ratio",
                    "valueLabel": "%B", "text": text, "tone": tone})

    a = _num(last["atr"])
    if a is not None and price:
        out.append({"key": "atr", "label": "ATR (14)", "value": a / price, "unit": "pct", "valueLabel": "of price",
                    "text": f"A typical day's range is about {a / price:.1%} of the price "
                            f"({a:,.2f} in price terms), useful for sizing stops.",
                    "tone": "neutral"})
    return out


def series(frame: pd.DataFrame, ind: pd.DataFrame, bars: int) -> list[dict]:
    """The last `bars` days as chart points: OHLCV plus each indicator (null while warming up)."""
    names = {"sma20": "sma20", "sma50": "sma50", "sma200": "sma200", "bb_upper": "bbUpper", "bb_lower": "bbLower",
             "rsi": "rsi", "macd": "macd", "macd_signal": "macdSignal", "macd_hist": "macdHist", "atr": "atr"}
    points = []
    for d, row in frame.tail(bars).iterrows():
        p = {"date": pd.Timestamp(d).strftime("%Y-%m-%d"), "close": float(row["Close"])}
        for col, key in (("Open", "open"), ("High", "high"), ("Low", "low"), ("Volume", "volume")):
            if col in row and not pd.isna(row[col]):
                p[key] = float(row[col])
        irow = ind.loc[d]
        for col, key in names.items():
            p[key] = _num(irow[col])
        points.append(p)
    return points
