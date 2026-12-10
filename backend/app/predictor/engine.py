"""
Prediction engine for the admin Predictor (research tool, not investment advice).

Same method as stock_price_predictor.py, packaged as run_prediction(), which
returns a JSON-ready dict for the API:
  - walk-forward test of Ridge and gradient boosting vs a naive baseline
  - drop-one-group factor test on the first 80% of history
  - untouched holdout test on the last 20%
  - next-day forecast with a 95% range from out-of-sample errors
  - out-of-sample predicted vs actual series and recent price history for charts
"""

import io

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

N_SPLITS = 5
NAIVE = "Naive (no change)"
HISTORY_DAYS = 250
MIN_ROWS = 300
HOLDOUT_FRACTION = 0.2      # last 20% of history is never used for factor selection
KEEP_THRESHOLD = 0.001      # a factor group is kept if dropping it raises error by > 0.1%
RANGE_Z = 1.96              # 95% forecast range


# ---------------------------------------------------------------- data loading
def synthetic_data(days=1500, seed=7):
    """
    Demo data. The stock follows the market plus noise. A small, realistic amount
    of predictive signal is PLANTED in the sentiment and earnings columns, so you
    can see how the script reacts when a feature carries real information.
    Real markets give no such guarantee.
    """
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-02", periods=days)

    mkt_ret = 0.0003 + rng.normal(0, 0.01, days)
    market = pd.DataFrame({"Close": 3000 * np.exp(np.cumsum(mkt_ret))}, index=dates)

    sentiment = np.clip(pd.Series(rng.normal(0, 0.35, days)).ewm(span=3).mean().values, -1, 1)

    surprise = np.full(days, np.nan)
    report_days = np.arange(40, days, 63)                 # roughly quarterly
    surprise[report_days] = rng.normal(0.02, 0.06, len(report_days))
    drift = pd.Series(surprise).ffill().fillna(0).values
    days_since = np.array([d - report_days[report_days <= d].max() if (report_days <= d).any()
                           else 999 for d in range(days)])
    drift_effect = np.where(days_since < 40, drift * 0.03, 0)

    noise = rng.normal(0, 0.014, days)
    stock_ret = 1.2 * mkt_ret + noise
    stock_ret[1:] += 0.012 * sentiment[:-1] + drift_effect[:-1]   # signal shows up NEXT day
    stock_ret[report_days] += surprise[report_days] * 0.5         # jump on the report day

    volume = (1e6 * np.exp(rng.normal(0, 0.25, days)) * (1 + 20 * np.abs(stock_ret))).round()

    close = 100 * np.exp(np.cumsum(stock_ret))
    stock = pd.DataFrame({
        **synthetic_ohlc(close, seed + 1),
        "Close": close,
        "Volume": volume,
        "Sentiment": sentiment,
        "EarningsSurprise": surprise,
    }, index=dates)
    return stock, market


def synthetic_ohlc(close, seed):
    """Plausible Open/High/Low around a close series (own RNG, so closes are unchanged)."""
    rng = np.random.default_rng(seed)
    prev = np.concatenate([[close[0]], close[:-1]])
    open_ = prev * (1 + rng.normal(0, 0.004, len(close)))       # small overnight gap
    top, bottom = np.maximum(open_, close), np.minimum(open_, close)
    high = top * (1 + np.abs(rng.normal(0, 0.006, len(close))))
    low = bottom * (1 - np.abs(rng.normal(0, 0.006, len(close))))
    return {"Open": open_, "High": high, "Low": low}


