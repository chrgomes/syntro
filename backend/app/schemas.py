import re
from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import settings

T = TypeVar("T")

INQUIRY_CATEGORIES = ("Institutional inquiry", "Business partnership", "General inquiry")
INQUIRY_STATUSES = ("new", "in_review", "replied", "closed", "spam")

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.ca", "hotmail.com", "outlook.com",
    "live.com", "msn.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com",
    "gmx.com", "mail.com", "yandex.com",
}
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------- public content ----------
class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str


class ArticleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    slug: str
    title: str
    excerpt: str
    category: CategoryOut
    author_name: str
    author_role: str | None
    featured: bool
    published_at: datetime | None
    is_sample: bool


class ArticleDetail(ArticleSummary):
    body: str
    seo_title: str | None
    seo_description: str | None
    related: list[ArticleSummary] = []


class LeaderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    role: str
    bio: str
    photo_url: str | None


# ---------- contact ----------
class InquiryIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(min_length=2, max_length=120)
    organization: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    category: Literal["Institutional inquiry", "Business partnership", "General inquiry"]
    subject: str = Field(min_length=3, max_length=120)
    message: str = Field(min_length=20, max_length=3000)
    consent: bool
    form_token: str = Field(min_length=10, max_length=200)
    website: str = ""  # honeypot: humans never see or fill this field

    @field_validator("full_name", "organization", "subject")
    @classmethod
    def single_line(cls, v: str) -> str:
        if any(c in v for c in "\r\n\t\x00"):
            raise ValueError("must be a single line")
        return v

    @field_validator("email")
    @classmethod
    def business_email(cls, v: str) -> str:
        v = v.lower()
        if not EMAIL_RE.match(v):
            raise ValueError("enter a valid email address")
        if settings.block_free_email and v.rsplit("@", 1)[1] in FREE_EMAIL_DOMAINS:
            raise ValueError("please use your business email address")
        return v

    @field_validator("consent")
    @classmethod
    def must_consent(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("consent is required so we can respond")
        return v


class FormToken(BaseModel):
    token: str


class ContactAck(BaseModel):
    ok: bool = True
    message: str = "Thank you. Your inquiry has been received."


# ---------- admin ----------
class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    device: str | None = Field(default=None, max_length=100)     # the browser's random id: tells a new browser apart


class TokenOut(BaseModel):
    access_token: str | None = None
    token_type: str | None = "bearer"
    expires_in: int | None = None
    mfa_required: bool | None = None          # two-factor on: send a code to /api/admin/login/2fa with mfa_token
    mfa_token: str | None = None
    idle_timeout: int | None = None           # seconds without use before the session ends (0: never)
    setup_2fa: bool | None = None             # two-factor is required but off: only Account is open until it's on


class InquiryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    organization: str
    email: str
    category: str
    subject: str
    message: str
    status: str
    notes: str
    consent_at: datetime
    created_at: datetime
    updated_at: datetime


class InquiryUpdate(BaseModel):
    status: Literal["new", "in_review", "replied", "closed", "spam"] | None = None
    notes: str | None = Field(default=None, max_length=5000)


class ArticleIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=200)
    slug: str | None = Field(default=None, max_length=160)
    excerpt: str = Field(min_length=10, max_length=400)
    body: str = Field(min_length=20)
    category_id: int
    author_name: str = Field(min_length=2, max_length=120)
    author_role: str | None = Field(default=None, max_length=120)
    featured: bool = False
    published: bool = False
    published_at: datetime | None = None
    seo_title: str | None = Field(default=None, max_length=200)
    seo_description: str | None = Field(default=None, max_length=300)

    @field_validator("slug")
    @classmethod
    def valid_slug(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        if not SLUG_RE.match(v):
            raise ValueError("use lowercase letters, numbers and hyphens")
        return v


class ArticleAdminOut(ArticleDetail):
    published: bool
    category_id: int
    created_at: datetime
    updated_at: datetime


class LeaderIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=2, max_length=120)
    bio: str = Field(default="", max_length=5000)
    photo_url: str | None = Field(default=None, max_length=500)
    sort: int = 0
    published: bool = False

    @field_validator("photo_url")
    @classmethod
    def https_only(cls, v: str | None) -> str | None:
        if v and not v.startswith("https://"):
            raise ValueError("photo URL must start with https://")
        return v or None


class LeaderAdminOut(LeaderOut):
    sort: int
    published: bool


class SettingsIn(BaseModel):
    values: dict[str, str | None]
