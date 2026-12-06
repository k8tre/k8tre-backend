"""Creates the FastAPI app: middleware, static mount, exception handler, routers."""

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from portal.config import SESSION_HTTPS_ONLY, SESSION_SECRET, build_service_url, get_session_domain
from portal.core.errors import custom_http_exception_handler
from portal.routers import auth, forward_auth, projects, internal, vdi, tokens, health

# Resolved from this file, not the working directory, like TEMPLATES_DIR in
# portal/templating.py.
STATIC_DIR = Path(__file__).resolve().parent / "static"


class _AccessLogWithoutQuery(logging.Filter):
    """uvicorn's access log, without query strings: /auth/sso and the VDI
    refresh routes take tokens in the query string."""

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(
                a.split("?", 1)[0] if isinstance(a, str) and a.startswith("/") else a
                for a in record.args
            )
        return True


# uvicorn sets up its loggers before it imports the app, so this stays.
logging.getLogger("uvicorn.access").addFilter(_AccessLogWithoutQuery())

app = FastAPI()

# login sessions
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="karectl-session",
    same_site="lax",
    https_only=SESSION_HTTPS_ONLY,
    max_age=86400 * 2,
    # refresh token token connected to domain -> every expired access token with a login redirect.
    domain=get_session_domain(),
)
# Will update once we confirm from the Azure App gateway integration using env
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        build_service_url("jupyter"),
        build_service_url("guacamole"),
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

app.add_exception_handler(FastAPIHTTPException, custom_http_exception_handler)

app.include_router(auth.router)
app.include_router(forward_auth.router)
app.include_router(projects.router)
app.include_router(internal.router)
app.include_router(vdi.router)
app.include_router(tokens.router)
app.include_router(health.router)
