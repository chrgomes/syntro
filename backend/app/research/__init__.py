"""
Research tools built on DuckDB (an in-process analytics database: no server).

  stats.py    returns, volatility, drawdowns and correlations over saved prices
  export.py   saved prices, forecasts, model versions and watchlist as Parquet files

Both read the app database through SQLAlchemy; MySQL stays the system of record.
"""
