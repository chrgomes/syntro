"""
Broker CSV import for tracked portfolios: read an activity export, guess which column is which and
what each action means, and turn the rows into ledger entries for a preview. No database or
network access here; the service checks the entries against the ledger and saves them.

Brokers' exports differ, so nothing is assumed about a particular one: columns are matched by
common header names (date, action, symbol, quantity, price, amount, commission, currency, ...) and
each distinct action value is mapped to an entry type by keywords. Both can be changed in the
preview. Actions it can't place (interest, fees, tax withheld, transfers of shares, ...) are
skipped unless mapped by hand.

A currency exchange is usually two rows on the same day, one paying out one currency (negative
amount) and one receiving the other; they're paired into one exchange entry.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date

import pandas as pd

from .engine import CAD_SUFFIXES, CURRENCIES, listing_currency

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000

FIELDS = ("date", "action", "symbol", "quantity", "price", "amount", "fee", "currency", "exchange", "description")
REQUIRED = ("date", "action")

# Header names per field, best first. Matched after lower-casing and dropping punctuation.
SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": ("transaction date", "trade date", "date", "activity date", "process date", "transaction time",
             "date time", "settlement date"),
    "action": ("action", "transaction type", "transaction", "activity type", "activity", "type", "code"),
    "symbol": ("symbol", "ticker", "security symbol", "stock symbol", "security", "instrument"),
    "quantity": ("quantity", "qty", "shares", "units", "number of shares"),
    "price": ("price", "unit price", "price per share", "trade price", "execution price"),
    "amount": ("net amount", "amount", "net", "total", "total amount", "value", "gross amount", "proceeds"),
    "fee": ("commission", "commissions", "fee", "fees", "commission and fees", "comm fee"),
    "currency": ("currency", "ccy", "settlement currency", "account currency"),
    "exchange": ("exchange", "listing exchange", "market"),
    "description": ("description", "details", "memo", "security description", "name"),
}

KINDS = ("buy", "sell", "deposit", "withdraw", "dividend", "exchange")
# Keywords per entry type, checked in this order against the action's words.
KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("exchange", ("fx", "fxt", "fxconversion", "exchange", "conversion", "norbert")),
    ("sell", ("sell", "sold", "sale")),
    ("buy", ("buy", "bought", "purchase", "purchased")),
    ("dividend", ("div", "dividend", "dividends", "distribution", "dist")),
    ("withdraw", ("withdrawal", "withdraw", "wd", "wdl", "eftout", "transferout")),
    ("deposit", ("deposit", "deposits", "contribution", "contrib", "cont", "con", "eftin", "transferin", "fundsin")),
)
# Actions that are never guessed as anything (the words above can appear inside them).
NEVER = ("tax", "nrt", "withholding", "interest", "fee", "reinvest", "drip", "split", "journal")

EXCHANGE_SUFFIX = {"TSX": ".TO", "TSE": ".TO", "TOR": ".TO", "XTSE": ".TO", "CA": ".TO",
                   "TSXV": ".V", "CDNX": ".V", "VEN": ".V", "XTSX": ".V",
                   "NEO": ".NE", "AEQUITAS": ".NE", "CBOE CANADA": ".NE",
                   "CSE": ".CN", "CNSX": ".CN"}


class ImportError_(ValueError):
    """The file can't be read at all; the message is shown to the admin."""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", str(text).lower())).strip()


