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
│   │   ├── mailer.py       new-inquiry email notifications (SMTP)
│   │   ├── security.py     password hashing, JWT admin sessions
│   │   ├── seed.py         tables, categories, first admin, optional sample articles
│   │   ├── predictor/      admin Predictor: engine, market data, run scoring
│   │   └── routers/        public.py, contact.py, admin.py, predictor.py
│   └── tests/test_api.py
├── frontend/           Angular 19 (standalone components, signals)
│   └── src/app/
│       ├── pages/          the 7 public pages + article detail + 404
│       ├── admin/          sign-in, inquiries, articles, leadership, site settings, predictor/
│       ├── shared/         header, footer, animated hero, article cards
│       └── core/           API services, auth, SEO
├── docker-compose.yml  MySQL + API + web (nginx)
└── .env.example
```

## Run with Docker

```bash
cp .env.example .env          # fill in SECRET_KEY, MySQL passwords, ADMIN_EMAIL/PASSWORD
docker compose up -d --build
docker compose exec api python -m app.seed --samples    # samples are unpublished drafts
```

Open http://localhost:8080 for the site and http://localhost:8080/admin for the admin area.

## Run locally for development

Backend (Python 3.11+):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export ADMIN_EMAIL=you@yourcompany.com ADMIN_PASSWORD='a-long-password'
python -m app.seed --samples --publish      # SQLite file by default; publish samples for a demo
uvicorn app.main:app --reload               # API docs at http://localhost:8000/api/docs
pytest                                      # API tests
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm start          # http://localhost:4200, /api is proxied to :8000
```

## What is implemented

**Public pages**, matching the sitemap: `/`, `/about`, `/intelligence`, `/investment-approach`,
`/risk-governance`, `/insights`, `/insights/:slug`, `/contact`.

- Every page sets its own title, description, Open Graph tags and canonical URL. Admin pages are `noindex`.
- Capabilities carry a **Research / Proposed / Implemented** label. Nothing is marked Implemented.
  Change a label in `pages/intelligence.component.ts` (and `home.component.ts`) only once verified.
- The investment process diagram and risk controls are labelled conceptual / planned.
- No performance figures, assets, returns, addresses or phone numbers are hard-coded.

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

**Admin Predictor** (`/admin/predictor`, admin sign-in required, never shown on the public site):

- Next-day price forecasts for any ticker, using live daily data from Yahoo Finance (no key) and optional
  news sentiment from Alpha Vantage (`ALPHAVANTAGE_API_KEY`). CSV upload works too.
- Every forecast is tested against a "no change" baseline with walk-forward validation, a factor test and an
  untouched holdout, so the page says plainly when there is no edge.
- Candlestick chart with volume and detected patterns (engulfing, morning/evening star, hammer, shooting star,
  doji), live quote, out-of-sample chart, factor and holdout panels.
- **Forecast history** (`/admin/predictor/history`): live and uploaded runs are saved in the `prediction_runs`
  table. "Check real closes" fills in the actual price once the forecast day has passed and scores each run
  (beat naive, direction, inside the 95% range), with a running track record, review status and notes.
- It's a research tool, not investment advice, and it places no trades. `yfinance` is an unofficial Yahoo
  client: keep it updated (`pip install -U yfinance`) and don't rely on it for production trading.

## Before going live

- Set `APP_ENV=production` and a strong `SECRET_KEY`; serve over HTTPS.
- Replace or delete the sample articles (marked "Sample" in the admin list).
- Add real corporate details in Site settings only once confirmed.
- Publish a privacy policy page and link it from the contact consent text.
- Have legal and regulatory disclosures reviewed by counsel.
- The rate limiter is in-memory: with more than one API instance, move it to Redis.
- `AUTO_CREATE_TABLES` creates tables on start-up. For schema changes later, add Alembic migrations.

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
| POST | `/api/admin/login` | Admin sign-in (JWT) |
| GET/PATCH/DELETE | `/api/admin/inquiries[/{id}]` | Inquiry management |
| GET | `/api/admin/inquiries/export.csv` | CSV export |
| CRUD | `/api/admin/articles`, `/api/admin/leaders` | CMS |
| GET/PUT | `/api/admin/settings` | Site settings |
| GET | `/api/admin/predictor/live/{ticker}?market=&period=` | Live forecast (saved as a run) |
| POST | `/api/admin/predictor/upload` | Forecast from uploaded CSVs (saved) |
| GET | `/api/admin/predictor/demo`, `/quote/{ticker}`, `/status` | Demo, live quote, enabled sources |
| GET/PATCH/DELETE | `/api/admin/predictor/runs[/{id}]` | Forecast history, review, notes |
| POST | `/api/admin/predictor/runs/check` | Score due runs against real closes |