def read_csv_bytes(raw: bytes, name: str) -> pd.DataFrame:
    """Parse an uploaded CSV with a Date column and at least a Close column."""
    try:
        df = pd.read_csv(io.BytesIO(raw))
    except Exception as exc:
        raise ValueError(f"{name}: could not read CSV ({exc})") from exc
    df.columns = [c.strip() for c in df.columns]
    # Accept common export headers such as "Adj Close"
    if "Close" not in df and "Adj Close" in df:
        df["Close"] = df["Adj Close"]
    missing = {"Date", "Close"} - set(df.columns)
    if missing:
        raise ValueError(f"{name}: missing column(s) {', '.join(sorted(missing))}")
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    df = df.dropna(subset=["Date"]).set_index("Date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    for col in ("Open", "High", "Low", "Close", "Volume", "Sentiment", "EarningsSurprise"):
        if col in df:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def has_ohlc(df) -> bool:
    return all(c in df and df[c].notna().mean() > 0.9 for c in ("Open", "High", "Low", "Close"))


# ---------------------------------------------------------------- candlestick patterns
PATTERNS = {
    # name: (direction, candles, description)
    "Morning star": ("bullish", 3, "Big down day, small indecisive day, then a strong up day: possible bottom."),
    "Evening star": ("bearish", 3, "Big up day, small indecisive day, then a strong down day: possible top."),
    "Bullish engulfing": ("bullish", 2, "An up day whose body fully covers the previous down day's body."),
    "Bearish engulfing": ("bearish", 2, "A down day whose body fully covers the previous up day's body."),
    "Hammer": ("bullish", 1, "Long lower shadow after a decline: sellers pushed down, buyers pushed back."),
    "Shooting star": ("bearish", 1, "Long upper shadow after a rise: buyers pushed up, sellers pushed back."),
    "Doji": ("neutral", 1, "Open and close almost equal: indecision between buyers and sellers."),
}


def detect_patterns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Rule-based detection of common candlestick patterns.
    Returns a boolean DataFrame (one column per pattern) aligned to df's index.
    Each signal uses only that day's and earlier candles, so it's known at the close.
    """
    o, h, l, c = df["Open"], df["High"], df["Low"], df["Close"]
    body = (c - o).abs()
    rng = (h - l).replace(0, np.nan)
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    green, red = c > o, c < o
    avg_body = body.rolling(20, min_periods=5).mean()
    sma5 = c.rolling(5).mean().shift(1)
    downtrend, uptrend = c.shift(1) < sma5, c.shift(1) > sma5

    small = body <= 0.1 * rng
    p_o, p_c, p_body = o.shift(1), c.shift(1), body.shift(1)
    out = pd.DataFrame(index=df.index)
    out["Doji"] = small
    out["Hammer"] = (lower >= 2 * body) & (upper <= 0.25 * rng) & ~small & downtrend
    out["Shooting star"] = (upper >= 2 * body) & (lower <= 0.25 * rng) & ~small & uptrend
    out["Bullish engulfing"] = red.shift(1, fill_value=False) & green & (o <= p_c) & (c >= p_o) & (body > p_body)
    out["Bearish engulfing"] = green.shift(1, fill_value=False) & red & (o >= p_c) & (c <= p_o) & (body > p_body)

    big1 = body.shift(2) > avg_body.shift(2)
    small2 = body.shift(1) < 0.5 * avg_body.shift(1)
    mid1 = (o.shift(2) + c.shift(2)) / 2
    out["Morning star"] = red.shift(2, fill_value=False) & big1 & small2 & green & (c > mid1)
    out["Evening star"] = green.shift(2, fill_value=False) & big1 & small2 & red & (c < mid1)
    return out.fillna(False).astype(bool)


def pattern_events(df: pd.DataFrame, days: int) -> list[dict]:
    """One event per day (strongest pattern wins), for the last `days` rows."""
    flags = detect_patterns(df).iloc[-days:]
    events = []
    for d, row in flags.iterrows():
        for name in PATTERNS:                     # dict order = priority
            if row[name]:
                direction, candles, desc = PATTERNS[name]
                events.append({"date": iso(d), "name": name, "direction": direction,
                               "candles": candles, "description": desc})
                break
    return events


# ---------------------------------------------------------------- features
def rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = -delta.clip(upper=0).rolling(period).mean()
    return 100 - 100 / (1 + gain / loss.replace(0, np.nan))


def build_features(stock, market=None):
    """Returns (feature table, {group name: [columns]})."""
    close = stock["Close"]
    ret = close.pct_change()
    f = pd.DataFrame(index=stock.index)
    groups = {}

    # --- Price
    cols = []
    for lag in range(1, 6):
        f[f"ret_lag{lag}"] = ret.shift(lag - 1)
        cols.append(f"ret_lag{lag}")
    for w in (5, 10, 20, 50):
        f[f"ma_gap_{w}"] = close / close.rolling(w).mean() - 1
        cols.append(f"ma_gap_{w}")
    f["vol_20"] = ret.rolling(20).std()
    f["rsi_14"] = rsi(close) / 100
    groups["Price"] = cols + ["vol_20", "rsi_14"]

    # --- Momentum (skip the most recent week for the 12-month one, a common practice)
    f["mom_1m"] = close.pct_change(21)
    f["mom_3m"] = close.pct_change(63)
    f["mom_12m"] = close.shift(5).pct_change(247)
    groups["Momentum"] = ["mom_1m", "mom_3m", "mom_12m"]

    # --- Volume
    if "Volume" in stock:
        vol = stock["Volume"].replace(0, np.nan)
        f["volume_spike"] = vol / vol.rolling(20).mean()
        f["volume_trend"] = np.sign(ret) * np.log(f["volume_spike"])   # big volume on up or down days
        groups["Volume"] = ["volume_spike", "volume_trend"]

    # --- Market regime and risk
    if market is not None:
        m = market["Close"].reindex(stock.index).ffill()
        m_ret = m.pct_change()
        f["mkt_ret"] = m_ret
        f["mkt_above_200d"] = (m > m.rolling(200).mean()).astype(float)
        f["mkt_vol_20"] = m_ret.rolling(20).std() * np.sqrt(252)       # fear proxy
        f["mkt_vol_rank"] = f["mkt_vol_20"].rolling(252).rank(pct=True)
        f["beta_60"] = ret.rolling(60).cov(m_ret) / m_ret.rolling(60).var()
        f["rel_strength_1m"] = close.pct_change(21) - m.pct_change(21)
        groups["Market"] = ["mkt_ret", "mkt_above_200d", "mkt_vol_20",
                            "mkt_vol_rank", "beta_60", "rel_strength_1m"]

    # --- Sentiment
    if "Sentiment" in stock:
        s = stock["Sentiment"].ffill()
        f["sentiment"] = s
        f["sentiment_5d"] = s.rolling(5).mean()
        f["sentiment_change"] = s - s.rolling(20).mean()
        groups["Sentiment"] = ["sentiment", "sentiment_5d", "sentiment_change"]

    # --- Candlesticks (needs Open/High/Low)
    if has_ohlc(stock):
        o, h, l, c = stock["Open"], stock["High"], stock["Low"], close
        rng_ = (h - l).replace(0, np.nan)
        pats = detect_patterns(stock).astype(float)
        f["cdl_body"] = (c - o) / rng_                       # -1 (full red) to +1 (full green)
        f["cdl_upper"] = (h - np.maximum(o, c)) / rng_
        f["cdl_lower"] = (np.minimum(o, c) - l) / rng_
        f["cdl_gap"] = o / c.shift(1) - 1
        f["cdl_engulf"] = pats["Bullish engulfing"] - pats["Bearish engulfing"]
        f["cdl_star"] = pats["Morning star"] - pats["Evening star"]
        f["cdl_hammer"] = pats["Hammer"] - pats["Shooting star"]
        f["cdl_doji"] = pats["Doji"]
        groups["Candles"] = ["cdl_body", "cdl_upper", "cdl_lower", "cdl_gap",
                             "cdl_engulf", "cdl_star", "cdl_hammer", "cdl_doji"]

    # --- Earnings
    if "EarningsSurprise" in stock and stock["EarningsSurprise"].notna().any():
        es = stock["EarningsSurprise"]
        reported = es.notna()
        f["earn_surprise"] = es.ffill().fillna(0)
        counter = (~reported).astype(int).groupby(reported.cumsum()).cumsum()
        f["days_since_earn"] = np.where(reported.cumsum() > 0, counter, 999).clip(max=120) / 120
        f["earn_drift"] = f["earn_surprise"] * (f["days_since_earn"] < 40 / 120)
        groups["Earnings"] = ["earn_surprise", "days_since_earn", "earn_drift"]

    f["target"] = ret.shift(-1)       # tomorrow's return
    f["close"] = close
    return f, groups


# ---------------------------------------------------------------- models
MODEL_PARAMS = {
    "Ridge regression": {"alpha": 10.0, "standardize": True},
    "Gradient boosting": {"n_estimators": 200, "max_depth": 3, "learning_rate": 0.03, "subsample": 0.8,
                          "random_state": 0},
}


def make_models(names=None):
    ridge, gbr = MODEL_PARAMS["Ridge regression"], MODEL_PARAMS["Gradient boosting"]
    all_models = {
        "Ridge regression": lambda: make_pipeline(StandardScaler(), Ridge(alpha=ridge["alpha"])),
        "Gradient boosting": lambda: GradientBoostingRegressor(**gbr),
    }
    return {k: f() for k, f in all_models.items() if names is None or k in names}


def settings() -> dict:
    """Everything that shapes a forecast, recorded with each model version."""
    return {
        "models": MODEL_PARAMS,
        "walkForwardSplits": N_SPLITS,
        "minRows": MIN_ROWS,
        "holdoutFraction": HOLDOUT_FRACTION,
        "factorKeepThreshold": KEEP_THRESHOLD,
        "rangeZ": RANGE_Z,
        "target": "next-day return",
    }


def evaluate(data, feature_cols, names=None, keep_last_fold=False):
    """Walk-forward validation. Returns scores, out-of-sample error spread, last-fold series."""
    X, y, close = data[feature_cols].values, data["target"].values, data["close"].values
    actual_next = close * (1 + y)
    model_names = list(make_models(names))

    res = {n: {"mae": [], "dir": [], "resid": []} for n in model_names}
    res[NAIVE] = {"mae": [], "dir": [], "resid": []}
    last_fold = None

    folds = list(TimeSeriesSplit(n_splits=N_SPLITS).split(X))
    for i, (train_idx, test_idx) in enumerate(folds):
        truth = actual_next[test_idx]
        fold_preds = {}
        for name, model in make_models(names).items():
            model.fit(X[train_idx], y[train_idx])
            pred_ret = model.predict(X[test_idx])
            pred_price = close[test_idx] * (1 + pred_ret)
            fold_preds[name] = pred_price
            res[name]["mae"].append(np.mean(np.abs(pred_price - truth)))
            res[name]["dir"].append(np.mean(np.sign(pred_ret) == np.sign(y[test_idx])))
            res[name]["resid"].extend(y[test_idx] - pred_ret)
        res[NAIVE]["mae"].append(np.mean(np.abs(close[test_idx] - truth)))
        if keep_last_fold and i == len(folds) - 1:
            # Dates the predictions were MADE on; each is for the next trading day
            last_fold = {"made_on": data.index[test_idx], "actual": truth, "preds": fold_preds}

    scores = {k: (float(np.mean(v["mae"])), float(np.mean(v["dir"])) if v["dir"] else None)
              for k, v in res.items()}
    resid_std = {k: float(np.std(v["resid"])) for k, v in res.items() if v["resid"]}
    return scores, resid_std, last_fold


def group_importance(data, feature_cols, groups):
    """Drop-one-group test with Ridge. Positive change = removing the group hurts = it helps."""
    base, _, _ = evaluate(data, feature_cols, names=["Ridge regression"])
    base_mae = base["Ridge regression"][0]
    out = {}
    for g, cols in groups.items():
        remaining = [c for c in feature_cols if c not in cols]
        if not remaining:
            continue
        s, _, _ = evaluate(data, remaining, names=["Ridge regression"])
        out[g] = s["Ridge regression"][0] / base_mae - 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def verdict_label(change):
    if change > 0.001:
        return "helps"
    if change < -0.001:
        return "hurts"
    return "no effect"


def forecast(features, feature_cols, resid_std):
    train = features.dropna(subset=feature_cols + ["target"])
    latest = features[feature_cols].iloc[[-1]].copy()
    latest = latest.fillna(train[feature_cols].iloc[-1])
    last_close = float(features["close"].iloc[-1])
    out = []
    for name, model in make_models().items():
        model.fit(train[feature_cols].values, train["target"].values)
        pred_ret = float(model.predict(latest.values)[0])
        sd = resid_std[name]
        out.append({
            "model": name,
            "price": last_close * (1 + pred_ret),
            "low": last_close * (1 + pred_ret - RANGE_Z * sd),
            "high": last_close * (1 + pred_ret + RANGE_Z * sd),
            "expectedReturn": pred_ret,
        })
    return last_close, out


def iso(d):
    return pd.Timestamp(d).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- main entry
def run_prediction(stock: pd.DataFrame, market: pd.DataFrame | None, source: str) -> dict:
    if market is not None:
        market = market[["Close"]]
    features, groups = build_features(stock, market)
    all_cols = [c for cols in groups.values() for c in cols]
    labelled = features.dropna(subset=all_cols + ["target"])
    if len(labelled) < MIN_ROWS:
        raise ValueError(
            f"Only {len(labelled)} usable rows after building features; "
            "upload about 2+ years of daily data."
        )

    # 1) Walk-forward with every feature
    scores_all, _, _ = evaluate(labelled, all_cols)

    # 2) Factor test on the first 80%, holdout on the last 20%
    split = int(len(labelled) * (1 - HOLDOUT_FRACTION))
    dev, holdout = labelled.iloc[:split], labelled.iloc[split:]
    importance = group_importance(dev, all_cols, groups)
    keep = [g for g, ch in importance.items() if ch > KEEP_THRESHOLD]

    holdout_result = None
    feature_cols = all_cols
    if keep:
        selected = [c for g in keep for c in groups[g]]
        actual = holdout["close"].values * (1 + holdout["target"].values)
        naive_h = np.mean(np.abs(holdout["close"].values - actual))
        rows = {}
        for label, cols in (("all", all_cols), ("selected", selected)):
            m = make_models(["Ridge regression"])["Ridge regression"]
            m.fit(dev[cols].values, dev["target"].values)
            pred = m.predict(holdout[cols].values)
            mae = np.mean(np.abs(holdout["close"].values * (1 + pred) - actual))
            rows[label] = {
                "vsNaive": float(mae / naive_h - 1),
                "direction": float(np.mean(np.sign(pred) == np.sign(holdout["target"].values))),
            }
        holdout_result = {
            "selectedGroups": keep,
            "rows": int(len(holdout)),
            "startDate": iso(holdout.index[0]),
            "all": rows["all"],
            "selected": rows["selected"],
        }
        feature_cols = selected

    # 3) Final walk-forward with the chosen features, keep last fold for the chart
    scores, resid_std, last_fold = evaluate(labelled, feature_cols, keep_last_fold=True)
    naive_mae = scores[NAIVE][0]

    # 4) Next-day forecast
    last_close, preds = forecast(features, feature_cols, resid_std)
    last_date = features.index[-1]
    next_date = last_date + pd.offsets.BDay(1)

    beats = [n for n, (m, _) in scores.items() if n != NAIVE and m < naive_mae]
    holdout_beats = holdout_result is not None and holdout_result["selected"]["vsNaive"] < 0
    if holdout_beats:
        text = ("The selected features beat the naive baseline on data the selection never saw. "
                "That's a promising sign, but check it again on new data and with trading costs.")
    elif beats:
        text = ("A model edges past the naive baseline in walk-forward tests, but the holdout "
                "didn't confirm it, so treat the forecast with caution.")
    else:
        text = "No model beats the naive baseline, so these forecasts carry no real edge."

    ohlc = has_ohlc(stock)
    hist = stock.dropna(subset=["Close"]).iloc[-HISTORY_DAYS:]
    history_rows = []
    for d, row in hist.iterrows():
        point = {"date": iso(d), "close": float(row["Close"])}
        if ohlc and not np.isnan(row[["Open", "High", "Low"]].astype(float)).any():
            point.update(open=float(row["Open"]), high=float(row["High"]), low=float(row["Low"]))
        if "Volume" in hist and not pd.isna(row["Volume"]):
            point["volume"] = float(row["Volume"])
        history_rows.append(point)
    patterns = pattern_events(stock.dropna(subset=["Open", "High", "Low", "Close"]), HISTORY_DAYS) if ohlc else []
    series = []
    if last_fold:
        pos = features.index.get_indexer(last_fold["made_on"]) + 1
        last_fold["dates"] = features.index[np.minimum(pos, len(features) - 1)]
        n = min(120, len(last_fold["actual"]))
        for i in range(len(last_fold["actual"]) - n, len(last_fold["actual"])):
            series.append({
                "date": iso(last_fold["dates"][i]),
                "actual": float(last_fold["actual"][i]),
                **{k: float(v[i]) for k, v in last_fold["preds"].items()},
            })

    return {
        "source": source,
        "rows": int(len(labelled)),
        "startDate": iso(labelled.index[0]),
        "endDate": iso(labelled.index[-1]),
        "groups": list(groups),
        "featureCount": len(feature_cols),
        "walkForwardAllFeatures": [
            {"model": k, "mae": m, "vsNaive": m / scores_all[NAIVE][0] - 1, "direction": d}
            for k, (m, d) in scores_all.items()
        ],
        "walkForward": [
            {"model": k, "mae": m, "vsNaive": m / naive_mae - 1, "direction": d}
            for k, (m, d) in scores.items()
        ],
        "importance": [
            {"group": g, "change": float(ch), "verdict": verdict_label(ch),
             "features": groups[g]}
            for g, ch in importance.items()
        ],
        "holdout": holdout_result,
        "forecast": {
            "lastClose": last_close,
            "lastDate": iso(last_date),
            "nextDate": iso(next_date),
            "models": preds,
        },
        "verdict": {"beatsNaive": beats, "holdoutConfirmed": bool(holdout_beats), "text": text},
        "history": history_rows,
        "patterns": patterns,
        "hasOhlc": ohlc,
        "outOfSample": series,
    }


def run_demo() -> dict:
    stock, market = synthetic_data()
    return run_prediction(stock, market, source="demo")
