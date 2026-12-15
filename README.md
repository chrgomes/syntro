# SYNTRO Capital website

Corporate website for SYNTRO Capital: Angular frontend, FastAPI backend, MySQL database.

```
syntro-app/
├── backend/            FastAPI API (CMS, contact form, admin)
│   ├── app/
│   │   ├── main.py         app, CORS, security headers
│   │   ├── models.py       articles, categories, leaders, inquiries, site settings, admins
│   │   ├── schemas.py      request/response models and server-side validation
│   │   ├── spam.py         timing tokens, honeypot, rate limiting
│   │   ├── mailer.py       new-inquiry and alert email notifications (SMTP)
│   │   ├── security.py     password hashing, JWT admin sessions
│   │   ├── seed.py         categories, settings keys, first admin, optional sample articles
│   │   ├── marketdata/     market data adapter: Yahoo provider, saved daily prices
│   │   ├── predictor/      admin Predictor: engine, model input, run scoring, Performance Lab, backtest
│   │   ├── research/       DuckDB analytics, Parquet export, QuantStats risk and reports, scores, indicators
│   │   ├── portfolio/      portfolio ledger engine (costs, gains, currencies, history), risk, CSV import, dividends and splits, benchmark, journal, tax, accounts and room, rebalancing, income, overview (planning), service
│   │   ├── alerts/         price alert and order rules, the checker and its background scheduler
│   │   └── routers/        public.py, contact.py, admin.py, predictor.py, market.py, portfolio.py, alerts.py, tax.py, journal.py, overview.py
│   ├── migrations/     Alembic migrations (0001 = baseline schema, then one file per change)
│   ├── .env.example    local settings (copy to backend/.env)
│   └── tests/          API, predictor and migration tests
├── frontend/           Angular 20 (standalone components, signals)
│   ├── public/brand/   logo marks (white, black) and icons
│   └── src/app/
│       ├── pages/          the 7 public pages + article detail + 404
│       ├── admin/          sign-in, inquiries, articles, leadership, site settings, market/, portfolios/, predictor/, alerts/
│       ├── shared/         header, footer, animated hero, article cards
│       └── core/           API services, auth, SEO
├── docker-compose.yml  optional: MySQL + API + web (nginx)
└── .env.example        settings for the optional Docker setup
```

## Run on your computer (MySQL, no Docker)

This is the main way to run SYNTRO. Everything stays on your machine: the API listens on
`127.0.0.1` only, and the database is a MySQL server installed directly on your computer.

### 1. Install the tools (once)

| Tool | Windows | macOS |
| --- | --- | --- |
| Python 3.11+ | python.org installer (tick "Add to PATH") | `brew install python@3.12` |
| Node 22 (or 20.19+) | nodejs.org LTS installer | `brew install node@22` |
| MySQL 8 | MySQL Installer → "Server only" | `brew install mysql && brew services start mysql` |

### 2. Create the database (once)

```bash
mysql -u root -p
```

```sql
CREATE DATABASE syntro CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- the API: reads and writes rows, can't change or drop tables
CREATE USER 'syntro'@'localhost' IDENTIFIED BY 'choose-a-strong-password';
GRANT SELECT, INSERT, UPDATE, DELETE ON syntro.* TO 'syntro'@'localhost';
-- migrations and backups only (alembic, mysqldump): may change tables
CREATE USER 'syntro_migrate'@'localhost' IDENTIFIED BY 'choose-another-strong-password';
GRANT ALL PRIVILEGES ON syntro.* TO 'syntro_migrate'@'localhost';
FLUSH PRIVILEGES;
EXIT;
```

**Database users.** The API runs as `syntro`, which can only read and write rows, so a flaw in the API can't
drop or change tables. Alembic uses `syntro_migrate` from `MIGRATION_DATABASE_URL` in `backend/.env`. Set up
before this split? Run the same `CREATE USER 'syntro_migrate'` and `GRANT ALL` lines, then narrow the old user
with `REVOKE ALL PRIVILEGES ON syntro.* FROM 'syntro'@'localhost';` and the `GRANT SELECT, INSERT, UPDATE,
DELETE` line above.

### 3. Set up the backend (once)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env             # Windows (macOS: cp .env.example .env)
```

Edit `backend/.env`: put the two MySQL passwords in `DATABASE_URL` and `MIGRATION_DATABASE_URL`, generate a
`SECRET_KEY`, and set `ADMIN_EMAIL` and `ADMIN_PASSWORD` (12+ characters). `backend/.env` is git-ignored. It
holds the secrets, so on macOS and Linux make it readable by you alone (the API warns at start-up if it isn't):

```bash
chmod 600 .env
```

```bash
alembic upgrade head               # creates the tables
python -m app.seed                 # categories, settings keys and your admin login
```

Add `--samples` to the seed command to load the six sample articles as drafts.

**Already have a SYNTRO database** created before migrations existed? Don't run
`upgrade`; mark it as current instead, once: `alembic stamp 0001`.

### 4. Start it (every time)

Two terminals:

```bash
# terminal 1
cd backend && .venv\Scripts\activate     # macOS: source .venv/bin/activate
uvicorn app.main:app --reload            # API on http://127.0.0.1:8000

