"""Admin API: inquiry management and the CMS (articles, leadership, site settings)."""
import csv
import io

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import audit, signin
from ..db import get_db
from ..models import PUBLIC_SETTING_KEYS, AdminSession, AdminUser, Article, Category, Inquiry, Leader, SiteSetting, now
from ..schemas import (ArticleAdminOut, ArticleIn, InquiryOut, InquiryUpdate, LeaderAdminOut, LeaderIn, LoginIn,
                       Page, SettingsIn, TokenOut)
from ..security import (check_password, create_mfa_token, current_session_id, device_hash, hash_password, needs_rehash,
                        require_admin)
from ..spam import client_ip, login_limiter
from ..utils import escape_like, slugify, unique_article_slug

router = APIRouter(prefix="/api/admin", tags=["admin"])
auth = [Depends(require_admin)]


# ---------- auth ----------
@router.post("/login", response_model=TokenOut, response_model_exclude_none=True)
def login(body: LoginIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """The password step. With two-factor on, returns a short-lived token for POST /api/admin/login/2fa instead."""
    if not login_limiter.allow(client_ip(request)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in 15 minutes.")
    user = db.scalar(select(AdminUser).where(AdminUser.email == body.email.strip().lower()))
    if user and not user.is_active:
        user = None
    if user:
        signin.refuse_if_locked(db, user, request)
    if not check_password(user, body.password):             # as slow for an unknown email as for a wrong password
        if user:
            signin.wrong_password(db, user, request)
        else:
            audit.record(db, "sign_in_failed", request=request, detail="unknown email")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    signin.clear_failures(user)
    if needs_rehash(user.password_hash):                    # stronger hashing, now that we have the password
        user.password_hash = hash_password(body.password)
    db.commit()
    device = device_hash(body.device)
    if user.totp_secret:
        return TokenOut(token_type=None, mfa_required=True, mfa_token=create_mfa_token(user, device))
    return TokenOut(**signin.start_session(db, user, request, background, device))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, user: AdminUser = Depends(require_admin), db: Session = Depends(get_db)):
    """Ends this session on the server (the token stops working, even if a copy was kept)."""
    s = db.get(AdminSession, current_session_id(request))
    if s and not s.ended_at:
        s.ended_at, s.end_reason = now(), "signed_out"
        audit.record(db, "sign_out", user=user, request=request, commit=False)
        db.commit()


@router.get("/me")
def me(user: AdminUser = Depends(require_admin)):
    return {"id": user.id, "email": user.email}


# ---------- inquiries ----------
def _inquiry_query(status_: str | None, q: str | None):
    stmt = select(Inquiry)
    if status_:
        stmt = stmt.where(Inquiry.status == status_)
    if q and q.strip():
        like = f"%{escape_like(q.strip())}%"
        stmt = stmt.where(or_(*(c.ilike(like, escape="\\") for c in
                                (Inquiry.full_name, Inquiry.organization, Inquiry.email, Inquiry.subject))))
    return stmt


@router.get("/inquiries", response_model=Page[InquiryOut], dependencies=auth)
def list_inquiries(
    status_: str | None = Query(default=None, alias="status", max_length=20),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    stmt = _inquiry_query(status_, q)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = db.scalars(stmt.order_by(Inquiry.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return Page(items=[InquiryOut.model_validate(i) for i in items], total=total, page=page, page_size=page_size)


@router.get("/inquiries/export.csv", dependencies=auth)
def export_inquiries(status_: str | None = Query(default=None, alias="status"), db: Session = Depends(get_db)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "received", "name", "organization", "email", "category", "subject", "status", "message"])
    for i in db.scalars(_inquiry_query(status_, None).order_by(Inquiry.created_at.desc())):
        # Prefix cells that spreadsheets would treat as formulas.
        row = [i.id, i.created_at.isoformat(), i.full_name, i.organization, i.email, i.category, i.subject, i.status,
               i.message]
        w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in row])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="inquiries.csv"'})


@router.get("/inquiries/{inquiry_id}", response_model=InquiryOut, dependencies=auth)
def get_inquiry(inquiry_id: int, db: Session = Depends(get_db)):
    inq = db.get(Inquiry, inquiry_id)
    if not inq:
        raise HTTPException(404, "Inquiry not found")
    return inq


@router.patch("/inquiries/{inquiry_id}", response_model=InquiryOut, dependencies=auth)
def update_inquiry(inquiry_id: int, body: InquiryUpdate, db: Session = Depends(get_db)):
    inq = db.get(Inquiry, inquiry_id)
    if not inq:
        raise HTTPException(404, "Inquiry not found")
    if body.status is not None:
        inq.status = body.status
    if body.notes is not None:
        inq.notes = body.notes
    db.commit()
    db.refresh(inq)
    return inq


@router.delete("/inquiries/{inquiry_id}", status_code=204, dependencies=auth)
def delete_inquiry(inquiry_id: int, db: Session = Depends(get_db)):
    inq = db.get(Inquiry, inquiry_id)
    if not inq:
        raise HTTPException(404, "Inquiry not found")
    db.delete(inq)
    db.commit()


# ---------- articles ----------
def _article_out(a: Article) -> ArticleAdminOut:
    return ArticleAdminOut.model_validate(a)


@router.get("/articles", response_model=list[ArticleAdminOut], dependencies=auth)
def admin_articles(db: Session = Depends(get_db)):
    return [_article_out(a) for a in db.scalars(select(Article).order_by(Article.updated_at.desc())).unique()]


@router.get("/articles/{article_id}", response_model=ArticleAdminOut, dependencies=auth)
def admin_article(article_id: int, db: Session = Depends(get_db)):
    a = db.get(Article, article_id)
    if not a:
        raise HTTPException(404, "Article not found")
    return _article_out(a)


def _apply_article(a: Article, body: ArticleIn, db: Session) -> None:
    if not db.get(Category, body.category_id):
        raise HTTPException(422, "Unknown category")
    a.title, a.excerpt, a.body = body.title, body.excerpt, body.body
    a.category_id, a.author_name, a.author_role = body.category_id, body.author_name, body.author_role
    a.featured, a.published = body.featured, body.published
    a.seo_title, a.seo_description = body.seo_title, body.seo_description
    a.slug = unique_article_slug(db, body.slug or slugify(body.title), exclude_id=a.id)
    if body.published_at:
        a.published_at = body.published_at
    elif body.published and not a.published_at:
        a.published_at = now()
    if body.featured:  # only one featured article at a time
        for other in db.scalars(select(Article).where(Article.featured.is_(True), Article.id != (a.id or 0))):
            other.featured = False


@router.post("/articles", response_model=ArticleAdminOut, status_code=201, dependencies=auth)
def create_article(body: ArticleIn, db: Session = Depends(get_db)):
    a = Article()
    _apply_article(a, body, db)
    db.add(a)
    db.commit()
    db.refresh(a)
    return _article_out(a)


@router.put("/articles/{article_id}", response_model=ArticleAdminOut, dependencies=auth)
def update_article(article_id: int, body: ArticleIn, db: Session = Depends(get_db)):
    a = db.get(Article, article_id)
    if not a:
        raise HTTPException(404, "Article not found")
    _apply_article(a, body, db)
    a.is_sample = False  # edited in the CMS, so no longer placeholder content
    db.commit()
    db.refresh(a)
    return _article_out(a)


@router.delete("/articles/{article_id}", status_code=204, dependencies=auth)
def delete_article(article_id: int, db: Session = Depends(get_db)):
    a = db.get(Article, article_id)
    if not a:
        raise HTTPException(404, "Article not found")
    db.delete(a)
    db.commit()


# ---------- leadership ----------
@router.get("/leaders", response_model=list[LeaderAdminOut], dependencies=auth)
def admin_leaders(db: Session = Depends(get_db)):
    return db.scalars(select(Leader).order_by(Leader.sort, Leader.name)).all()


@router.post("/leaders", response_model=LeaderAdminOut, status_code=201, dependencies=auth)
def create_leader(body: LeaderIn, db: Session = Depends(get_db)):
    leader = Leader(**body.model_dump())
    db.add(leader)
    db.commit()
    db.refresh(leader)
    return leader


@router.put("/leaders/{leader_id}", response_model=LeaderAdminOut, dependencies=auth)
def update_leader(leader_id: int, body: LeaderIn, db: Session = Depends(get_db)):
    leader = db.get(Leader, leader_id)
    if not leader:
        raise HTTPException(404, "Profile not found")
    for k, v in body.model_dump().items():
        setattr(leader, k, v)
    db.commit()
    db.refresh(leader)
    return leader


@router.delete("/leaders/{leader_id}", status_code=204, dependencies=auth)
def delete_leader(leader_id: int, db: Session = Depends(get_db)):
    leader = db.get(Leader, leader_id)
    if not leader:
        raise HTTPException(404, "Profile not found")
    db.delete(leader)
    db.commit()


# ---------- site settings ----------
@router.get("/settings", response_model=dict[str, str | None], dependencies=auth)
def admin_settings(db: Session = Depends(get_db)):
    rows = {s.key: s.value for s in db.scalars(select(SiteSetting))}
    return {k: rows.get(k) for k in PUBLIC_SETTING_KEYS}


@router.put("/settings", response_model=dict[str, str | None], dependencies=auth)
def save_settings(body: SettingsIn, db: Session = Depends(get_db)):
    unknown = set(body.values) - set(PUBLIC_SETTING_KEYS)
    if unknown:
        raise HTTPException(422, f"Unknown setting(s): {', '.join(sorted(unknown))}")
    for key, value in body.values.items():
        value = (value or "").strip()[:1000] or None
        row = db.get(SiteSetting, key)
        if row:
            row.value = value
        else:
            db.add(SiteSetting(key=key, value=value))
    db.commit()
    return admin_settings(db)
