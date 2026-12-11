"""
Paper limit and stop orders, price alerts, and the background checker that watches both.

  rules.py      when an order or alert triggers (pure functions)
  checker.py    one check: live quotes for every open order and active alert; fills, fires,
                expires; records notifications and emails them
  scheduler.py  runs a check every SCHEDULER_INTERVAL_SECONDS on a thread inside the API
"""
