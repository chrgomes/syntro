from datetime import date, datetime, timezone

from sqlalchemy import (JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint,
                        event, inspect, true)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AdminUser(Base):
    __tablename__ = "admin_users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # Two-factor: the authenticator secret (encrypted), one being set up, the last code's time step (no
    # replay), and recovery code hashes. session_version: bumped to sign out every session.
    totp_secret: Mapped[str | None] = mapped_column(String(255), nullable=True)
    totp_pending: Mapped[str | None] = mapped_column(String(255), nullable=True)
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recovery_codes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    session_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Wrong passwords in a row, and how many locks in a row (each lasts twice as long as the one before)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    lockouts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AdminSession(Base):
    """One signed-in browser. Ends on sign-out, after IDLE_TIMEOUT_MINUTES unused, or at expires_at."""
    __tablename__ = "admin_sessions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)          # random; named in the signed token
    user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)   # signed_out, idle, ended_elsewhere, ...
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    ip_hash: Mapped[str] = mapped_column(String(64), default="")
    device_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class AuditEvent(Base):
    """Who did what to the account and its data, and from where (IP kept only as a keyed hash)."""
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[str] = mapped_column(String(500), default="")
    ip_hash: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    session_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class PasswordReset(Base):
    """A password reset link: only the token's hash is kept; single use, short-lived."""
    __tablename__ = "password_resets"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    excerpt: Mapped[str] = mapped_column(String(400))
    body: Mapped[str] = mapped_column(Text)  # plain text; blank lines separate paragraphs
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    author_name: Mapped[str] = mapped_column(String(120))
    author_role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    featured: Mapped[bool] = mapped_column(Boolean, default=False)
    published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    seo_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    seo_description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)

    category: Mapped[Category] = relationship(lazy="joined")


class Leader(Base):
    """Leadership profiles: hidden from the public site until `published` is set."""
    __tablename__ = "leaders"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(120))
    bio: Mapped[str] = mapped_column(Text, default="")
    photo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Inquiry(Base):
    __tablename__ = "inquiries"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    organization: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254), index=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    subject: Mapped[str] = mapped_column(String(120))
    message: Mapped[str] = mapped_column(Text)
    consent_at: Mapped[datetime] = mapped_column(DateTime)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class ModelVersion(Base):
    """
    One version of a forecasting model (see app/predictor/adapter.py). Every saved forecast
    points at the version that made it. `settings` and its `fingerprint` record what the
    version was, so a change without a version bump is caught.
    """
    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_model_versions_name_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    version: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text, default="")
    settings: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PermanentRecordError(RuntimeError):
    """Raised on an attempt to delete a saved forecast or change what it predicted."""


class PredictionRun(Base):
    """
    One run of the admin Predictor (live ticker or uploaded CSV). Admin-only research data:
    never exposed by the public API. `result` holds the full payload the dashboard renders.

    A permanent record: runs can't be deleted (archive them instead), and once saved only
    the review fields, the archive flag and a one-time real close can change. See the guard
    below; it applies to ORM changes, which is everything the app does.
    """
    __tablename__ = "prediction_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("admin_users.id", ondelete="SET NULL"), nullable=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("model_versions.id", name="fk_prediction_runs_model_version_id"), index=True)
    source: Mapped[str] = mapped_column(String(10))                     # live | upload
    ticker: Mapped[str | None] = mapped_column(String(15), nullable=True, index=True)
    market: Mapped[str | None] = mapped_column(String(15), nullable=True)
    label: Mapped[str] = mapped_column(String(200))                     # ticker or file name
    last_date: Mapped[date] = mapped_column(Date)
    next_date: Mapped[date] = mapped_column(Date, index=True)
    last_close: Mapped[float] = mapped_column(Float)
    model: Mapped[str] = mapped_column(String(40))                      # headline model within the version
    forecast_price: Mapped[float] = mapped_column(Float)
    forecast_low: Mapped[float] = mapped_column(Float)
    forecast_high: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(5))                   # up | down | flat
    confidence: Mapped[float] = mapped_column(Float)                    # chance the direction is right
    verdict: Mapped[str] = mapped_column(String(10))                    # good | warn | bad
    holdout_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    review_status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    actual_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    result: Mapped[dict] = mapped_column(JSON)

    model_version: Mapped[ModelVersion] = relationship(lazy="joined")


RUN_EDITABLE_FIELDS = frozenset({"review_status", "notes", "actual_close", "actual_checked_at", "archived_at"})


