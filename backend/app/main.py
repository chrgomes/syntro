import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from . import audit
from .config import settings
from .db import Base, SessionLocal, engine
from .alerts import scheduler
from .routers import account, admin, alerts, contact, journal, market, overview, portfolio, predictor, public, tax, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.auto_create_tables:
        Base.metadata.create_all(engine)
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(
    title="SYNTRO Capital API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/api/docs",
    openapi_url=None if settings.is_production else "/api/openapi.json",
    redoc_url=None,                             # one set of API docs, under /api
    swagger_ui_oauth2_redirect_url=None,
    max_body_size=settings.max_body_bytes,      # uploads raise it on their own routes
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Syntro-Background"],
)

# For JSON and files: nothing in them may run or load anything. HTML the API sends (the QuantStats
# report) sets its own, looser policy.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
PERMISSIONS = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"


def _https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    return settings.trust_proxy and request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"



@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", API_CSP)
    response.headers.setdefault("Permissions-Policy", PERMISSIONS)
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-site")
    if settings.is_production and _https(request):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.url.path.startswith("/api/admin") or request.url.path.startswith("/api/contact"):
        response.headers["Cache-Control"] = "no-store"
    return response


def _log_deletion(user_id: int, session_id: str | None, request: Request, what: str) -> None:
    with SessionLocal() as db:
        audit.record(db, "deleted", user=user_id, request=request, session_id=session_id, detail=what)


@app.middleware("http")
async def audit_deletions(request: Request, call_next):
    """Every deletion in the admin goes in the audit log (the account's own changes are logged where they happen)."""
    response = await call_next(request)
    path = request.url.path
    user_id = getattr(request.state, "admin_id", None)
    if (request.method == "DELETE" and response.status_code < 400 and user_id and path.startswith("/api/admin/")
            and not path.startswith("/api/admin/account/")):
        try:
            await run_in_threadpool(_log_deletion, user_id, getattr(request.state, "session_id", None), request,
                                    path.removeprefix("/api/admin/"))
        except Exception:  # noqa: BLE001  the deletion happened; a failed log line mustn't turn it into an error
            logging.getLogger(__name__).exception("Couldn't record a deletion in the audit log")
    return response


app.include_router(public.router)
app.include_router(contact.router)
app.include_router(admin.router)
app.include_router(account.router)
app.include_router(predictor.router)
app.include_router(market.router)
app.include_router(portfolio.router)
app.include_router(alerts.router)
app.include_router(tax.router)
app.include_router(journal.router)
app.include_router(overview.router)
app.include_router(tools.router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"status": "ok"}
