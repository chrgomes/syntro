"""Broker CSV import for tracked portfolios."""
import json

import numpy as np
import pandas as pd
import pytest

from .test_api import admin_headers, client, fresh_db  # noqa: F401,I001  (pytest fixtures)

from app.marketdata import FakeProvider, set_provider  # noqa: E402
from app.portfolio import importer  # noqa: E402

P = "/api/admin/portfolios"

# Newest first, with an account summary above the header, as some brokers export
ACTIVITY = """Account,12345678
Exported,2026-06-30

Transaction Date,Settlement Date,Action,Symbol,Description,Quantity,Price,Gross Amount,Commission,Net Amount,Currency,Activity Type
2026-03-02 00:00:00,2026-03-04,DIV,RY.TO,ROYAL BANK DIVIDEND,0,0,0,0,"14.40",CAD,Dividends
2026-02-10,2026-02-12,Sell,AAPL,APPLE INC,-5,190.00,950.00,-4.95,945.05,USD,Trades
2026-02-02,2026-02-02,FXT,,CURRENCY CONVERSION,0,0,,0,"-2,700.00",CAD,Other
2026-02-02,2026-02-02,FXT,,CURRENCY CONVERSION,0,0,,0,"2,000.00",USD,Other
2026-02-03,2026-02-05,Buy,AAPL,APPLE INC,10,180.00,-1800.00,-4.95,"(1,804.95)",USD,Trades
2026-01-15,2026-01-17,Buy,RY,ROYAL BANK,40,120.50,-4820.00,-9.95,-4829.95,CAD,Trades
2026-01-05,2026-01-05,CON,,CONTRIBUTION,0,0,0,0,"10,000.00",CAD,Deposits
2026-01-31,2026-01-31,INT,,INTEREST,0,0,0,0,0.42,CAD,Interest
2026-03-02,2026-03-02,NRT,RY.TO,NON-RES TAX,0,0,0,0,-2.16,CAD,Withholdings
"""


def frame(close, days=300):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=days)
    v = np.full(days, close)
    return pd.DataFrame({"Close": v, "Open": v, "High": v, "Low": v, "Volume": np.full(days, 1e6)}, index=idx)


@pytest.fixture(autouse=True)
def fake_market():
    provider = FakeProvider(frames={"USDCAD=X": frame(1.35, days=2600), "AAPL": frame(200.0), "RY.TO": frame(130.0)})
    set_provider(provider)
    yield provider
    set_provider(None)


def test_reading_and_guessing():
    f = importer.read(ACTIVITY.encode())
    assert f.index[0] == 5 and len(f) == 9                       # file line numbers
    m = importer.guess_mapping(list(f.columns))
    assert m["date"] == "Transaction Date" and m["action"] == "Action" and m["amount"] == "Net Amount"
    assert m["fee"] == "Commission" and m["currency"] == "Currency" and m["exchange"] is None
    assert [importer.guess_kind(a) for a in ("Buy", "SELL", "DIV", "CON", "FXT", "INT", "NRT", "Dividend reinvestment",
                                             "Withdrawal", "EFT out", "Bought")] == \
        ["buy", "sell", "dividend", "deposit", "exchange", None, None, None, "withdraw", "withdraw", "buy"]
    semi = importer.read("Date;Type;Ticker;Shares;Price;Amount\n03/02/2026;Buy;MSFT;2;400,50;-801,00\n".encode())
    assert list(semi.columns)[:3] == ["Date", "Type", "Ticker"]
    with pytest.raises(importer.ImportError_):
        importer.read(b"just,some,numbers\n1,2,3\n")


def test_numbers_tickers_and_dates():
    assert [importer.number(x) for x in ("1,234.50", "$-12.00", "(12.00)", "12.00 USD", "", "400,50", "1.234,5")] == \
        [1234.5, -12.0, -12.0, 12.0, None, 400.5, 1234.5]
    assert importer.ticker_of("ry", "", "CAD", ".TO") == "RY.TO"
    assert importer.ticker_of("RY", "TSX", None, "") == "RY.TO"
    assert importer.ticker_of("XYZ", "TSXV", "CAD", ".TO") == "XYZ.V"
    assert importer.ticker_of("RY:CA", "", None, "") == "RY.TO"
    assert importer.ticker_of("AAPL", "NASDAQ", "USD", ".TO") == "AAPL"
    assert importer.ticker_of("BRK.B", "", "USD", ".TO") == "BRK.B"
    f = importer.read(b"Date,Action,Symbol,Quantity,Price\n13/02/2026,Buy,AAPL,1,100\n03/02/2026,Buy,AAPL,1,100\n")
    rows = importer.parse(f, importer.Options())["rows"]
    assert importer.parse(f, importer.Options())["dayFirst"] is True and [r.day for r in rows] == ["2026-02-13", "2026-02-03"]


