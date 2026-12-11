"""
Stock price predictor for the SYNTRO admin area (research tool, not investment advice).

  engine.py       features, candlestick patterns, models, walk-forward + holdout tests, forecast
  market_data.py  builds model input from app.marketdata (prices, earnings) and optional Alpha Vantage sentiment
  service.py      turns results into stored runs and scores past forecasts

Everything here is reachable only through /api/admin/predictor (admin sign-in required).
"""