@event.listens_for(PredictionRun, "before_update")
def _keep_forecast_fixed(_mapper, _conn, run: PredictionRun) -> None:
    state = inspect(run)
    changed = [a.key for a in state.mapper.column_attrs
               if a.key not in RUN_EDITABLE_FIELDS and state.attrs[a.key].history.has_changes()]
    if changed:
        raise PermanentRecordError(f"Run #{run.id} is a permanent record; can't change {', '.join(changed)}.")
    before = state.attrs.actual_close.history.deleted
    if before and before[0] is not None:
        raise PermanentRecordError(f"Run #{run.id} already has its real close; it can't be replaced.")


@event.listens_for(PredictionRun, "before_delete")
def _never_delete(_mapper, _conn, run: PredictionRun) -> None:
    raise PermanentRecordError(f"Run #{run.id} is a permanent record; archive it instead of deleting it.")


class PriceBar(Base):
    """
    One day of prices for one ticker, saved whenever a provider returns history, so price
    data builds up over time and the app keeps working when the provider is down.
    Prices are split- and dividend-adjusted; a later fetch overwrites a day with the
    provider's latest adjusted values.
    """
    __tablename__ = "price_bars"
    __table_args__ = (UniqueConstraint("ticker", "day", name="uq_price_bars_ticker_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(15))
    day: Mapped[date] = mapped_column(Date)
    open: Mapped[float | None] = mapped_column(Float, nullable=True)
    high: Mapped[float | None] = mapped_column(Float, nullable=True)
    low: Mapped[float | None] = mapped_column(Float, nullable=True)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(20))                     # provider name, e.g. yahoo
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class WatchlistItem(Base):
    """A stock the admin is watching and assessing, shown on the market dashboard."""
    __tablename__ = "watchlist_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(15), unique=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    added_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ScoreSettings(Base):
    """The opportunity-score weights the admin chose (one row). See app/research/scoring.py."""
    __tablename__ = "score_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    weights: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class ScoreSnapshot(Base):
    """
    A stock's opportunity score as first computed on a day, with the factor scores and weights
    behind it. Permanent, like forecasts: later scores that day don't replace it, so the record
    can be checked against what happened next.
    """
    __tablename__ = "score_snapshots"
    __table_args__ = (UniqueConstraint("ticker", "day", name="uq_score_snapshots_ticker_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(15), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)        # last saved close the score used
    score: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    factors: Mapped[dict] = mapped_column(JSON)
    weights: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Portfolio(Base):
    """
    A portfolio valued in CAD or USD. "tracked" holds real positions entered by hand; "paper" is
    simulated trading at live prices, whose trades are permanent (no edits or deletes).
    """
    __tablename__ = "portfolios"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    base_currency: Mapped[str] = mapped_column(String(3))           # CAD | USD
    kind: Mapped[str] = mapped_column(String(8), default="tracked")  # tracked | paper
    note: Mapped[str] = mapped_column(String(300), default="")
    # Tracked: the account type (portfolio.accounts.TYPES), and whether its sales count for capital
    # gains, which follows from the type (only "taxable", a non-registered account, does)
    account_type: Mapped[str] = mapped_column(String(10), default="taxable", server_default="taxable")
    taxable: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    rebalance_band: Mapped[float] = mapped_column(Float, default=0.05, server_default="0.05")  # drift flagged past this
    benchmark: Mapped[str | None] = mapped_column(String(15), nullable=True)   # none: by base currency
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    transactions: Mapped[list["PortfolioTransaction"]] = relationship(
        back_populates="portfolio", cascade="all, delete-orphan",
        order_by="(PortfolioTransaction.day, PortfolioTransaction.id)")
    dismissed_actions: Mapped[list["DismissedAction"]] = relationship(cascade="all, delete-orphan")
    targets: Mapped[list["PortfolioTarget"]] = relationship(cascade="all, delete-orphan", order_by="PortfolioTarget.ticker")


class PortfolioTarget(Base):
    """A target weight in a portfolio, of the whole (holdings plus cash): a stock, or "CASH"."""
    __tablename__ = "portfolio_targets"
    __table_args__ = (UniqueConstraint("portfolio_id", "ticker", name="uq_portfolio_target"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    ticker: Mapped[str] = mapped_column(String(15))
    weight: Mapped[float] = mapped_column(Float)


class ContributionRoom(Base):
    """
    Contribution room for an account type (tfsa, rrsp, fhsa) as the CRA gave it: the amount
    available from a day, and (FHSA) what was contributed over a lifetime before it. The deposits
    and withdrawals of that type's tracked portfolios since are counted against it.
    """
    __tablename__ = "contribution_room"
    account_type: Mapped[str] = mapped_column(String(10), primary_key=True)
    amount: Mapped[float] = mapped_column(Float)
    as_of: Mapped[date] = mapped_column(Date)
    lifetime: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class PortfolioTransaction(Base):
    """
    One ledger entry. buy/sell: ticker, quantity, price (per share, in the listing's currency) and
    fee. deposit/withdraw/dividend: amount. split: ticker, quantity (new shares per old share).
    Every entry but a split moves cash in its currency (CAD or USD).
    """
    __tablename__ = "portfolio_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))                     # buy | sell | deposit | withdraw | dividend | exchange | split
    day: Mapped[date] = mapped_column(Date)
    ticker: Mapped[str | None] = mapped_column(String(15), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    fee: Mapped[float] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(3))
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    portfolio: Mapped[Portfolio] = relationship(back_populates="transactions")
    journal: Mapped["TradeNote | None"] = relationship(back_populates="transaction", cascade="all, delete-orphan",
                                                        uselist=False, lazy="selectin")


class TradeNote(Base):
    """
    The trade journal's note on one buy or sell: why it was made, the plan (stop and target, per
    share in the listing's currency, in the shares of the time), confidence 1-5, and afterwards what
    was learned. `snapshot` holds what the tools said on the trade's day: the opportunity score, the
    latest forecast, RSI and trend.
    """
    __tablename__ = "trade_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_transactions.id", ondelete="CASCADE"), unique=True)
    setup: Mapped[str] = mapped_column(String(40), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    stop: Mapped[float | None] = mapped_column(Float, nullable=True)
    target: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lesson: Mapped[str] = mapped_column(Text, default="")
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    transaction: Mapped[PortfolioTransaction] = relationship(back_populates="journal")


class DismissedAction(Base):
    """A dividend or split from the market data that the admin chose not to add to a portfolio."""
    __tablename__ = "dismissed_actions"
    __table_args__ = (UniqueConstraint("portfolio_id", "ticker", "kind", "day", name="uq_dismissed_action"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    ticker: Mapped[str] = mapped_column(String(15))
    kind: Mapped[str] = mapped_column(String(8))                     # dividend | split
    day: Mapped[date] = mapped_column(Date)                          # ex-date
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PaperOrder(Base):
    """
    A limit or stop order in a paper portfolio, waiting for its price. The background checker
    fills it at the live price once the condition is met (limit buy: at or below the price; limit
    sell: at or above; stop buy: at or above; stop sell: at or below), saving an ordinary trade.
    """
    __tablename__ = "paper_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String(4))                     # buy | sell
    type: Mapped[str] = mapped_column(String(5))                     # limit | stop
    ticker: Mapped[str] = mapped_column(String(15))
    quantity: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)                      # limit or stop price, listing currency
    status: Mapped[str] = mapped_column(String(9), default="open", index=True)  # open | filled | cancelled | expired | rejected
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)       # last day it can fill; none: until cancelled
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    transaction_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str] = mapped_column(String(300), default="")   # why it was rejected
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    journal: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # trade note to save when it fills


class PriceAlert(Base):
    """
    A price alert on a ticker: above or below a price, or a day's move of at least a percentage.
    "above"/"below" fire when the price crosses the level, then re-arm once it's back on the other
    side (or switch off, for one-time alerts); "move" fires at most once a day.
    """
    __tablename__ = "price_alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(15), index=True)
    kind: Mapped[str] = mapped_column(String(5))                     # above | below | move
    threshold: Mapped[float] = mapped_column(Float)                  # a price, or a percentage for move
    repeat: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    armed: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    triggered_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    times_triggered: Mapped[int] = mapped_column(Integer, default=0)
    last_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Notification(Base):
    """Something the admin should see: an alert fired, or an order filled, expired or was rejected."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(12))                    # alert | order
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(600), default="")
    link: Mapped[str] = mapped_column(String(200), default="")       # admin route to open
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)


class SiteSetting(Base):
    """Key/value corporate details. Empty values render as 'to be published'."""
    __tablename__ = "site_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)


PUBLIC_SETTING_KEYS = (
    "office_address",
    "phone",
    "contact_email",
    "registration_status",
    "linkedin_url",
)


class Preference(Base):
    """An admin preference stored as JSON by key: the weekly digest's and the calendar reminders' settings."""
    __tablename__ = "preferences"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class SavedScreen(Base):
    """A stock screen the admin saved: its filters and sort, as the screener page sends them."""
    __tablename__ = "saved_screens"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    filters: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
