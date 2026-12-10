"""Create tables and starter data.

    python -m app.seed                     # tables, categories, settings keys, admin user
    python -m app.seed --samples           # + sample articles as unpublished drafts
    python -m app.seed --samples --publish # + sample articles published (demo only)
"""
import argparse
from datetime import datetime

from sqlalchemy import select

from .config import settings
from .db import Base, SessionLocal, engine
from .models import PUBLIC_SETTING_KEYS, AdminUser, Article, Category, SiteSetting
from .security import hash_password

CATEGORIES = [
    ("Market Insights", "market-insights"),
    ("Quantitative Research", "quantitative-research"),
    ("AI & Investment Technology", "ai-investment-technology"),
    ("Risk Management", "risk-management"),
    ("Institutional Perspectives", "institutional-perspectives"),
    ("Corporate News", "corporate-news"),
]

SAMPLES = [
    ("why-human-review-still-matters", "Why human review still matters in AI-assisted investing", "ai-investment-technology",
     "2026-11-24", True,
     "Models can process far more information than people, but they cannot be held accountable. We outline where human judgment adds the most.",
     "Artificial intelligence has become a routine part of investment research. It reads faster, covers more markets and never tires. Yet capacity is not the same as judgment.\n\n"
     "Models learn from the past. When conditions change, through a new policy regime, a liquidity shock or a structural break, their assumptions can fail quietly. A reviewer who understands the context can notice that a recommendation no longer makes sense.\n\n"
     "For that reason we treat AI as decision support. Each proposal is explained in plain language, reviewed by a named person and recorded with the reason it was accepted or rejected."),
    ("overfitting-the-quiet-risk", "Overfitting: the quiet risk in backtests", "quantitative-research", "2026-11-10", False,
     "A strategy that looks perfect on history is often the least trustworthy. How out-of-sample testing keeps research honest.",
     "Given enough attempts, almost any rule can be made to fit historical data. The more parameters a strategy has, the easier it is to describe noise rather than signal.\n\n"
     "Our proposed research process separates data used to build an idea from data used to test it, limits the number of variations tried, and records every test.\n\n"
     "A backtest is evidence, not proof. Past results do not guarantee future performance."),
    ("reading-regime-changes", "Reading regime changes across asset classes", "market-insights", "2026-10-28", False,
     "Shifts in rates, inflation and growth change how assets relate to each other. Why diversification assumptions need regular review.",
     "Correlations between stocks, bonds and commodities are not fixed. They tend to move with the economic regime, particularly inflation and interest-rate expectations.\n\n"
     "A portfolio built on one set of correlations can become more concentrated than intended when the regime shifts."),
    ("designing-limits-before-ideas", "Designing limits before ideas", "risk-management", "2026-10-14", False,
     "Hard limits set by people, enforced by systems and reviewed on a schedule: a simple structure for keeping model-driven ideas within bounds.",
     "When limits are defined before ideas are generated, every proposal is checked against them automatically, and nothing outside them reaches a decision-maker.\n\n"
     "Limits should cover position size, concentration, liquidity and drawdown, and changes to them should need more than one approver."),
    ("what-allocators-ask-about-ai", "What allocators ask about AI in investment processes", "institutional-perspectives",
     "2026-09-30", False,
     "Explainability, oversight and auditability come up first. How we intend to answer each question.",
     "Institutional investors evaluating AI-assisted managers tend to ask three things: can you explain a decision, who is accountable for it, and can it be audited later?\n\n"
     "Our approach is designed around those questions: plain-language rationales, named decision owners and a complete time-stamped decision record."),
    ("introducing-syntro", "Introducing SYNTRO Capital", "corporate-news", "2026-09-15", False,
     "An introduction to our mission, our philosophy and the principles that will guide how we build.",
     "SYNTRO Capital is being formed to develop an investment approach that combines artificial intelligence, quantitative research and disciplined human oversight.\n\n"
     "This site describes intentions and proposed methods, not a live investment program."),
]


def run(samples: bool, publish: bool) -> None:
    if settings.auto_create_tables:  # with Alembic, run `alembic upgrade head` first instead
        Base.metadata.create_all(engine)
    with SessionLocal() as db:
        cats = {}
        for i, (name, slug) in enumerate(CATEGORIES):
            cat = db.scalar(select(Category).where(Category.slug == slug))
            if not cat:
                cat = Category(name=name, slug=slug, sort=i)
                db.add(cat)
            cats[slug] = cat
        for key in PUBLIC_SETTING_KEYS:
            if not db.get(SiteSetting, key):
                db.add(SiteSetting(key=key, value=None))

        if settings.admin_email and settings.admin_password:
            email = settings.admin_email.strip().lower()
            if not db.scalar(select(AdminUser).where(AdminUser.email == email)):
                if len(settings.admin_password) < 12:
                    raise SystemExit("ADMIN_PASSWORD must be at least 12 characters")
                db.add(AdminUser(email=email, password_hash=hash_password(settings.admin_password)))
                print(f"Created admin user {email}")
        else:
            print("ADMIN_EMAIL / ADMIN_PASSWORD not set: no admin user created")
        db.flush()

        if samples:
            for slug, title, cat_slug, date, featured, excerpt, body in SAMPLES:
                if db.scalar(select(Article).where(Article.slug == slug)):
                    continue
                db.add(Article(
                    slug=slug, title=title, excerpt=excerpt, body=body, category_id=cats[cat_slug].id,
                    author_name="SYNTRO Research Team", featured=featured, is_sample=True,
                    published=publish, published_at=datetime.fromisoformat(date) if publish else None,
                ))
            print(f"Added sample articles ({'published' if publish else 'unpublished drafts'})")
        db.commit()
    print("Seed complete")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--samples", action="store_true")
    p.add_argument("--publish", action="store_true")
    a = p.parse_args()
    run(a.samples, a.publish)
