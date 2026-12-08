from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import PUBLIC_SETTING_KEYS, Article, Category, Leader, SiteSetting
from ..schemas import ArticleDetail, ArticleSummary, CategoryOut, LeaderOut, Page
from ..utils import escape_like

router = APIRouter(prefix="/api", tags=["public"])

CACHE = "public, max-age=60"


def _published():
    return select(Article).where(Article.published.is_(True), Article.published_at.is_not(None))


@router.get("/settings", response_model=dict[str, str | None])
def public_settings(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = CACHE
    rows = {s.key: s.value for s in db.scalars(select(SiteSetting).where(SiteSetting.key.in_(PUBLIC_SETTING_KEYS)))}
    return {k: (rows.get(k) or None) for k in PUBLIC_SETTING_KEYS}


@router.get("/categories", response_model=list[CategoryOut])
def categories(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = CACHE
    return db.scalars(select(Category).order_by(Category.sort, Category.name)).all()


@router.get("/articles", response_model=Page[ArticleSummary])
def list_articles(
    response: Response,
    q: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=80, description="category slug"),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=9, ge=1, le=50),
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = CACHE
    stmt = _published()
    if category:
        stmt = stmt.join(Category).where(Category.slug == category)
    if q and q.strip():
        like = f"%{escape_like(q.strip())}%"
        stmt = stmt.where(or_(Article.title.ilike(like, escape="\\"), Article.excerpt.ilike(like, escape="\\"),
                              Article.body.ilike(like, escape="\\")))
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    items = db.scalars(
        stmt.order_by(Article.published_at.desc(), Article.id.desc()).offset((page - 1) * page_size).limit(page_size)
    ).unique().all()
    return Page(items=[ArticleSummary.model_validate(a) for a in items], total=total or 0, page=page, page_size=page_size)


@router.get("/articles/{slug}", response_model=ArticleDetail)
def article_detail(slug: str, response: Response, db: Session = Depends(get_db)):
    article = db.scalars(_published().where(Article.slug == slug)).unique().first()
    if not article:
        raise HTTPException(404, "Article not found")
    response.headers["Cache-Control"] = CACHE
    same = db.scalars(
        _published().where(Article.category_id == article.category_id, Article.id != article.id)
        .order_by(Article.published_at.desc()).limit(3)
    ).unique().all()
    related = list(same)
    if len(related) < 3:
        ids = [article.id] + [a.id for a in related]
        related += db.scalars(
            _published().where(Article.id.not_in(ids)).order_by(Article.published_at.desc()).limit(3 - len(related))
        ).unique().all()
    out = ArticleDetail.model_validate(article)
    out.related = [ArticleSummary.model_validate(a) for a in related]
    return out


@router.get("/leaders", response_model=list[LeaderOut])
def leaders(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = CACHE
    return db.scalars(select(Leader).where(Leader.published.is_(True)).order_by(Leader.sort, Leader.name)).all()