def test_parse_activity():
    p = importer.parse(importer.read(ACTIVITY.encode()), importer.Options(base="CAD"))
    assert p["order"] == "reversed" and not p["missing"]
    by_action = {a["value"]: a["kind"] for a in p["actions"]}
    assert by_action == {"DIV": "dividend", "Sell": "sell", "FXT": "exchange", "Buy": "buy", "CON": "deposit",
                         "INT": "skip", "NRT": "skip"}
    rows = {(r.kind, r.ticker): r for r in p["rows"] if r.status == "ok"}
    assert rows[("buy", "RY.TO")].price == 120.5 and rows[("buy", "RY.TO")].fee == 9.95
    assert rows[("sell", "AAPL")].quantity == 5 and rows[("sell", "AAPL")].price == 190
    fx = rows[("exchange", None)]
    assert (fx.currency, fx.amount, fx.quantity, fx.lines) == ("CAD", 2700, 2000, [7, 8])
    assert rows[("dividend", "RY.TO")].amount == 14.40
    assert sorted(r.status for r in p["rows"]).count("skipped") == 2
    ordered = importer.chronological(p["rows"], p["order"])
    assert [r.day for r in ordered] == sorted(r.day for r in ordered)

    # Mapped by hand: interest as a deposit; an unpaired exchange row is an error
    p = importer.parse(importer.read(ACTIVITY.encode()), importer.Options(actions={"INT": "deposit"}))
    assert any(r.kind == "deposit" and r.amount == 0.42 for r in p["rows"])
    lone = ACTIVITY.replace("2026-02-02,2026-02-02,FXT,,CURRENCY CONVERSION,0,0,,0,\"2,000.00\",USD,Other\n", "")
    p = importer.parse(importer.read(lone.encode()), importer.Options())
    assert any(r.kind == "exchange" and r.status == "error" for r in p["rows"])


def upload(client, h, pid, text, path="import/preview", **options):
    return client.post(f"{P}/{pid}/{path}", files={"file": ("activity.csv", text.encode(), "text/csv")},
                       data={"options": json.dumps(options)}, headers=h)


def test_import_api(client):
    h = admin_headers(client)
    pid = client.post(P, json={"name": "Taxable", "base_currency": "CAD"}, headers=h).json()["id"]
    r = upload(client, h, pid, ACTIVITY)
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["counts"] == {"ok": 6, "duplicate": 0, "skipped": 2, "error": 0} and prev["fileName"] == "activity.csv"

    # Leave the dividend out; the rest goes in, oldest first
    div_line = next(x["line"] for x in prev["rows"] if x["kind"] == "dividend")
    r = upload(client, h, pid, ACTIVITY, path="import", exclude=[div_line])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["imported"] == 5 and d["left"]["excluded"] == 1
    assert {x["ticker"]: x["quantity"] for x in d["holdings"]} == {"AAPL": 5, "RY.TO": 40}
    assert [t["kind"] for t in d["transactions"]][-1] == "deposit"          # ledger lists newest first

    # Again: what's in is a duplicate; only the dividend is left to add
    prev = upload(client, h, pid, ACTIVITY).json()
    assert prev["counts"]["duplicate"] == 5 and prev["counts"]["ok"] == 1
    assert upload(client, h, pid, ACTIVITY, path="import").json()["imported"] == 1

    # All or nothing: selling more than held is refused and nothing is saved
    bad = "Date,Action,Symbol,Quantity,Price,Currency\n2026-04-01,Buy,RY.TO,1,130,CAD\n2026-04-02,Sell,AAPL,50,200,USD\n"
    before = len(client.get(f"{P}/{pid}", headers=h).json()["transactions"])
    r = upload(client, h, pid, bad, path="import")
    assert r.status_code == 422 and "Nothing was imported" in r.json()["detail"] and "AAPL" in r.json()["detail"]
    assert len(client.get(f"{P}/{pid}", headers=h).json()["transactions"]) == before

    # A US-listed symbol recorded in CAD is flagged, not guessed
    odd = "Date,Action,Symbol,Quantity,Price,Currency\n2026-04-01,Buy,SHOP,1,100,CAD\n"
    row = upload(client, h, pid, odd, cad_suffix="").json()["rows"][0]
    assert row["status"] == "error" and "trades in USD" in row["message"]

    paper = client.post(P, json={"name": "P", "base_currency": "CAD", "kind": "paper", "starting_cash": 1000},
                        headers=h).json()["id"]
    assert upload(client, h, paper, ACTIVITY).status_code == 409
    assert upload(client, h, pid, "nothing here").status_code == 422
