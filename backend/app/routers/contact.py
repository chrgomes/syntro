import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..mailer import send_inquiry_notification
from ..models import Inquiry, now
from ..schemas import ContactAck, FormToken, InquiryIn
from ..spam import check_form_token, client_ip, contact_limiter, hash_ip, issue_form_token

router = APIRouter(prefix="/api/contact", tags=["contact"])
log = logging.getLogger("syntro.contact")


@router.get("/token", response_model=FormToken)
def form_token():
    """Issued when the form loads; submissions faster than MIN_FORM_SECONDS are rejected."""
    return FormToken(token=issue_form_token())


@router.post("", response_model=ContactAck, status_code=status.HTTP_201_CREATED)
def submit_inquiry(payload: InquiryIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if not contact_limiter.allow(ip):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many submissions. Please try again later.")

    # Honeypot filled: answer like a success so bots learn nothing, but store nothing.
    if payload.website:
        log.info("Honeypot triggered from %s", hash_ip(ip)[:12])
        return ContactAck()

    problem = check_form_token(payload.form_token)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "Your form session expired or was submitted too quickly. Please try again.")

    inquiry = Inquiry(
        full_name=payload.full_name,
        organization=payload.organization,
        email=payload.email,
        category=payload.category,
        subject=payload.subject,
        message=payload.message,
        consent_at=now(),
        ip_hash=hash_ip(ip),
        user_agent=(request.headers.get("user-agent") or "")[:300],
    )
    db.add(inquiry)
    db.commit()
    db.refresh(inquiry)

    background.add_task(send_inquiry_notification, {
        "id": inquiry.id, "full_name": inquiry.full_name, "organization": inquiry.organization,
        "email": inquiry.email, "category": inquiry.category, "subject": inquiry.subject,
        "message": inquiry.message,
    })
    return ContactAck()