def read(raw: bytes) -> pd.DataFrame:
    """The CSV as text columns, with the header row found among the first lines (some exports start
    with an account summary)."""
    if len(raw) > MAX_BYTES:
        raise ImportError_("The file is larger than 5 MB.")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text.strip():
        raise ImportError_("The file is empty.")
    try:
        dialect = csv.Sniffer().sniff(text[:20_000], delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    lines = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    header_at = None
    for i, row in enumerate(lines[:30]):
        names = {_norm(c) for c in row if c.strip()}
        hits = sum(1 for syns in SYNONYMS.values() if names & set(syns))
        if hits >= 3:
            header_at = i
            break
    if header_at is None:
        raise ImportError_("Couldn't find a header row with columns such as Date, Action, Symbol and Quantity.")
    header = [c.strip() or f"Column {j + 1}" for j, c in enumerate(lines[header_at])]
    seen: Counter = Counter()
    for j, name in enumerate(header):            # make names unique
        seen[name] += 1
        if seen[name] > 1:
            header[j] = f"{name} ({seen[name]})"
    body = [r + [""] * (len(header) - len(r)) for r in lines[header_at + 1:] if any(c.strip() for c in r)]
    if len(body) > MAX_ROWS:
        raise ImportError_(f"The file has more than {MAX_ROWS} rows: split it by year.")
    frame = pd.DataFrame([r[:len(header)] for r in body], columns=header, dtype=str)
    frame.index = range(header_at + 2, header_at + 2 + len(frame))       # the file's line numbers
    return frame


def guess_mapping(columns: list[str]) -> dict[str, str | None]:
    """The best column for each field, by header name (each column used once)."""
    normal = {c: _norm(c) for c in columns}
    used: set[str] = set()
    mapping: dict[str, str | None] = {}
    for f in FIELDS:
        mapping[f] = None
        for syn in SYNONYMS[f]:
            match = next((c for c in columns if normal[c] == syn and c not in used), None)
            if match:
                mapping[f] = match
                used.add(match)
                break
    return mapping


def guess_kind(action: str) -> str | None:
    words = _norm(action).split()
    joined = "".join(words)
    if not words or any(w.startswith(n) for w in words for n in NEVER):
        return None
    for kind, keys in KEYWORDS:
        if any(w in keys for w in words) or joined in keys:
            return kind
    return None


def number(text: str | None) -> float | None:
    """'1,234.50', '$-12.00', '(12.00)', '12.00 USD', '' -> float or None."""
    if text is None:
        return None
    s = str(text).strip()
    if not s or s in ("-", "--"):
        return None
    negative = s.startswith("(") and s.endswith(")")
    s = re.sub(r"[^\d.,\-eE]", "", s)
    if s.count(",") and s.count("."):
        # whichever comes last is the decimal point: 1,234.50 or 1.234,50
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif s.count(",") == 1 and len(s.split(",")[1]) != 3:
        s = s.replace(",", ".")                   # decimal comma
    else:
        s = s.replace(",", "")
    try:
        value = float(s)
    except ValueError:
        return None
    return -abs(value) if negative else value


def ticker_of(symbol: str, exchange: str, currency: str | None, cad_suffix: str) -> str:
    t = symbol.strip().upper().replace(" ", "")
    if not t:
        return ""
    for sep in (":", "-"):                       # RY:CA, RY-T
        if sep in t and not t.endswith(CAD_SUFFIXES):
            base, _, tail = t.rpartition(sep)
            if tail in ("CA", "CN", "T", "TO", "TSX"):
                t = base + (".CN" if tail == "CN" else ".TO")
    if t.endswith(CAD_SUFFIXES) or "." in t:
        return t
    suffix = EXCHANGE_SUFFIX.get(exchange.strip().upper()) if exchange else None
    if suffix:
        return t + suffix
    if currency == "CAD" and cad_suffix:
        return t + cad_suffix
    return t


@dataclass
class Options:
    mapping: dict[str, str | None] = field(default_factory=dict)     # field -> column (missing: guessed)
    actions: dict[str, str] = field(default_factory=dict)            # action value -> kind or "skip"
    day_first: bool | None = None                                    # None: guessed from the dates
    cad_suffix: str = ".TO"                                          # for CAD stocks with no suffix; "" for none
    base: str = "CAD"                                                # currency of cash rows without one


@dataclass
class Row:
    line: int
    action: str
    kind: str | None
    day: str | None = None
    ticker: str | None = None
    quantity: float | None = None
    price: float | None = None
    amount: float | None = None
    fee: float = 0.0
    currency: str | None = None
    note: str = ""
    status: str = "ok"             # ok | skipped | duplicate | error
    message: str = ""
    lines: list[int] = field(default_factory=list)   # both lines of a paired exchange

    def entry(self) -> dict:
        return {"kind": self.kind, "day": date.fromisoformat(self.day), "ticker": self.ticker,
                "quantity": self.quantity, "price": self.price, "amount": self.amount, "fee": self.fee,
                "currency": self.currency, "note": self.note}


def _day_first(values: pd.Series) -> bool:
    """True when some date only parses day-first (a first number above 12)."""
    for v in values.dropna():
        m = re.match(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-]\d{2,4}", str(v))
        if m and int(m.group(1)) > 12:
            return True
    return False


def _dates(values: pd.Series, day_first: bool) -> pd.Series:
    iso = values.str.match(r"\s*\d{4}-\d{2}-\d{2}", na=False)
    out = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")
    if iso.any():
        out[iso] = pd.to_datetime(values[iso].str.strip().str[:10], errors="coerce", format="%Y-%m-%d")
    rest = ~iso & values.str.strip().astype(bool)
    if rest.any():
        out[rest] = pd.to_datetime(values[rest], errors="coerce", dayfirst=day_first, format="mixed")
    return out


def parse(frame: pd.DataFrame, opts: Options) -> dict:
    """Preview: the mapping used, the actions found, and one row per entry (or skipped line)."""
    columns = list(frame.columns)
    mapping = guess_mapping(columns)
    for f, col in opts.mapping.items():
        if f in FIELDS:
            mapping[f] = col if col in columns else None
    missing = [f for f in REQUIRED if not mapping.get(f)]
    col = lambda f: frame[mapping[f]].fillna("") if mapping.get(f) else pd.Series("", index=frame.index)  # noqa: E731

    actions_raw = col("action").str.strip()
    found = Counter(a for a in actions_raw if a)
    actions = {a: opts.actions.get(a) or guess_kind(a) or "skip" for a in found}
    action_list = [{"value": a, "count": n, "kind": actions[a], "guessed": a not in opts.actions}
                   for a, n in found.most_common()]

    day_first = opts.day_first if opts.day_first is not None else _day_first(col("date"))
    days = _dates(col("date"), day_first)
    if missing:
        return {"columns": columns, "mapping": mapping, "missing": missing, "actions": action_list,
                "dayFirst": day_first, "rows": [], "order": "file"}

    rows: list[Row] = []
    fx: list[Row] = []
    for line in frame.index:
        action = actions_raw[line]
        kind = actions.get(action, "skip") if action else "skip"
        desc = col("description")[line].strip()
        row = Row(line=line, action=action, kind=None if kind == "skip" else kind, lines=[line],
                  note=f"Imported: {action}{' · ' + desc if desc else ''}"[:300])
        d = days[line]
        if pd.isna(d):
            row.status, row.message = "error", f"Can't read the date \"{col('date')[line]}\"."
            rows.append(row)
            continue
        row.day = d.date().isoformat()
        if kind == "skip":
            row.status, row.message = "skipped", ("No action." if not action else
                                                  f"\"{action}\" isn't mapped to an entry type.")
            rows.append(row)
            continue
        currency = col("currency")[line].strip().upper()[:3] or None
        if currency and currency not in CURRENCIES:
            row.status, row.message = "error", f"Currency {currency}: only CAD and USD are supported."
            rows.append(row)
            continue
        qty, price, amount = number(col("quantity")[line]), number(col("price")[line]), number(col("amount")[line])
        fee = abs(number(col("fee")[line]) or 0.0)
        if kind in ("buy", "sell"):
            ticker = ticker_of(col("symbol")[line], col("exchange")[line], currency, opts.cad_suffix)
            qty = abs(qty) if qty else None
            if not price and amount and qty:
                price = max(abs(amount) + (-fee if kind == "buy" else fee), 0.0) / qty
            price = abs(price) if price else None
            if not ticker or not qty or not price:
                row.status = "error"
                row.message = "Needs a symbol, a quantity and a price (or an amount)."
            elif currency and currency != listing_currency(ticker):
                row.status = "error"
                row.message = (f"Recorded in {currency}, but {ticker} trades in {listing_currency(ticker)}. "
                               "Check the symbol (a Canadian listing needs .TO, .V, .NE or .CN).")
            row.ticker, row.quantity, row.price, row.fee = ticker or None, qty, price, fee
            row.currency = listing_currency(ticker) if ticker else currency
        elif kind == "exchange":
            row.amount, row.currency = amount, currency or opts.base
            if amount is None or amount == 0:
                row.status, row.message = "error", "A currency exchange row needs a signed amount."
                rows.append(row)
            else:
                fx.append(row)
            continue
        else:
            amount = abs(amount) if amount else None
            if not amount:
                row.status, row.message = "error", "Needs an amount."
            row.amount, row.currency = amount, currency or opts.base
            if kind == "dividend":
                symbol = col("symbol")[line].strip()
                row.ticker = ticker_of(symbol, col("exchange")[line], currency, opts.cad_suffix) or None if symbol else None
        rows.append(row)
    rows.extend(_pair_exchanges(fx))

    order = "file"
    dated = [r for r in rows if r.day]
    if len(dated) > 1 and dated[0].day > dated[-1].day:
        order = "reversed"                         # newest first in the file: replay oldest first
    return {"columns": columns, "mapping": mapping, "missing": [], "actions": action_list, "dayFirst": day_first,
            "rows": rows, "order": order}


def _pair_exchanges(fx: list[Row]) -> list[Row]:
    """Pairs each exchange row paying one currency with a row receiving the other on the same day."""
    out: list[Row] = []
    pool = sorted(fx, key=lambda r: (r.day, r.line))
    used: set[int] = set()
    for r in pool:
        if r.line in used or r.amount >= 0:
            continue
        mate = next((m for m in pool if m.line not in used and m.day == r.day and m.amount > 0
                     and m.currency != r.currency), None)
        if not mate:
            continue
        used.update((r.line, mate.line))
        out.append(Row(line=min(r.line, mate.line), action=r.action, kind="exchange", day=r.day,
                       amount=-r.amount, quantity=mate.amount, currency=r.currency,
                       note=f"Imported: {r.action} {r.currency} to {mate.currency}"[:300],
                       lines=sorted((r.line, mate.line))))
    for r in pool:
        if r.line not in used:
            r.status = "error"
            r.message = ("Only one side of a currency exchange: no row on the same day "
                         f"{'receiving' if r.amount < 0 else 'paying'} the other currency.")
            out.append(r)
    return out


def key(kind: str, day: str, ticker: str | None, quantity: float | None, price: float | None,
        amount: float | None) -> tuple:
    r = lambda v, n: round(v, n) if v is not None else None  # noqa: E731
    return (kind, day, ticker or None, r(quantity, 4), r(price, 4), r(amount, 2))


def mark_duplicates(rows: list[Row], existing: list[tuple]) -> None:
    """Marks rows matching an entry already in the ledger (each existing entry matches once)."""
    left = Counter(existing)
    for row in rows:
        if row.status != "ok":
            continue
        k = key(row.kind, row.day, row.ticker, row.quantity, row.price, row.amount)
        if left[k] > 0:
            left[k] -= 1
            row.status, row.message = "duplicate", "Already in the ledger."


def chronological(rows: list[Row], order: str) -> list[Row]:
    """Oldest first; rows on the same day keep the file's order (reversed for newest-first files)."""
    by_line = sorted(rows, key=lambda r: r.line, reverse=order == "reversed")
    return sorted(by_line, key=lambda r: r.day or "")


def out(row: Row) -> dict:
    return asdict(row)
