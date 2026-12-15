import csv
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Article


def slugify(text: str, max_len: int = 150) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:max_len].rstrip("-") or "article"


def unique_article_slug(db: Session, base: str, exclude_id: int | None = None) -> str:
    slug, n = base, 2
    while True:
        q = select(Article.id).where(Article.slug == slug)
        if exclude_id:
            q = q.where(Article.id != exclude_id)
        if db.scalar(q) is None:
            return slug
        slug = f"{base}-{n}"
        n += 1


# A spreadsheet treats a cell starting with one of these as a formula (tab and return too: some trim them first).
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_NUMBER = re.compile(r"^[+-]?\d+(\.\d+)?$")


def safe_cell(value):
    """A text cell that can't run as a formula when the file is opened in a spreadsheet: prefixed with '.
    Plain numbers (-12.50) are left alone."""
    if isinstance(value, str) and value.startswith(_FORMULA_START) and not _PLAIN_NUMBER.match(value):
        return "'" + value
    return value


class SafeCsvWriter:
    """csv.writer whose rows go through safe_cell: use it for every CSV the admin downloads."""

    def __init__(self, buf):
        self._w = csv.writer(buf)

    def writerow(self, row) -> None:
        self._w.writerow([safe_cell(c) for c in row])


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
