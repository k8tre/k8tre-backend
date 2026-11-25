import os

from fastapi import FastAPI
from fastapi import HTTPException as FastAPIHTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import build_service_url, get_session_domain
from app.core.errors import custom_http_exception_handler
from app.routers import auth, forward_auth, projects, internal, vdi, tokens


app = FastAPI()

# login sessions
# temp for http
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SESSION_SECRET", "dev-secret-key"),
    session_cookie="karectl-session",
    same_site="lax",
    https_only=False,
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
app.mount("/static", StaticFiles(directory="static"), name="static")

app.add_exception_handler(FastAPIHTTPException, custom_http_exception_handler)

app.include_router(auth.router)
app.include_router(forward_auth.router)
app.include_router(projects.router)
app.include_router(internal.router)
app.include_router(vdi.router)
app.include_router(tokens.router)


@app.get("/health")
async def health_check():
    """ Health end point if it is reachable.
    """
    return {"status": "healthy", "service": "karectl-portal"}