# terminal 2
cd frontend
npm install                              # first time only
npm start                                # site on http://localhost:4200
```

Sign in at http://localhost:4200/admin. API docs: http://127.0.0.1:8000/api/docs.

### Signing in safely

- **Two-factor sign-in** (Account, in the admin sidebar): scan the QR code with an authenticator app (Google or
  Microsoft Authenticator, 1Password, Authy…) and enter its code. From then on, sign-in asks for a 6-digit code
  after the password. Each code works once. You get 10 recovery codes, shown once: save them somewhere other
  than the phone. Each signs you in once if the phone is lost; make a new set from Account at any time.
  The app's secret is stored encrypted, with a key derived from `SECRET_KEY` (see "Changing SECRET_KEY" below).
- **Forgot your password?** on the sign-in page emails a link to the admin address (needs SMTP set up). It works
  once, for 30 minutes (`RESET_TTL_MINUTES`), and points at `SITE_URL`. With two-factor on, the reset also asks
  for a code, so the email alone isn't enough. The page gives the same answer whether or not the address exists.
- **Sessions** end on the server, not just in the browser: when you sign out, after 30 minutes without use
  (`IDLE_TIMEOUT_MINUTES`; 0 turns it off), and at the latest after 8 hours (`TOKEN_TTL_MINUTES`). Quote
  refreshes and other timers don't count as use while nobody touches the page. Account lists the browsers
  signed in now: sign one out, or **Sign out everywhere else**. Changing or resetting the password, or turning
  two-factor on, ends every other session too.
- **Wrong passwords**: after 10 in a row (`LOCKOUT_AFTER`) the account locks for 15 minutes (`LOCKOUT_MINUTES`),
  then 30, 60 and so on up to a day; the right password clears the count. A wrong email takes as long to refuse
  as a wrong password, so timing doesn't reveal which addresses exist. Older password hashes are upgraded to
  the current strength (PBKDF2-SHA256, 600,000 rounds) at the next sign-in.
- **Emails** (with SMTP set up) when: a browser not seen before signs in, the account locks, too many wrong
  codes are tried, or the password or two-factor setting changes.
- **Recent activity** on Account: sign-ins (and failed ones), account changes, sessions ended, imports and every
  deletion, kept a year (`AUDIT_KEEP_DAYS`). Addresses are stored only as a keyed hash.
- **Locked out?** On the computer that runs the API (from `backend`, with the virtual environment on):

```bash
python -m app.manage reset-password         # asks for the new password; EMAIL defaults to ADMIN_EMAIL
```

```bash
python -m app.manage disable-2fa            # lost phone and recovery codes
```

```bash
python -m app.manage unlock                 # lift a lock after too many wrong passwords
```

Sign-in attempts and codes are also rate-limited per address (10 tries per 15 minutes); reset emails to 5 an hour.
On a server, nginx limits them again (see "Before going live"), since the API's counts reset when it restarts.

**Two-factor required**: with `APP_ENV=production` (or `REQUIRE_2FA=true`), only Account is open until two-factor
sign-in is on, and it can't be turned off from the admin. Lost the phone and the recovery codes? Use
`python -m app.manage disable-2fa` on the server, sign in, and set it up again.

### Changing SECRET_KEY

`SECRET_KEY` is never used directly: each job (signing sessions, encrypting the two-factor secret, contact-form
tokens, hashing addresses) gets its own key derived from it. To change it without signing out or losing
two-factor, put the old value in `SECRET_KEY_PREVIOUS` and the new one in `SECRET_KEY`, restart the API, then run:

```bash
python -m app.manage reseal                 # re-encrypts the two-factor secret with the new key
```

After `TOKEN_TTL_MINUTES` (old sessions have run out), empty `SECRET_KEY_PREVIOUS` and restart again. In
production the API won't start unless `SECRET_KEY` is at least 32 random characters.

### Changing the database later

Every schema change goes through Alembic, so prediction history is never wiped:

```bash
alembic revision --autogenerate -m "short description"   # after editing models.py
alembic upgrade head
```

Review each generated file before running it. `pytest` checks that migrations and models match.

### Backups

```bash
mysqldump -u syntro_migrate -p --single-transaction --no-tablespaces syntro > syntro-backup.sql
```

### Tests

```bash
cd backend && pytest       # uses a temporary in-memory database; MySQL not needed
```

## Optional: run with Docker

Docker is not required. If you ever want it, the compose file runs MySQL, the API and nginx:

```bash
cp .env.example .env          # fill in SECRET_KEY, MySQL passwords, ADMIN_EMAIL/PASSWORD
docker compose up -d --build
docker compose exec api python -m app.seed --samples    # samples are unpublished drafts
```

Open http://localhost:8080 for the site and http://localhost:8080/admin for the admin area. It runs as production,
so the admin asks you to turn on two-factor sign-in first. This setup creates tables at start-up, so its single
database user keeps full rights on the database; the split into two users above applies to the setup without Docker.

## What is implemented

**Public pages**, matching the sitemap: `/`, `/about`, `/intelligence`, `/investment-approach`,
`/risk-governance`, `/insights`, `/insights/:slug`, `/contact`, and the policies `/privacy-policy`, `/terms`,
`/payment-policy`, `/cookie-policy` and `/data-policy` (linked from the footer on every page, the contact form's
consent box and the disclosures). Intellectual property and third parties are sections of the terms; data security
and the data processing agreement make up the data policy. The old addresses `/intellectual-property`,
`/third-party-disclosure`, `/data-security` and `/data-processing-agreement` redirect to those sections.

- **Policies** live in `pages/legal.component.ts` (one component, the document chosen by route data); update
  that document's date in `UPDATED` there when its text changes. Contact details come from the admin's site settings.
  They describe what the site actually does (no cookies at all, no payments taken, the security measures that are
  built) and should be reviewed by a lawyer before launch. If anything optional is ever saved in visitors' browsers
  (statistics, for example), the cookie page promises a consent prompt first; its table of what is saved lives in
  the same file. The data policy's security section says browsers are told to always use HTTPS: that needs `TRUST_PROXY=true`
  behind nginx in production (see "Before going live").

- Every page sets its own title, description, Open Graph tags and canonical URL. Admin pages are `noindex`.
- Capabilities carry a **Research / Proposed / Implemented** label. Nothing is marked Implemented.
  Change a label in `pages/intelligence.component.ts` (and `home.component.ts`) only once verified.
- The investment process diagram and risk controls are labelled conceptual / planned.
- No performance figures, assets, returns, addresses or phone numbers are hard-coded.
- **Light and dark mode** follow the system setting. A button in the site header (and at the bottom of the
  admin menu) switches mode; the choice is kept in the browser. Switching to the mode the system already shows
  goes back to following the system. `public/theme.js` applies a saved choice before the page paints (it is a
  file, not an inline script, so the CSP's `script-src 'self'` allows it).

**CMS** (admin area, stored in MySQL):

- Insights articles: draft/published, featured, category, author, publication date, SEO title and description.
  Public features: search, category filter (both kept in the URL), featured article, load more, related articles, share links.
- Leadership profiles: hidden until marked Published.
- Site settings: office address, phone, email, regulatory statement, LinkedIn. Empty values show "to be published".

**Contact form**:

- Server-side validation (lengths, single-line fields, business email check, required consent, allowed categories), mirrored in the browser.
- Spam protection: signed timing token (rejects instant or stale submissions), hidden honeypot field, per-IP rate limit.
- Stored in the `inquiries` table with consent time; IPs are stored only as a keyed hash.
- Email notification to `INQUIRY_NOTIFY_TO` after the response is sent (skipped if SMTP isn't configured).
- Admin inquiry management: filter by status, search, detail view, status workflow
  (New, In review, Replied, Closed, Spam), internal notes, delete, CSV export.

**Market dashboard** (`/admin/market`, admin sign-in required):

- A watchlist of the stocks you're watching and assessing, each with an optional note. Adding a ticker checks
  it has prices and saves two years of them; removing it keeps its saved prices and forecasts.
- Live quotes (refreshed every minute while the page is open), today's change, a three-month trend line, the
  latest forecast and how it did, and each stock's track record. Benchmarks across the top
  (`MARKET_BENCHMARKS`, default SPY, QQQ, IWM).
- **Forecast all** runs a next-day forecast for every stock on the watchlist, in the background, with progress
  shown at the top of the page; it takes several seconds a stock. Canadian listings (`.TO`, `.V`) are compared
  with the TSX Composite, the rest with SPY. A stock already forecast from the latest close by the current
  model version is skipped. Running it after each close is the quickest way to build the Performance Lab's
  record. The batch's progress is kept in memory, so it assumes the API runs as one process (as it does
  locally); a restart forgets the progress but never the saved forecasts.
- **Stock pages** (`/admin/market/stock/{ticker}`): select any ticker on the market pages, or type one in the
  box at the top, to see it in full. The page shows:
  - the live quote and returns over 1 day to 1 year;
  - a one-year candlestick chart with the pending forecast's range;
  - the 52-week range, risk numbers, and market value, P/E and dividend yield from Yahoo;
  - the opportunity score, with each factor and the score's history;
  - forecasts and their track record;
  - your note, and which portfolios hold the stock;
  - what the company does, and how its sector peers and sector funds have moved.

  Watch or stop watching from there. A stock with too few saved prices gets two years fetched first.
- **Market overview** (`/admin/market/overview`) shows five indexes (S&P 500, Nasdaq 100, Dow, Russell 2000,
  S&P/TSX 60), the 11 sectors and about 55 large US and Canadian companies, plus the stocks on your watchlist.
  - Sectors: each sector fund's return (the Select Sector SPDRs in the US, iShares S&P/TSX Capped funds in
    Canada), and how many of the overview's stocks in that sector rose.
  - Top gainers and losers, and stocks at or near a 52-week high or low.
  - A sortable table of every stock.
  - Everything can be shown for 1 day, 1 week, 1 or 3 months, year to date or 1 year, for the US, Canada or both.

  The list is fixed in `app/research/universe.py`. Opening the page refreshes prices if the last refresh was
  more than 15 minutes ago (about 75 tickers, a few seconds; the first time fetches two years each). The
  numbers come from saved prices, with the same definitions as Performance and risk.
- **Technical indicators** on that chart, each switched on or off (the choice is kept in the browser): 20-, 50-
  and 200-day moving averages and Bollinger bands (20, 2) on the price, with RSI (14) and MACD (12, 26, 9) in
  panes below. Under the chart, a plain-language reading of each for the latest close, including ATR (14) as a
  typical day's range. Computed in `app/research/indicators.py` (Wilder's smoothing for RSI and ATR) over two
  years of prices, so the 200-day average is ready from the first day shown. Prices refresh on page load; if Yahoo is down, saved prices are used.
- **Performance and risk**, computed with [DuckDB](https://duckdb.org) from saved prices: returns over 1 week,
  1, 3 and 12 months and year to date, volatility, distance from the 52-week high, the worst drop of the past
  year, and a correlation grid showing which stocks move together. DuckDB runs inside the API (no server to
  install); MySQL stays the system of record.
- **Risk numbers** from [QuantStats](https://github.com/ranaroussi/quantstats) (Apache-2.0), over the past year
  of saved prices: Sharpe, Sortino, beta against the first benchmark (SPY), and the share of up days, plus
  growth per year over saved history (up to 5 years, by calendar time). No risk-free rate. A stock needs about
  60 trading days of saved prices before these show, and a year for growth per year.
- **Full report** (on a stock's page) opens a QuantStats tearsheet in a new tab: five years against
  SPY, with drawdowns, monthly returns, rolling Sharpe and beta, and some 50 more statistics. It takes a few
  seconds to build. The page runs no scripts and loads nothing from outside. QuantStats works out CAGR from
  trading days, so its figure can differ a little from the dashboard's growth per year.
- **Opportunity scores** rank the watchlist (and benchmarks) 0–100 from six factors, each on a fixed scale so a
  score means the same thing whatever else is watched: trend (close vs 200-day average), 12-month momentum,
  Sharpe, calm (3-month volatility), resilience (worst drop of the year) and the latest forecast. The forecast
  factor carries no weight until the Performance Lab finds the current model calls direction better than a coin
  flip. Weights are editable (renormalized over the factors with data; at least 3 are needed for a score). The
  day's first score per stock is kept in `score_snapshots`. A research aid for what to look at, not a signal.
- **Export research data** downloads saved prices, forecasts, model versions, the watchlist and score snapshots as Parquet files,
  readable by DuckDB, pandas, Excel Power Query and most data tools. From the command line:
  `python -m app.research.export --out <folder>`. It's a research copy, not a database backup (see Backups).

**Portfolios** (`/admin/portfolios`, admin sign-in required):

- Each portfolio reports in Canadian or US dollars and is either **tracked** (real holdings: enter each buy,
  sell, deposit, withdrawal, dividend, currency exchange and split yourself) or **paper** (practice with pretend cash:
  trades fill at the live price with no fee and can't be edited or removed afterwards).
- Cash is kept in CAD and USD separately. US amounts count in the base currency at that day's USD/CAD close
  (`USDCAD=X`, saved like any other price), so a US stock's cost is fixed in CAD when it's bought, as Canada's
  adjusted cost base is, and its gain includes the currency's move. Costs are averaged; a sale's difference from
  the average cost is realized gain.
- Every entry is checked against the whole ledger: no selling shares not held on that date, and (paper) no
  spending cash that isn't there. A paper buy of a stock in the other currency first converts just enough cash
  at today's rate. An exchange more than 10% from that day's market rate is refused as a likely typo.
- The page shows value, gain on money put in, the day's change, unrealized and realized gains, dividends and
  fees; holdings with weights; currency exposure; a value-over-time chart against net deposits; and the ledger.
  Past values use closes before dividends (Yahoo's dividends taken back out of its adjusted closes; adjusted
  for splits), so a dividend counts once, when the ledger records it. When a dividend or split has happened since
  some of a stock's closes were saved, its saved range is fetched again so every close is on the same basis.
  Only US and Canadian
  listings (`.TO`, `.V`, `.NE`, `.CN`) are supported. Logic: `app/portfolio/engine.py` (no database or network).
- **Risk** (`app/portfolio/risk.py`, no database or network), for what the portfolio holds now:
  - *Value at risk* and *expected shortfall*, at 95% and 99%, by historical simulation over the last year of
    daily returns in the base currency. The 10-day figure is √10 times the 1-day one, a rough rule.
  - *Where the risk comes from*: each holding's share of the portfolio's volatility, with its own volatility
    and beta.
  - *Stress tests* replay five past falls on today's holdings: late 2018, the COVID crash, the 2022 bear
    market, August 2024 and the April 2025 tariff shock. A holding listed since then moves by its beta times
    the market's move, and is marked as estimated. Ten years of prices are fetched the first time.
  - *What if*: markets down 10/20/30% (each holding by its beta), and the US dollar 10% weaker or stronger
    against the Canadian dollar.
  - *Position size*: shares to buy so that a fall to the stop (by default 2 × the 14-day ATR below the entry)
    loses a set share of the portfolio (1% by default), capped at a maximum position (20%). For a paper
    portfolio it is also limited by cash on hand, and can be put straight into the trade form.

- **Limit and stop orders** (paper portfolios). Besides trading at the live price, the trade form places:
  - a *limit* order: buy at or below a price, or sell at or above it;
  - a *stop* order: sell once the price falls to a level (a stop-loss), or buy once it rises to one (a breakout).
  Each is good until cancelled, for today only, or until a date. It's checked once when placed (if the price is
  already met it fills at once) and then by the background checker; a met order fills whole at the live price
  seen then, which can be worse than the order price after a gap. Cash and shares are checked when it fills: a
  fill that fails is marked rejected, with the reason. A sell order can't be for more shares than are held less
  other open sell orders, and an order price more than 5× from the market (or under a fifth of it) is refused as
  a likely typo.

- **Import from a broker CSV** (tracked portfolios). Export your account activity as CSV from the broker's
  website and choose it under the entry form. The columns are matched by their headers (date, action, symbol,
  quantity, price, amount, commission, currency, exchange, description) and each action by keywords (Buy,
  Sell, DIV, CON, FXT, ...); both can be changed in the preview. Interest, fees and tax withheld are skipped
  unless you map them. A currency conversion listed as two rows on the same day becomes one exchange. Canadian
  stocks listed without a suffix get `.TO` (or another suffix you pick), and an exchange column (TSX, TSXV, NEO,
  CSE) sets it too. Rows already in the ledger are marked and left out, so a file can be imported again after
  adding newer activity. Everything is checked with the whole ledger before anything is saved: all or nothing.
  No particular broker's format is assumed: check the preview against your statement.
- **Dividends and splits picked up automatically**. Each portfolio's page checks Yahoo Finance's dividend and
  split records for every stock it has held, and lists under *To review* what the ledger doesn't have yet:
  - a *split* when shares were held the day before it and no split for that stock is recorded within a week;
  - a *dividend* when shares were held the day before its ex-date and no dividend from that stock is recorded
    between 5 days before and 45 days after it (so dividends from an imported CSV aren't suggested twice). The
    amount is the shares held then times the dividend paid then (Yahoo's figures are adjusted for later
    splits, so they're multiplied back by the splits the ledger records after it). US dividends suggest 15%
    withheld (the treaty rate for a Canadian resident), which can be changed per row (0% in an RRSP); the
    amount recorded is net, with the gross and the tax withheld in the note.
  Nothing is added until you tick rows and confirm, all or nothing. The date recorded is the ex-date unless you
  change it to the payment date. Dismissed rows aren't suggested again (they can be brought back). A stock's
  dividends wait while one of its splits is undecided, since the shares held depend on it.
  A *split* is also an entry type of its own (new shares per old share: 4 for a 4-for-1 split, 0.1 for a
  1-for-10 consolidation). It multiplies the shares held and keeps their cost, takes effect before that day's
  trades, and counts in the capital gains report's cost base per share. So enter trades as they happened and
  add the splits since. In a paper portfolio, a split also adjusts open orders for that stock. Logic:
  `app/portfolio/actions.py` (no database or network).
- **Capital gains report** (`/admin/portfolios/tax`): for a calendar year, the sales and dividends of the
  tracked portfolios marked *taxable*, in Canadian dollars. The adjusted cost base is pooled across all
  taxable portfolios, as Canada requires for identical shares, with commissions in the cost and as selling
  costs, and US amounts at each day's USD/CAD close. Superficial losses (bought back within 30 days, in any
  account, and still held 30 days after) are denied in proportion and added to the cost of the shares bought
  back, or lost if they were bought back in a registered account. Registered accounts (any account type but
  *Non-registered*) are left out. Shows net gain, the taxable part (50%), dividends split
  Canadian and foreign, the cost base carried forward, and downloads a CSV. Leaves out currency gains on US
  cash, options, return of capital, and mergers or spin-offs not entered as trades. Dividends count as
  recorded: for US dividends that's net of tax withheld, so add the withholding back (and claim it as a
  foreign tax credit) from the slips. A starting point to check
  against the broker's slips, not tax advice. Logic: `app/portfolio/tax.py` (no database or network).
- **Against a benchmark**: each portfolio's page compares it with an index fund: the S&P/TSX 60 (XIU) for a
  CAD portfolio and the S&P 500 (SPY) for a USD one by default, or another from the list or any US or Canadian
  ticker (the choice is saved per portfolio). In the portfolio's currency, with the benchmark converted at each
  day's USD/CAD close and its dividends reinvested:
  - *time-weighted returns* over 1 and 3 months, the year to date, 1, 3 and 5 years and since the start (and
    yearly from a year on): each day's gain on what was held, chained, so deposits and withdrawals don't count
    as performance, the way funds report;
  - what $10,000 grew to in each, on one chart;
  - *the same money*: every deposit buying the benchmark on its day and every withdrawal selling it, against what
    the portfolio is worth;
  - volatility, worst fall, beta and correlation against it.
  Cash below zero (buys entered without the deposits that paid for them) counts as money put in when spent.
  Logic: `app/portfolio/benchmark.py` (no database or network).
- **Trade journal** (`/admin/portfolios/journal`): a note on any buy or sell, written when trading (the paper
  trade and order forms, and the entry form, have an optional *Journal note*) or later from the ledger: a setup
  tag (your own words, such as "Breakout"), why, a stop and a target (buys; the form shows the risk, reward and
  their ratio), confidence 1-5, and what you learned. A buy's note also keeps what the tools said on its day:
  the close, RSI, trend against the 50- and 200-day averages, the opportunity score and the latest forecast (each
  from the week before, if saved). A limit or stop order's note is saved on the trade when it fills; a stop or
  target the fill price went past is left out, and the note says so.
  The journal groups buys and sells into *trades*: from a buy into a stock not held until it's all sold again.
  For each: the gain and return at average cost, days held, *R* (the gain divided by the risk planned at entry,
  (price - stop) x shares for each buy with a stop) and how it went against its plan, using daily closes: kept
  to the stop (sold within 3 trading days of a close at or below it), held past the stop (with the loss beyond
  the planned risk), reached the target, or sold before either. Statistics over closed trades: win rate, average
  win and loss, average R and total gain in CAD, by setup, by confidence, by plan outcome, and by whether the
  score or forecast favoured the buy. Filter by portfolio, status, setup or stock; download as CSV.
  Logic: `app/portfolio/journal.py` (no database or network).
- **Account types**: each tracked portfolio is a Non-registered, TFSA, RRSP, FHSA, RRIF, LIRA, RESP or other
  registered account (chosen when creating it, and changeable on its page). Only non-registered accounts count
  in the capital gains report, and the type sets the estimated US withholding on dividends (none in an RRSP,
  RRIF or LIRA, which the tax treaty exempts; 15% otherwise).
- **Contribution room** (on the overview): for TFSA, RRSP and FHSA accounts, enter the room the CRA shows and
  the day it applies from; deposits and withdrawals in those accounts since, in CAD at each day's rate, count
  against it. TFSA room grows by each year's limit on January 1 and gets back the previous year's withdrawals
  (a year whose limit isn't in the table assumes the latest one, marked as an estimate); FHSA room is $8,000 a
  year plus up to $8,000 carried forward, within $40,000 for life; RRSP room doesn't grow on its own, so enter
  each new notice of assessment's limit. Shows room left, what went in and out this year, next January 1's
  room, and the monthly tax on any excess (RRSP: beyond the $2,000 allowed). A withdrawal and the same deposit
  into another account of the type within a week count as a transfer. Logic: `app/portfolio/accounts.py`.
- **Target allocation**: on each portfolio's page, set target weights by stock (and for cash) and a band in
  points. Shows each holding's weight against its target, flags drift past the band, and plans the trades back:
  *buy only, from cash* (the cash above its target, plus any new money, shared among the stocks below target)
  or *buy and sell*. Whole shares by default; says how much to convert when buys are in the other currency.
  A paper portfolio can place the trades at the live price (sells first). Holdings without a target are left
  alone. Logic: `app/portfolio/rebalance.py`.
- **Dividend income**: on each portfolio's page and the overview, dividends received by month (from the
  ledger) and expected over the next twelve months, by ex-date: each stock's latest regular dividend on its
  schedule from the market data (monthly, quarterly, twice a year or yearly; specials left out; a stock that
  stopped paying is dropped), on the shares held now. With the next ex-dates, yearly income per holding,
  yield on cost and current yield, and the amount after US withholding by account type.
  Logic: `app/portfolio/income.py`.
- **Overview** (`/admin/portfolios/overview`): every tracked portfolio (and paper ones, if ticked) added up
  in CAD or USD: net worth, gain, today's change and expected dividends; net worth against money put in over
  time (each portfolio converted at each day's rate); value by account type and by portfolio; currency
  exposure; holdings merged across accounts; contribution room; and dividend income for all accounts.
  Logic: `app/portfolio/planning.py`.

**Alerts** (`/admin/alerts`, admin sign-in required):

- Price alerts on any US or Canadian stock: when it rises above a price, falls below one, or moves by a set
  percentage in a day. Once (then it turns off) or every time; a repeating price alert re-arms only after the price
  has gone back across the level, so it doesn't fire on every check. An alert set on the far side of its level
  waits for the next crossing.
- Fired alerts and filled, rejected or expired paper orders become notifications, shown on the Alerts page with an
  unread count in the sidebar, and emailed if SMTP is set up.
- A background checker inside the API (`app/alerts/`) checks open orders and alerts against live quotes every
  `SCHEDULER_INTERVAL_SECONDS` (300 by default, 60 at least) while the API runs. **Check now** runs one at once.
  Settings in `backend/.env`:
  - `SCHEDULER_ENABLED=false` turns the background checks off (Check now still works);
  - `ALERT_EMAIL=false` stops the emails; `ALERT_NOTIFY_TO` sets who gets them (defaults to `INQUIRY_NOTIFY_TO`).
  Run a single API process (as `uvicorn app.main:app` does by default): each process runs its own checker.
  Quotes can be delayed by about 15 minutes, and nothing is checked while the API is stopped.

**Admin Predictor** (`/admin/predictor`, admin sign-in required, never shown on the public site):

- Next-day price forecasts for any ticker, using live daily data from Yahoo Finance (no key) and optional
  news sentiment from Alpha Vantage (`ALPHAVANTAGE_API_KEY`). CSV upload works too.
- Market data goes through one adapter (`app/marketdata/`). Every daily price it fetches is saved in
  `price_bars`, so history builds up and forecasts and real-close checks still work from saved prices when
  Yahoo is down (the sources line says so). `MARKET_DATA_PROVIDER=fake` gives synthetic prices for offline work.
- Every forecast is tested against a "no change" baseline with walk-forward validation, a factor test and an
  untouched holdout, so the page says plainly when there is no edge.
- Candlestick chart with volume and detected patterns (engulfing, morning/evening star, hammer, shooting star,
  doji), live quote, out-of-sample chart, factor and holdout panels.
- **Forecast history** (`/admin/predictor/history`): live and uploaded runs are saved in the `prediction_runs`
  table. "Check real closes" fills in the actual price once the forecast day has passed and scores each run
  (beat naive, direction, inside the 95% range), with a running track record, review status and notes.
- **History is permanent.** Runs can't be deleted, and what a run forecast can't be changed after it is saved;
  only review status, notes, the one-time real close and the archive flag can. Archiving hides a run from the
  default list but keeps it in the track record, so hiding a miss can't improve the numbers.
- **Direction and confidence.** Each run also stores which way it calls the price (up, down or flat) and how
  sure it is of that call, from 50% to 100%. The confidence is read off the forecast's own 95% range, so
  one-day calls usually come out between 50% and 60%.
- **Performance Lab** (`/admin/predictor/lab`): how the saved forecasts did against the real closes, and
  whether that's better than luck. It shows:
  - how often the direction was right, against a coin flip and against always calling "up";
  - how often a forecast was closer than "no change", and the average miss against "no change" (skill);
  - how often the real close landed inside the 95% range;
  - a chart of the running share of direction calls that were right, with its margin of error, against a
    coin flip: while the band still covers 50%, the record can't be told apart from luck;
  - whether stated confidence matches how often the forecasts were right (calibration);
  - breakdowns by stock, model version, headline model, walk-forward verdict and month.
  Each rate shows its 95% margin of error, and the page gives no verdict until 20 forecasts are scored.
  Archived runs count. When the same stock and day was forecast more than once by the same model version,
  only the first run counts, so re-running until a forecast looks right can't help the record. Filter by
  stock, model version and forecast days.
- **Backtest** (`/admin/predictor/backtest`): the forecasts used as a trading rule over the last 1 to 7 years.
  Each day the model forecasts the next day from earlier data only (retrained weekly, monthly or quarterly on
  everything before); the rule holds the stock when the forecast is above a threshold and cash otherwise
  (optionally short below minus it), paying a cost per trade. It's compared with holding the stock (total return,
  return a year, worst fall, volatility, Sharpe, year by year, and a chart of $10,000), and tested against luck:
  the same days in the market shuffled 1,000 times. Every feature group is used, since the live factor test looks
  at the whole history, and news sentiment is left out. It also shows the stock's saved live forecasts as one-day
  trades. Runs in the background (gradient boosting takes a minute or more); results aren't saved.
  Logic: `app/predictor/backtest.py` (no database or network).
- **Model versions.** Each run records the model version that made it (`model_versions`), and the history
  page filters and scores by version. To change the model, edit it and bump `version` in
  `app/predictor/adapter.py`: if its settings change without a bump, saving a run fails with a message
  saying so. Code changes the settings don't capture (a new feature, say) need a bump too.
- It's a research tool, not investment advice, and it places no trades. `yfinance` is an unofficial Yahoo
  client: keep it updated (`pip install -U yfinance`) and don't rely on it for production trading.

### Calendar, screener, weekly digest and the pre-trade check

- **Earnings and dividends** (`/admin/portfolios/calendar`): the next 30 days to 6 months of earnings reports
  (with the EPS estimate) and ex-dividend dates for every held and watched stock, by day, with what the dividend
  comes to on the shares held. Announced dates come from Yahoo; dates marked *expected* follow the stock's usual
  dividend pattern. Optional reminders, from the day before up to 14 days ahead (watchlist stocks too, if you
  choose), arrive as notifications under Alerts, once per date, and are emailed with the alerts.
- **Screener** (`/admin/market/screener`): every stock and fund the app follows (the market overview's names, the
  watchlist and the holdings), with returns, distance from the 52-week high, volatility, worst fall, RSI, the
  200-day average, the opportunity score and the latest forecast. Filter by any of these, by sector, listing and
  held or watched; sort by a column; start from a ready-made screen (strong score, pullback in an uptrend, oversold,
  momentum leaders, calm) and save your own by name. Watch adds a stock to the watchlist.
- **Weekly digest** (`/admin/alerts/digest`): one email on the day and hour you choose (the server's clock): the
  week's change for each portfolio, the biggest movers among the holdings, score changes of 10 points or more,
  the week's alerts and orders, trades closed in the last 30 days without a lesson and open trades without a stop,
  the coming week's earnings and ex-dividend dates, contribution room exceeded, and expected dividends. Sent by
  the background checker, once that day; previewed and sent on demand from the page. Needs SMTP set up; goes to the
  addresses entered there, else `ALERT_NOTIFY_TO`.
- **Check this trade first**: under the paper trade form and the tracked buy/sell form, the portfolio before and
  after the trade (at your price, the latest close, or for paper the live price): value, cash, largest holding,
  top 5, volatility, beta and 1-day value at risk, weights and sectors; then what's worth a second look: a holding
  above 20% or a sector above 40%, cash going negative, more volatility, drift from the target allocation, the
  gain or loss a sale realizes (and the superficial-loss rule in taxable accounts), earnings or an ex-dividend
  date within 14 days, overbought RSI, a downtrend, a weak score or a forecast calling it down. Nothing is saved.

## Possible next steps (not started)

Notes for later, not plans. Nothing here is built.

### Adapting it for a hedge fund

What carries over: portfolios with a full ledger and cash in several currencies, risk numbers (volatility,
value at risk, stress tests, benchmark comparison), target allocation and rebalancing, the trade journal, the
what-if check, the capital gains report, research pages, the public site with its inquiry form and policies,
two-factor sign-in, server-side sessions and the audit log.

What a fund would need on top:

- **Several users with roles** (managers, operations, compliance, investors), replacing the single admin login.
  Everything below depends on this, so it comes first.
- **Fund accounting**: a unit price (net asset value) for each class of units; subscriptions and redemptions;
  management and performance fees with a high-water mark; reconciling the books with the broker's and
  custodian's statements.
- **An investor portal**: statements, capital account balances and documents for each investor.
- **Compliance**: in Canada, registration as an investment fund manager, identity and anti-money-laundering
  checks on investors, and the required financial reporting. Have a lawyer scope this before building any of it.
- **Licensed market data**: prices now come from Yahoo through an unofficial library, fine for personal use but
  not for running a fund.

Fund accounting and the investor portal are each a large project.

### A mobile app

The admin pages already fit a phone screen, and the API's sign-in (bearer tokens, server-side sessions) works
for an app as it is.

| Option | What you get | Effort |
|---|---|---|
| Installable web app (PWA) | Installs from the browser to the home screen, opens full-screen, push notifications for price alerts, iPhone and Android | Small: Angular has it built in (`ng add @angular/pwa`); the site isn't set up for it yet |
| The same app wrapped for the App Store and Google Play (Capacitor) | A store app from the same Angular code, plus Face ID or fingerprint unlock and native notifications | Medium: Apple and Google developer accounts and their app reviews |
| A separate native app | The most polished feel | Large: a second codebase to build and maintain |

Start with the installable web app; wrapping it for the stores can come later without throwing anything away.

## Before going live

- Set `APP_ENV=production` and a strong `SECRET_KEY` (32+ random characters; the API refuses to start
  otherwise). Production also requires two-factor sign-in (`REQUIRE_2FA`) and doesn't create tables at start-up.
- Serve it over HTTPS with nginx: `deploy/nginx/syntro.conf` (steps at its top) redirects http to https, allows
  TLS 1.2 and 1.3 only, sends the security headers and HSTS on every page, and rate-limits sign-in, password
  reset and the contact form. Run the API on the same server (`uvicorn app.main:app --host 127.0.0.1 --port 8000`)
  with `TRUST_PROXY=true`, so it sees the real address. Then check the result at ssllabs.com/ssltest.
- Use the two database users from "Create the database": the API's can't change tables.
- Replace or delete the sample articles (marked "Sample" in the admin list).
- Add real corporate details in Site settings only once confirmed.
- Publish a privacy policy page and link it from the contact consent text.
- Have legal and regulatory disclosures reviewed by counsel.
- The API's rate limiter is in-memory (nginx's limits back it up): with more than one API instance, move it to Redis.
- Manage tables with Alembic (`alembic upgrade head`); `AUTO_CREATE_TABLES` is off in production.

## API overview

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/settings` | Public corporate details |
| GET | `/api/categories` | Insight categories |
| GET | `/api/articles?q=&category=&page=` | Published articles |
| GET | `/api/articles/{slug}` | Article with related articles |
| GET | `/api/leaders` | Published leadership profiles |
| GET | `/api/contact/token` | Form timing token |
| POST | `/api/contact` | Submit an inquiry |
| POST | `/api/admin/login` | Admin sign-in: a session (JWT), or with two-factor on `{mfa_required, mfa_token}` |
| POST | `/api/admin/login/2fa` | The second step: `{mfa_token, code}` (app code or recovery code) |
| POST | `/api/admin/logout` | Ends this session on the server |
| POST | `/api/admin/password/forgot` | Email a reset link `{email}` (same answer either way) |
| GET, POST | `/api/admin/password/reset` | Check a reset link `?token=`; set the new password `{token, password, code?}` |
| GET | `/api/admin/account` | Two-factor on or off, recovery codes left, email set up |
| POST | `/api/admin/account/password`, `/api/admin/account/sign-out-everywhere` | Change the password; end other sessions (both return a new session) |
| POST | `/api/admin/account/2fa/setup`, `.../enable`, `.../disable`, `.../recovery-codes` | Two-factor: QR code and secret; turn on (returns recovery codes); turn off; new recovery codes |
| GET, DELETE | `/api/admin/account/sessions`, `.../sessions/{id}` | The browsers signed in now; sign one out |
| GET | `/api/admin/account/activity?before=&limit=` | The audit log, newest first |
| GET/PATCH/DELETE | `/api/admin/inquiries[/{id}]` | Inquiry management |
| GET | `/api/admin/inquiries/export.csv` | CSV export |
| CRUD | `/api/admin/articles`, `/api/admin/leaders` | CMS |
| GET/PUT | `/api/admin/settings` | Site settings |
| GET | `/api/admin/predictor/live/{ticker}?market=&period=` | Live forecast (saved as a run) |
| POST | `/api/admin/predictor/upload` | Forecast from uploaded CSVs (saved) |
| GET | `/api/admin/predictor/demo`, `/quote/{ticker}`, `/status` | Demo, live quote, enabled sources |
| GET/PATCH | `/api/admin/predictor/runs[/{id}]?archived=&model_version_id=` | Forecast history, review, notes, archive |
| GET | `/api/admin/predictor/model-versions` | Model versions with their track records |
| POST | `/api/admin/predictor/runs/check` | Score due runs against real closes |
| POST/GET | `/api/admin/predictor/batch` | Forecast every watched stock in the background / its progress |
| GET | `/api/admin/predictor/lab?ticker=&model_version_id=&since=&until=` | Performance Lab report |
| POST, GET | `/api/admin/predictor/backtest` | Start a backtest in the background; its progress and result |
| GET/POST/PATCH/DELETE | `/api/admin/market/watchlist[/{id}]` | Market dashboard watchlist |
| POST | `/api/admin/market/refresh` | Fetch and save recent prices for the watchlist and benchmarks |
| GET | `/api/admin/market/quotes?tickers=`, `/history/{ticker}?period=` | Live quotes, chart prices |
| GET | `/api/admin/market/indicators/{ticker}?period=1y` | Daily bars with SMA, Bollinger, RSI, MACD and ATR, plus a reading of each |
| GET | `/api/admin/market/analytics` | Returns, volatility, drawdowns, correlations (DuckDB); Sharpe, Sortino, beta, win rate, CAGR (QuantStats) |
| GET | `/api/admin/market/scores` | Opportunity scores; saves the day's first snapshot per stock |
| PUT | `/api/admin/market/scores/weights` | Change the factor weights (0–100 each), returns the new scores |
| GET, POST | `/api/admin/portfolios` | List with headline numbers; create (paper needs `starting_cash`) |
| GET, PATCH, DELETE | `/api/admin/portfolios/{id}` | Holdings, gains, history and ledger; rename, account type, benchmark; delete |
| POST | `/api/admin/portfolios/{id}/transactions` | Add a ledger entry (checked against the whole ledger) |
| DELETE | `/api/admin/portfolios/{id}/transactions/{tid}` | Remove an entry (tracked only, and only if later entries still hold) |
| POST | `/api/admin/portfolios/{id}/trade` | Paper buy or sell at the live price |
| POST | `/api/admin/portfolios/{id}/refresh` | Fetch recent prices for its stocks and USD/CAD |
| GET | `/api/admin/portfolios/{id}/risk` | Value at risk, risk contributions, stress tests and what-ifs |
| GET | `/api/admin/portfolios/{id}/size?ticker=&risk_pct=&max_pct=&atr_mult=&entry=&stop=` | Position size for a stop |
| POST, DELETE | `/api/admin/portfolios/{id}/orders[/{oid}]` | Paper limit or stop order; cancel an open one |
| POST | `/api/admin/portfolios/{id}/import/preview`, `/api/admin/portfolios/{id}/import` | Broker CSV: preview the entries; save them (tracked) |
| GET | `/api/admin/portfolios/{id}/actions` | Dividends and splits from the market data that the ledger doesn't have yet |
| POST | `/api/admin/portfolios/{id}/actions/apply`, `.../dismiss`, `.../restore` | Add chosen ones (all or nothing); hide chosen ones; bring back dismissed ones |
| GET | `/api/admin/portfolios/{id}/benchmark?ticker=` | Time-weighted returns against a benchmark (saved with `PATCH /api/admin/portfolios/{id}` `{"benchmark": ...}`) |
| PUT, DELETE | `/api/admin/portfolios/{id}/transactions/{tid}/journal` | Add or change a buy's or sell's journal note; remove it |
| GET | `/api/admin/journal?portfolio_id=`, `/api/admin/journal/export.csv` | Trades with notes, results and statistics; as CSV |
| GET, PUT | `/api/admin/portfolios/{id}/targets` | Target weights (stocks and cash) and the drift band; replace them |
| GET | `/api/admin/portfolios/{id}/rebalance?mode=cash\|full&new_cash=&whole=` | Drift from the targets and the trades back |
| GET | `/api/admin/portfolios/{id}/income` | Dividends received by month and expected over the next year |
| GET | `/api/admin/overview?currency=CAD&include_paper=false` | Every portfolio added up: value, history, accounts, holdings, income, room |
| GET, PUT, DELETE | `/api/admin/contribution-room[/{tfsa\|rrsp\|fhsa}]` | Contribution room by account type; set the CRA's figure; forget it |
| POST | `/api/admin/portfolios/{id}/what-if` | The portfolio before and after a trade `{side, ticker, quantity, price?, fee?}`, and checks; saves nothing |
| GET | `/api/admin/calendar?days=60` | Earnings and ex-dividend dates for held and watched stocks |
| GET, PUT | `/api/admin/calendar/settings` | Calendar reminder settings |
| GET | `/api/admin/market/screener` | Every followed stock with returns, risk, technicals, score; presets and saved screens |
| POST, DELETE | `/api/admin/market/screener/saved[/{id}]` | Save a screen by name (same name replaces it); delete one |
| GET, PUT | `/api/admin/digest/settings` | Weekly digest: on or off, day, hour, recipients |
| GET, POST | `/api/admin/digest/preview`, `/api/admin/digest/send` | The digest as HTML; send it now |
| GET | `/api/admin/tax-report?year=`, `/api/admin/tax-report/export.csv?year=` | Capital gains report for the taxable portfolios; as CSV |
| GET, POST, PATCH, DELETE | `/api/admin/alerts[/{id}]` | Price alerts |
| POST, GET | `/api/admin/alerts/check`, `/api/admin/alerts/status` | Check orders and alerts now; the background checker's state |
| GET, POST | `/api/admin/notifications`, `/api/admin/notifications/read` | Notifications with the unread count; mark read |
| GET, POST | `/api/admin/market/overview`, `/api/admin/market/overview/refresh` | Market overview: indexes, sectors, every stock |
| GET | `/api/admin/market/stock/{ticker}`, `/stock/{ticker}/profile` | One stock's page; company details |
| GET | `/api/admin/market/export.zip` | Research data as Parquet files (DuckDB) |
| GET | `/api/admin/market/report/{ticker}` | Full QuantStats report vs SPY (HTML) |
